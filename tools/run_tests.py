"""Runs this repository's tests side by side, each test file in a process of its own.

Usage: python3 tools/run_tests.py [name pattern or file ...]   (none: every test file of tools/tests)

One line per file: result, time, tests. A red file runs again alone at the end and both results are shown.
Exit 0 all green, 1 a file was red (also when it is green alone), 2 an argument names no test file, 128 + the signal
for a stopped run (130 Ctrl-C, 143 SIGTERM, 129 SIGHUP, 131 SIGQUIT).

What a test file started is killed when the file ends or the run is stopped. Not found: a process in a session of its
own whose parent has ended, when its environment was replaced or the system has no /proc; what a file that ended by
itself left, without os.waitid and /proc (Windows, macOS before Python 3.13); all, when SIGKILL ends the run.
"""
import fnmatch
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

TESTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests")
WORKER_BYTES = 512 * 1024 * 1024
# Seconds of the slowest files, for the order and the split only: a name missing here or gone from the folder is fine.
SECONDS = {
    "test_scripts2_heavy.py": 134, "test_accounts2_launcher.py": 82, "test_scripts2_browser.py": 66,
    "test_accounts_launcher.py": 48, "test_scripts_clean.py": 31, "test_swap_hand.py": 29, "test_accounts_watch.py": 17,
    "test_guard2_batch.py": 17, "test_scripts_browser.py": 16, "test_guard2_lines.py": 14, "test_mask.py": 13,
    "test_guard_tree.py": 12, "test_scripts_start.py": 12, "test_swap_kill.py": 12, "test_swap_tidy.py": 11,
    "test_guard3_scripts.py": 10, "test_guard3_speed.py": 9, "test_accounts2_tool.py": 8, "test_accounts_config.py": 8,
}
# They measure their own speed against the clock.
ALONE = ("test_guard2_race.py", "test_guard_holds.py")
# These share one lock of the machine, taken on import: one at a time, or the others keep workers waiting.
ONE_BY_ONE = "test_accounts*.py"

# Counting runs no test, so it waits for no lock that a test module takes on import.
NO_LOCK = """
try:
    import fcntl
    fcntl.flock = lambda *_: None
except ImportError:
    pass
"""
COMMON = """
import collections, json, os, sys, unittest
folder, report, main_process = sys.argv[1], sys.argv[2], os.getpid()
def walk(item):
    if isinstance(item, unittest.TestSuite):
        for part in item:
            yield from walk(part)
    else:
        yield type(item)
def tell(record):
    # A child forked by a test can come this far too.
    if os.getpid() == main_process:
        with open(report, "a", encoding="utf-8") as file:
            file.write(json.dumps(record) + "\\n")
"""
COLLECT = NO_LOCK + COMMON + """
for name in sys.argv[3:]:
    kinds = walk(unittest.TestLoader().discover(folder, name))
    tell([name, collections.Counter(kind.__qualname__ if kind.__module__ == name[:-3] else "" for kind in kinds)])
"""
# unittest counts no test of a class or module that its set-up skipped: "passed_over" has their number.
RUN = COMMON + """
name, loader = sys.argv[3], unittest.TestLoader()
sys.path.insert(0, folder)
suite = loader.loadTestsFromName(name) if "." in name else loader.discover(folder, name + ".py")
kinds = list(walk(suite))
result = unittest.TextTestRunner(warnings=None if sys.warnoptions else "default").run(suite)
places = {test.description for test, _ in result.skipped if isinstance(test, unittest.suite._ErrorHolder)}
over = sum("setUpModule (%s)" % kind.__module__ in places
           or "setUpClass (%s.%s)" % (kind.__module__, kind.__qualname__) in places for kind in kinds)
tell({"ran": result.testsRun, "skipped": len(result.skipped) - len(places), "passed_over": over})
sys.exit(not result.wasSuccessful())
"""
CLEAN_SECONDS = 5
SIGNALS = []


class TestFile:
    def __init__(self, name, classes, queued=False):
        self.name, self.classes, self.expected = name, classes, sum(classes.values())
        self.waiting, self.ran, self.skipped, self.passed_over, self.seconds = 0, 0, 0, 0, 0.0
        self.red, self.stopped, self.output = False, set(), ""
        self.queued = queued

    def units(self, split):
        """What to run, as (test name, number of tests)."""
        stem = self.name[:-3]
        if split and "" not in self.classes:
            return [("%s.%s" % (stem, kind), count) for kind, count in self.classes.items()]
        return [(stem, self.expected)]

    def line(self):
        notes = ["%d skipped" % self.skipped] if self.skipped else []
        if self.passed_over:
            notes.append("%d not run, their class or module is skipped" % self.passed_over)
        if self.ran + self.passed_over != self.expected:
            notes.append("%d collected" % self.expected)
        if self.stopped:
            notes.append("left running, stopped: %s" % ", ".join(sorted(self.stopped)))
        return "%-3s %6.1fs %4d tests  %s%s" % (
            "RED" if self.red else "ok", self.seconds, self.ran, self.name, " (%s)" % "; ".join(notes) if notes else "")


