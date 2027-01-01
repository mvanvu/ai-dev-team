"""Runs this repository's tests side by side, each test file in a process of its own.

Usage: python3 tools/run_tests.py [name pattern or file ...]   (none: every test file of tools/tests)

One line per file: result, time, tests. A red file runs again alone at the end and both results are shown.
Exit 0 all green, 1 a file was red (also when it is green alone), 2 an argument names no test file.
"""
import fnmatch
import json
import os
import re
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
COLLECT = NO_LOCK + """
import collections, json, sys, unittest
folder, found = sys.argv[1], {}
def walk(item, stem, into):
    if isinstance(item, unittest.TestSuite):
        for part in item:
            walk(part, stem, into)
    else:
        kind = type(item)
        into[kind.__qualname__ if kind.__module__ == stem else ""] += 1
for name in sys.argv[2:]:
    found[name] = collections.Counter()
    walk(unittest.TestLoader().discover(folder, name), name[:-3], found[name])
print("\\n" + json.dumps(found))
"""
RUN = """
import sys, unittest
sys.path.insert(0, sys.argv[1])
unittest.main(module=None, argv=["unittest", *sys.argv[2:]])
"""


class TestFile:
    def __init__(self, name, classes, queued=False):
        self.name, self.classes, self.expected = name, classes, sum(classes.values())
        self.waiting, self.ran, self.skipped, self.seconds = 0, 0, 0, 0.0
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
        if self.ran != self.expected:
            notes.append("%d collected" % self.expected)
        if self.stopped:
            notes.append("left running, stopped: %s" % ", ".join(sorted(self.stopped)))
        return "%-3s %6.1fs %4d tests  %s%s" % (
            "RED" if self.red else "ok", self.seconds, self.ran, self.name, " (%s)" % "; ".join(notes) if notes else "")


class Unit:
    def __init__(self, folder, file, name, expected):
        self.file, self.expected = file, expected
        self.mark = "RUN_TESTS_UNIT=%s" % uuid.uuid4().hex
        key, value = self.mark.split("=")
        self.log = tempfile.TemporaryFile()
        self.began = time.monotonic()
        self.process = subprocess.Popen(
            [sys.executable, "-c", RUN, folder, name], stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log,
            env={**os.environ, key: value}, start_new_session=True)

    def stop_rest(self):
        """Kills what the unit left running, also in a session of its own, and returns the names."""
        names = set()
        for pid in marked(self.mark):
            try:
                with open("/proc/%s/comm" % pid, encoding="utf-8", errors="replace") as file:
                    name = file.read().strip()
                os.kill(int(pid), signal.SIGKILL)
                names.add(name)
            except OSError:
                continue
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait()
        return names

    def finish(self):
        file = self.file
        file.stopped |= self.stop_rest()
        file.seconds += time.monotonic() - self.began
        self.log.seek(0)
        output = self.log.read().decode("utf-8", "replace")
        self.log.close()
        count = re.findall(r"(?m)^Ran (\d+) tests? in ", output)
        ran = int(count[-1]) if count else 0
        skipped = re.findall(r"(?m)^(?:OK|FAILED) \(.*?skipped=(\d+)", output)
        file.ran += ran
        file.skipped += int(skipped[-1]) if skipped else 0
        file.waiting -= 1
        if self.process.returncode or ran != self.expected:
            file.red = True
            file.output += output


def marked(mark):
    """Processes that carry the mark in their environment (Linux; elsewhere none is found)."""
    try:
        pids = [name for name in os.listdir("/proc") if name.isdigit()]
    except OSError:
        return []
    found = []
    for pid in pids:
        try:
            with open("/proc/%s/environ" % pid, "rb") as file:
                if mark.encode() in file.read().split(b"\0"):
                    found.append(pid)
        except OSError:
            continue
    return found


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
    got = subprocess.run([sys.executable, "-c", COLLECT, folder, *names], stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, check=True)
    return json.loads(got.stdout.decode("utf-8").splitlines()[-1])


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
            ended = [unit for unit in running if unit.process.poll() is not None]
            for unit in ended:
                unit.finish()
                running.remove(unit)
                if not unit.file.waiting:
                    done(unit.file)
            if not ended:
                time.sleep(0.02)
    finally:
        for unit in running:
            unit.stop_rest()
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


def stop(*_):
    sys.exit(143)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    sys.exit(main(sys.argv[1:]))