class Job:
    """A Python process in a session of its own, with a place for its report and a mark in the environment."""
    def __init__(self, code, folder, *names):
        # A name of its own: a runner started by a test sets another one and keeps this.
        key = "RUN_TESTS_%s" % uuid.uuid4().hex
        self.mark = b"%s=1" % key.encode()
        self.place = tempfile.mkdtemp(prefix="run_tests_")
        self.report = os.path.join(self.place, "report")
        self.log = os.path.join(self.place, "log")
        with open(self.log, "wb") as log:
            self.process = subprocess.Popen(
                [sys.executable, "-c", code, folder, self.report, *names], stdin=subprocess.DEVNULL, stdout=log,
                stderr=log, env={**os.environ, key: "1"}, start_new_session=True)

    def ended(self):
        # Not reaped here: until then no other process or group can get its id.
        if hasattr(os, "waitid") and self.process.returncode is None:
            return os.waitid(os.P_PID, self.process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
        return self.process.poll() is not None

    def left(self):
        """{process id: name} of what the process started, as far as it can be found."""
        root, table = self.process.pid, processes()
        held = self.process.returncode is None
        own = {pid for pid, (_, group, _) in table.items() if held and group == root or marked(pid, self.mark)}
        own |= {root} if held else set()
        grown = True
        while grown:
            below = {pid for pid, (parent, _, _) in table.items() if parent in own} - own
            own |= below
            grown = bool(below)
        return {pid: table[pid][2] for pid in own & set(table) if pid != root}

    def kill(self, pids):
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                continue
        if self.process.returncode is None:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except AttributeError:
                self.process.kill()
            except OSError:
                pass

    def stop(self):
        """Kills the process and what it left running, and returns the names of the latter."""
        names, limit, again = set(), time.monotonic() + CLEAN_SECONDS, not self.ended()
        while True:
            left = self.left()
            self.kill(left)
            names.update(left.values())
            if not (left or again) or time.monotonic() > limit:
                break
            again = False
            time.sleep(0.01)
        try:
            self.process.wait(timeout=CLEAN_SECONDS)
        except subprocess.TimeoutExpired:
            left[self.process.pid] = "python"
        shutil.rmtree(self.place, ignore_errors=True)
        return names | {"%s (process %d does not end)" % (name, pid) for pid, name in left.items()}

    def records(self):
        try:
            with open(self.report, encoding="utf-8") as file:
                return [json.loads(line) for line in file]
        except (OSError, ValueError):
            return []


class Unit(Job):
    def __init__(self, folder, file, name, expected):
        self.file, self.expected = file, expected
        self.began = time.monotonic()
        super().__init__(RUN, folder, name)

    def finish(self):
        file, records = self.file, self.records()
        with open(self.log, encoding="utf-8", errors="replace") as log:
            output = log.read()
        file.stopped |= self.stop()
        file.seconds += time.monotonic() - self.began
        got = records[0] if records else {"ran": 0, "skipped": 0, "passed_over": 0}
        file.ran += got["ran"]
        file.skipped += got["skipped"]
        file.passed_over += got["passed_over"]
        file.waiting -= 1
        if not records:
            output += "\nended without a result, exit code %s\n" % self.process.returncode
        if self.process.returncode or not records or got["ran"] + got["passed_over"] != self.expected:
            file.red = True
            file.output += output


def processes():
    """{process id: (parent, group, name)} of every process that still runs, from /proc or else from ps."""
    rows = []
    try:
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open("/proc/%s/stat" % pid, encoding="utf-8", errors="replace") as file:
                    name, _, rest = file.read().partition("(")[2].rpartition(")")
            except OSError:
                continue
            state, parent, group = rest.split()[:3]
            rows.append((pid, parent, group, state, name))
    except OSError:
        try:
            # A session of its own: Ctrl-C would end it with the terminal's group and hide what is left.
            listed = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,pgid=,state=,comm="], stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=CLEAN_SECONDS, start_new_session=True).stdout
            rows = [line.split(None, 4) for line in listed.decode("utf-8", "replace").splitlines()]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return {int(row[0]): (int(row[1]), int(row[2]), os.path.basename(row[4]))
            for row in rows if len(row) == 5 and row[3][0] not in "ZX"}


def marked(pid, mark):
    try:
        with open("/proc/%d/environ" % pid, "rb") as file:
            return mark in file.read().split(b"\0")
    except OSError:
        return False


def select(folder, args):
    """The test files the arguments name, and the arguments that name none."""
    names = sorted(fnmatch.filter(os.listdir(folder), "test*.py"))
    if not args:
        return names, []
    chosen, unknown = set(), []
    for arg in args:
        place, pattern = os.path.split(arg)
        here = not place or os.path.realpath(place) == os.path.realpath(folder)
        got = fnmatch.filter(names, pattern) if here else []
        chosen.update(got)
        if not got:
            unknown.append(arg)
    return sorted(chosen), unknown


def collect(folder, names):
    """{file: {class: number of tests}}, as unittest's discovery sees them; a module that does not load counts one."""
    found, rest = {}, list(names)
    while rest:
        job = Job(COLLECT, folder, *rest)
        try:
            while not job.ended():
                pause()
            found.update(job.records())
        finally:
            job.stop()
        rest = [name for name in rest if name not in found]
        if rest:
            # Its module ended the process on import: its own run shows that, red.
            found[rest.pop(0)] = {"": 1}
    return found


def pause():
    if SIGNALS:
        sys.exit(128 + SIGNALS[0])
    time.sleep(0.02)


def workers():
    given = os.environ.get("AI_DEV_TEAM_JOBS", "")
    try:
        threads = len(os.sched_getaffinity(0))
    except AttributeError:
        threads = os.cpu_count() or 1
    if given.isdigit():
        threads = min(threads, int(given))
    try:
        with open("/proc/meminfo", encoding="ascii") as file:
            free = int(re.search(r"(?m)^MemAvailable:\s+(\d+) kB", file.read()).group(1)) * 1024
    except (OSError, AttributeError):
        free = threads * WORKER_BYTES
    return max(1, min(threads, free // WORKER_BYTES))


def run_pool(folder, units, jobs, done):
    """Runs (file, test name, tests) units in order, at most `jobs` at once and one of a queued file at a time; `done`
    gets each file that is complete.
    """
    waiting, running = list(units), []
    for file, _, _ in waiting:
        file.waiting += 1
    try:
        while waiting or running:
            while len(running) < jobs:
                busy = any(unit.file.queued for unit in running)
                free = next((unit for unit in waiting if not (busy and unit[0].queued)), None)
                if free is None:
                    break
                waiting.remove(free)
                running.append(Unit(folder, *free))
            ended = [unit for unit in running if unit.ended()]
            for unit in ended:
                unit.finish()
                running.remove(unit)
                if not unit.file.waiting:
                    done(unit.file)
            pause()
    finally:
        for unit in running:
            unit.stop()
        for unit in running:
            print("stopped: %s" % unit.file.name, flush=True)


def main(args, folder=TESTS, jobs=None, seconds=None, alone=ALONE, one_by_one=ONE_BY_ONE):
    seconds = SECONDS if seconds is None else seconds
    began = time.monotonic()
    names, unknown = select(folder, args)
    if unknown or not names:
        print("no test file: %s" % " ".join(unknown or [folder]))
        return 2
    jobs = jobs or workers()
    files = [TestFile(name, classes, name not in alone and fnmatch.fnmatch(name, one_by_one))
             for name, classes in collect(folder, names).items()]
    queue = sum(seconds.get(file.name, 0) for file in files if file.queued)
    share = max(queue, sum(seconds.get(file.name, 0) for file in files) / jobs)

    def cost(file):
        own = seconds.get(file.name, 0)
        return queue if file.queued else own, own, os.path.getsize(os.path.join(folder, file.name))

    def show(file):
        print(file.line(), flush=True)

    files.sort(key=cost, reverse=True)
    side, single = [], []
    for file in files:
        if not file.expected:
            show(file)
        elif file.name in alone:
            single.append((file, *file.units(False)[0]))
        else:
            side += [(file, *unit) for unit in file.units(seconds.get(file.name, 0) > share and not file.queued)]
    run_pool(folder, side, jobs, show)
    run_pool(folder, single, 1, show)

    red = [file for file in files if file.red]
    for file in red:
        again = TestFile(file.name, file.classes)
        run_pool(folder, [(again, *again.units(False)[0])], 1, lambda _: None)
        print("\n== %s\nfirst run:\n%s" % (file.name, file.output.strip()))
        print("alone:   %s" % again.line(), flush=True)
        if again.red:
            print(again.output.strip(), flush=True)
    print("\n%d tests in %d files, %.0f s, %d side by side: %s" % (
        sum(file.ran for file in files), len(files), time.monotonic() - began, jobs,
        "RED %s" % " ".join(file.name for file in red) if red else "ok"))
    return 1 if red else 0


def command(args):
    """main() for a process of its own: a signal is only noted, so that no second one cuts the clean-up short."""
    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT"):
        number = getattr(signal, name, None)
        if number and signal.getsignal(number) != signal.SIG_IGN:
            signal.signal(number, lambda got, _: SIGNALS.append(got))
    if hasattr(signal, "SIGCHLD"):
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    code = main(args)
    return 128 + SIGNALS[0] if SIGNALS else code


if __name__ == "__main__":
    sys.exit(command(sys.argv[1:]))
