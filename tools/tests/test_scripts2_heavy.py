"""run-heavy.sh: queue, slots, fast lane, logs. Every run uses a lock in its own temporary folder."""

import fcntl
import os
import re
import signal
import subprocess
import sys
import threading
import time
import unittest

import scripts_support as support
from scripts_support import fake_proc
from test_scripts2_common import Case, REFS, out_of, err_of, put, executable, wait_until, epoch, with_env

ONLINE_CAT = (
    'case "$*" in /sys/devices/system/cpu/online) [ -n "$ONLINE" ] && echo "$ONLINE"; exit ;; esac\n'
    'PATH="$REAL_PATH" exec cat "$@"'
)

LIMITS = {
    "AI_DEV_TEAM_KEEP_CHILDREN": "1",
    "AI_DEV_TEAM_MIN_DISK_GB": "0",
    "AI_DEV_TEAM_IO_MAX": "100",
}


def stub(folder, name, body):
    executable(os.path.join(folder, name), "#!/bin/sh\n%s\n" % body)


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def lines_of(path):
    try:
        return read(path).split("\n")[:-1]
    except OSError:
        return []


def queued(ticket):
    try:
        return len(lines_of(ticket)) == 4
    except ValueError:
        return False


class HeavyCase(Case):
    def setUp(self):
        super().setUp()
        self.queue = os.path.join(self.t, "heavy.lock.queue")
        self.log = os.path.join(self.t, "heavy.lock.log")
        self.proc = fake_proc(os.path.join(self.t, "proc"))

    def isolated(self, **more):
        over = dict(LIMITS)
        over.update({
            "AI_DEV_TEAM_LOCK": os.path.join(self.t, "heavy.lock"),
            "AI_DEV_TEAM_SLOTS": "1",
            "AI_DEV_TEAM_LOCK_WAIT": "0",
            "AI_DEV_TEAM_PROC_DIR": self.proc,
            "AI_DEV_TEAM_CGROUP_DIR": os.path.join(self.t, "cgroup"),
            "AI_DEV_TEAM_START_GAP": "0",
            "AI_DEV_TEAM_JOBS": None,
            "HOME": self.t,
            "PYTEST_ADDOPTS": None,
            "DART_TEST_CONFIG": None,
            "AI_DEV_TEAM_HEAVY_HELD": None,
        })
        over.update(more)
        return over

    def heavy(self, args, cwd=None, clean=False, **env):
        if clean:
            command = support.clean_heavy(self.t).args(args)
            return with_env(command, env).output()
        return self.script("run-heavy.sh", args, cwd=cwd or self.t, env=self.isolated(**env))

    def spawn(self, args, cwd=None, **env):
        child = self.popen(
            ["bash", os.path.join(REFS, "run-heavy.sh")] + list(args), cwd=cwd or self.t, env=self.isolated(**env)
        )
        self.addCleanup(self.reap, child)
        return child

    def reap(self, child):
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=20)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

    def hold_slot(self):
        holder = open(os.path.join(self.t, "heavy.lock"), "w")
        fcntl.flock(holder, fcntl.LOCK_EX)
        self.addCleanup(holder.close)
        return holder

    def sleeper(self, seconds):
        child = subprocess.Popen(["sleep", str(seconds)])
        self.addCleanup(self.reap, child)
        return child

    def gone_pid(self):
        child = subprocess.Popen(["true"])
        child.wait()
        return child.pid

    def log_codes(self):
        return [line.split("\t")[3] for line in lines_of(self.log) if len(line.split("\t")) > 3]


class RunHeavy(HeavyCase):
    def test_run_heavy_runs_nested_calls_inline_queues_in_order_and_warns_on_loop_scripts(self):
        rh = os.path.join(REFS, "run-heavy.sh")

        def heavy(args):
            env = dict(LIMITS)
            env.update({
                "AI_DEV_TEAM_LOCK": os.path.join(self.t, "heavy.lock"),
                "AI_DEV_TEAM_SLOTS": "1",
                "AI_DEV_TEAM_LOCK_WAIT": "3",
                "RH": rh,
                "AI_DEV_TEAM_HEAVY_HELD": None,
            })
            return self.script("run-heavy.sh", args, cwd=self.t, env=env)

        nested = heavy(["bash", "-c", 'bash "$RH" echo inner'])
        self.assertEqual(nested.returncode, 0, err_of(nested))
        self.assertEqual(out_of(nested).strip(), "inner")

        waiter = self.sleeper(30)
        put(os.path.join(self.queue, str(waiter.pid)), "1 %d\n" % waiter.pid)
        self.assertEqual(heavy(["true"]).returncode, 75, "an earlier live waiter goes first")
        waiter.kill()
        waiter.wait()
        self.assertEqual(heavy(["true"]).returncode, 0, "a gone waiter's ticket is dropped")

        looped = os.path.join(self.t, "loop.sh")
        put(looped, "for i in 1 2; do true; done\n")
        warned = heavy(["bash", looped])
        self.assertEqual(warned.returncode, 0)
        self.assertIn("COST-23", err_of(warned))

    def test_run_heavy_lets_held_slots_drain_for_an_aged_waiter(self):
        os.makedirs(self.queue)
        self.hold_slot()
        me = os.getpid()

        def behind_one_slot_waiter_of_age(age):
            put(os.path.join(self.queue, str(me)), "%d %d 1\n" % (epoch() - age, me))
            return self.heavy(["true"], AI_DEV_TEAM_SLOTS="2", AI_DEV_TEAM_LOCK_WAIT="2")

        fresh = behind_one_slot_waiter_of_age(5)
        self.assertEqual(
            fresh.returncode, 0, "a waiter that cannot start yet leaves the free slot to others: " + err_of(fresh)
        )
        aged = behind_one_slot_waiter_of_age(300)
        self.assertEqual(aged.returncode, 75, "an aged waiter is not overtaken")
        self.assertIn("queued behind 1 caller(s)", err_of(aged))

    def test_run_heavy_fast_lane_takes_only_small_test_file_runs(self):
        t = self.t
        bin_dir = os.path.join(t, "bin")
        vendor = os.path.join(t, "vendor/bin")
        for d in [bin_dir, vendor] + [os.path.join(t, d) for d in ("test", "integration_test", "e2e")]:
            os.makedirs(d, exist_ok=True)
        names = [
            "flutter", "dart", "npx", "pnpm", "yarn", "vitest", "jest", "pytest", "node", "cargo", "swift", "go",
            "playwright",
        ]
        programs = [os.path.join(bin_dir, n) for n in names]
        programs += [os.path.join(vendor, "phpunit"), os.path.join(t, "gradlew"), os.path.join(t, "vitest")]
        for p in programs:
            executable(p, '#!/bin/sh\necho "held=${AI_DEV_TEAM_HEAVY_HELD:-no} nice=$(nice)"\nexit 3\n')
        for f in [
            "test/a_test.dart", "test/b_test.dart", "test/c_test.dart", "test/d_test.dart", "test/e_test.dart",
            "test/f_test.dart", "test/a.test.ts", "test/test_a.py", "test/ATest.php", "test/helper.ts",
            "integration_test/app_test.dart", "e2e/login.spec.ts",
        ]:
            put(os.path.join(t, f), "x\n")
        for f, body in [
            ("test/browser.test.ts", "import { chromium } from 'playwright'\n"),
            ("test/ui/test_b.py", "def test_b(client):\n    pass\n"),
            ("test/ui/conftest.py", "from playwright.sync_api import sync_playwright\n"),
            ("test/test_page.py", "def test_title(\n    page: Page,\n):\n    pass\n"),
            ("jest.unit.js", "module.exports = { testEnvironment: 'node' }\n"),
            ("jest.browser.js", "module.exports = { preset: 'jest-puppeteer' }\n"),
        ]:
            put(os.path.join(t, f), body)
        path = "%s:%s" % (bin_dir, os.environ["PATH"])
        self.hold_slot()

        def run(line):
            return self.heavy(line.split(" "), PATH=path)

        for line in [
            "dart test test/a_test.dart",
            "dart test -j 2 -r expanded test/a_test.dart test/b_test.dart test/c_test.dart"
            " test/d_test.dart test/e_test.dart",
            "npx vitest run --maxWorkers=8 test/a.test.ts",
            "npx --no-install jest test/a.test.ts -t adds",
            "pnpm exec vitest run test/a.test.ts",
            "yarn jest --watchAll=false test/a.test.ts",
            "pytest -q test/test_a.py::test_one",
            "vendor/bin/phpunit --filter adds test/ATest.php",
            "node --test test/a.test.ts",
            "dart test --reporter expanded --name adds --plain-name adds -n adds -j4 --timeout=2x"
            " test/a_test.dart",
            "npx jest --runInBand --ci --config jest.unit.js test/a.test.ts",
            "pytest -x -k one --tb=short -n 2 test/test_a.py",
            "vendor/bin/phpunit --colors=never --testdox test/ATest.php",
        ]:
            with self.subTest(line):
                out = run(line)
                self.assertEqual(out.returncode, 3, "runs beside a held slot: %s: %s" % (line, err_of(out)))
                self.assertIn("held=no", out_of(out), "a heavy command inside it still queues")
                self.assertNotIn("nice=0", out_of(out), "low priority")
        for line in [
            "flutter test test/a_test.dart",
            "flutter test --no-pub test/a_test.dart test/b_test.dart",
            "dart test",
            "dart test test",
            "dart test test/a_test.dart test",
            "dart test test/a_test.dart test/b_test.dart test/c_test.dart test/d_test.dart test/e_test.dart"
            " test/f_test.dart",
            "dart test integration_test/app_test.dart",
            "dart test -d linux test/a_test.dart",
            "flutter build apk",
            "npx vitest run login",
            "npx vitest run test/a.test.ts login",
            "npx vitest related --run test/a.test.ts",
            "npx vitest run --browser=chromium test/a.test.ts",
            "npx vitest run test/browser.test.ts",
            "npx vitest run test/helper.ts",
            "npx vitest run test/missing.test.ts",
            "npx jest --findRelatedTests test/a.test.ts",
            "npx jest e2e/login.spec.ts",
            "npx playwright test test/a.test.ts",
            "yarn test test/a.test.ts",
            "./vitest run test/a.test.ts",
            "node test/a.test.ts",
            "cargo test test/a.test.ts",
            "swift test test/a.test.ts",
            "go test test/a.test.ts",
            "./gradlew test test/a.test.ts",
            "sh -c true test/a.test.ts",
            "npx jest --testPathPattern=. test/a.test.ts",
            "npx jest --selectProjects=all test/a.test.ts",
            "npx jest --unknown-flag=. test/a.test.ts",
            "npx jest --config jest.browser.js test/a.test.ts",
            "npx jest --config=missing.js test/a.test.ts",
            "pytest --headed test/test_a.py",
            "pytest --count=500 test/test_a.py",
            "pytest test/test_page.py",
            "pytest test/ui/test_b.py",
            "dart test --platform=chrome test/a_test.dart",
        ]:
            with self.subTest(line):
                self.assertEqual(run(line).returncode, 75, "must queue: " + line)
        for config, body, line in [
            ("vitest.config.ts", "export default { test: { browser: { enabled: true } } }",
             "npx vitest run test/a.test.ts"),
            ("package.json", '{ "jest": { "preset": "jest-puppeteer" } }', "npx jest test/a.test.ts"),
            ("dart_test.yaml", "platforms: [chrome]", "dart test test/a_test.dart"),
            ("pytest.ini", "[pytest]\naddopts = --browser chromium", "pytest test/test_a.py"),
            ("phpunit.xml", '<extension class="Symfony\\Component\\Panther\\ServerExtension"/>',
             "vendor/bin/phpunit test/ATest.php"),
        ]:
            with self.subTest(config):
                file = os.path.join(t, config)
                put(file, body)
                self.assertEqual(run(line).returncode, 75, "must queue: " + config)
                put(file, "plain\n")
                self.assertEqual(run(line).returncode, 3, "a plain %s: %s" % (config, line))
                os.remove(file)
        fake_proc(self.proc, total=10, used=6.5)
        self.assertEqual(run("dart test test/a_test.dart").returncode, 75, "6.5 + 1.5 the holder may take + 1.5 GB")
        fake_proc(self.proc, total=10, used=5.5)
        self.assertEqual(run("dart test test/a_test.dart").returncode, 3, "fits under 9 GB")

    def test_run_heavy_logs_waits_and_status_raises_the_alarm(self):
        log = self.log

        def rows():
            return [line.split("\t") for line in lines_of(log)]

        def status():
            out = out_of(self.heavy(["--status"]))
            return next(line for line in out.split("\n") if line.startswith("last 60 min:"))

        self.assertIn("waited 0 min, ran 0 min, wait share 0%", status())

        ran = self.heavy(["sh", "-c", "exit 4", "a\tb\nc"])
        self.assertEqual(ran.returncode, 4)
        holder = self.hold_slot()
        self.assertEqual(self.heavy(["true"]).returncode, 75)
        got = rows()
        self.assertEqual(len(got), 2, got)
        self.assertTrue(all(len(r) == 9 and r[5] == self.t and r[7] == "-" for r in got), got)
        self.assertEqual((got[0][3], got[0][4], got[0][6]), ("4", "slot", "sh -c exit 4 a b c"))
        self.assertEqual((got[1][3], got[1][6]), ("75", "true"))

        now = epoch()
        me = os.getpid()
        ticket = os.path.join(self.queue, str(me))

        def waiter(age):
            put(ticket, "%d %d 1\n" % (now - age, me))

        starved = "%d\t1500\t600\t0\tslot\t/p/two\tbuild all\n" % now

        put(log, starved)
        past = status()
        self.assertNotIn("ALARM", past, "nobody waits any more")
        self.assertIn("waited 25 min, ran 10 min", past)
        waiter(30)
        alarm = status()
        self.assertIn("ALARM", alarm)
        self.assertIn("held longest by build all [/p/two], 10 min", alarm)
        put(log, "%d\t0\t3600\t0\tfast\t/p/two\tquick\n%s" % (now, starved))
        self.assertIn("ALARM", status(), "fast runs hide no wait")
        put(log, "%d\t9000\t9000\t0\tslot\t/p/old\told\n%d\t1100\t100\t0\tslot\t/p/one\tbuild\ntorn line\n"
            % (now - 4000, now))
        self.assertNotIn("ALARM", status(), "under 20 minutes")

        full = "%d\t0\t3600\t0\tslot\t/p/two\tbuild\n" % now * 2
        put(log, full)
        waiter(300)
        self.assertNotIn("ALARM", status(), "a 5 minute wait")
        waiter(1680)
        one = status()
        self.assertIn("ALARM", one, "one starved caller")
        self.assertIn("longest current wait 28 min", one)
        os.remove(ticket)
        put(log, "%s%d\t1800\t0\t75\tslot\t/p/one\tcheck\n" % (full, now - 60))
        self.assertIn("1 gave up", status())
        put(log, "%s%d\t1800\t0\t75\tslot\t/p/one\tcheck\n" % (full, now - 900))
        self.assertNotIn("ALARM", status(), "gave up long ago")

        owner = os.path.join(self.t, "heavy.lock.owner")
        os.remove(log)
        for pid, minutes in [(self.gone_pid(), 0), (me, 40)]:
            put(owner, "build  [/p/two, since 01:00:00]\n%d\n" % pid)
            old = time.time() - 2400
            os.utime(owner, (old, old))
            with self.subTest(pid=pid):
                self.assertIn("ran %d min" % minutes, status())
        put(log, "")
        holder.close()

        held = self.heavy(["bash", "-c", 'cat "$AI_DEV_TEAM_LOCK.owner"'])
        self.assertTrue(out_of(held).startswith("bash -c cat"), (out_of(held), err_of(held)))
        self.assertFalse(os.path.exists(owner), "the owner file goes with the slot")

        put(log, "x\n" * 200_000)
        writers = [self.spawn(["true"], AI_DEV_TEAM_LOCK_WAIT="0") for _ in range(6)]
        for w in writers:
            w.wait(timeout=60)
        kept = rows()
        self.assertLessEqual(len(kept), 506, "bounded")
        self.assertEqual(sum(1 for r in kept if len(r) == 9), 6, "no line lost beside a trim")

        os.remove(log)
        os.mkdir(log)
        out = self.heavy(["sh", "-c", "echo ok; exit 5"])
        self.assertEqual((out.returncode, out_of(out)), (5, "ok\n"), "a failed log write changes nothing")

    def test_run_heavy_gives_every_caller_a_turn_whatever_its_slot_count(self):
        done = os.path.join(self.t, "done")

        def call(slots, secs):
            return self.heavy(
                ["sleep", secs], AI_DEV_TEAM_SLOTS=slots, AI_DEV_TEAM_AGED="1", AI_DEV_TEAM_LOCK_WAIT="14"
            ).returncode

        streams, small, broken = [], [], []

        # Two agents of a 2-slot project whose commands overlap for as long as the others wait.
        def stream(delay):
            time.sleep(delay)
            start = time.monotonic()
            try:
                while not os.path.exists(done) and time.monotonic() - start < 40:
                    streams.append(call("2", "4"))
            except Exception as error:
                broken.append(error)

        threads = [threading.Thread(target=stream, args=(d,)) for d in (0, 2)]
        for th in threads:
            th.start()
        try:
            time.sleep(3)
            callers = [threading.Thread(target=lambda n=n: small.append((n, call(n, "0.2")))) for n in ("1", "1", "3")]
            for th in callers:
                th.start()
            for th in callers:
                th.join()
        finally:
            put(done, "")
            for th in threads:
                th.join()
        self.assertEqual(broken, [])
        self.assertEqual([c for _, c in small], [0, 0, 0], small)
        self.assertEqual(set(streams), {0}, streams)

    def only_these(self, bin_dir, names):
        for name in names:
            real = next(
                (p for p in (os.path.join(d, name) for d in os.environ["PATH"].split(":")) if os.path.exists(p)), None
            )
            self.assertIsNotNone(real, "no " + name)
            os.symlink(real, os.path.join(bin_dir, name))

    def test_run_heavy_without_proc_counts_the_online_cpus_not_the_callers_affinity(self):
        bin_dir = os.path.join(self.t, "bin")
        os.makedirs(bin_dir)
        path = os.environ["PATH"]
        self.only_these(bin_dir, [
            "bash", "sh", "awk", "sed", "grep", "date", "mkdir", "mv", "rm", "ls", "sleep", "stat", "tr", "cut", "head",
            "sort", "dirname", "df", "timeout", "nice", "tail", "wc", "touch", "cksum", "git", "true", "flock",
        ])

        def sized(online, allowed):
            """Slots shown by --status, then the jobs a command gets."""

            def call(args):
                return out_of(self.heavy(
                    args, clean=True, PATH=bin_dir, REAL_PATH=path, ONLINE=online, ALLOWED=allowed,
                    AI_DEV_TEAM_PROC_DIR=os.path.join(self.t, "none"), AI_DEV_TEAM_SLOTS=None, AI_DEV_TEAM_JOBS=None, CARGO_BUILD_JOBS=None,
                ))

            slots = sum(1 for line in call(["--status"]).split("\n") if line.startswith("slot "))
            return slots, call(["sh", "-c", "echo $CARGO_BUILD_JOBS"]).strip()

        stub(bin_dir, "cat", ONLINE_CAT)
        # 64 possible CPUs, 32 of them online.
        stub(bin_dir, "nproc", '[ "$1" = --all ] && echo 64 || echo "$ALLOWED"')
        self.assertEqual(sized("0-31", "32"), (8, "4"), "the whole machine")
        self.assertEqual(sized("0-7,16-38,40", "3"), (8, "3"), "pinned to 3 CPUs")
        self.assertEqual(sized("0-31", "1"), (8, "2"), "pinned to 1 CPU")
        self.assertEqual(sized("0", "1"), (1, "2"), "one CPU")
        stub(bin_dir, "getconf", '[ "$1" = _NPROCESSORS_ONLN ] && echo 24')
        self.assertEqual(sized("", "24"), (6, "4"), "no list of online CPUs")
        os.remove(os.path.join(bin_dir, "getconf"))
        self.assertEqual(sized("", "64"), (16, "4"), "nproc alone")
        os.remove(os.path.join(bin_dir, "nproc"))
        stub(bin_dir, "sysctl", '[ "$2" = hw.ncpu ] && echo 12')
        self.assertEqual(sized("", "1"), (3, "4"), "without nproc")
        os.remove(os.path.join(bin_dir, "sysctl"))
        self.assertEqual(sized("", "1"), (2, "4"), "no tool")

    def test_run_heavy_reads_and_prints_decimals_alike_in_every_locale(self):
        path = os.environ["PATH"]
        put(os.path.join(self.t, ".ai-dev-team/local.md"), "build_gb: 2.5\n")

        def check(locale):
            status = out_of(self.heavy(
                ["bash", os.path.join(REFS, "run-heavy.sh"), "--status"], clean=True, PATH=path, LC_NUMERIC=locale,
            ))
            self.assertIn("needs 2560 MB]", status, "2.5 GB with LC_NUMERIC=%s" % locale)
            self.assertIn("memory: 60.0 GB available", status, "LC_NUMERIC=%s" % locale)

        check("C")
        try:
            known = out_of(self.run_cmd(["locale", "-a"])).split("\n")
        except OSError:
            known = []

        def comma(locale):
            try:
                shown = subprocess.run(
                    ["awk", 'BEGIN { printf "%.1f", 3 / 2 }'], env={"PATH": path, "LC_NUMERIC": locale},
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
            except OSError:
                return False
            return shown.stdout == b"1,5"

        locale = next((x for x in known if x and comma(x)), None)
        if locale:
            check(locale)
        else:
            sys.stderr.write("NOT CHECKED: no locale here makes awk use a decimal comma\n")

    def test_run_heavy_queue_files_are_private_short_and_printable(self):
        folder = os.path.join(self.t, "d\x1b[2J")
        os.mkdir(folder)
        long = "a\x1b]0;x\x07\r" + "z" * 100
        owner = os.path.join(self.t, "heavy.lock.owner")
        put(owner, "left by a crash\n")
        os.chmod(owner, 0o644)
        seen = out_of(self.heavy(["sh", "-c", 'ls -l "$1"; cat "$1"', "sh", owner, long], cwd=folder))
        self.assertTrue(seen.startswith("-rw-------"), repr(seen))

        holder = self.hold_slot()
        for last in ["one", "two"]:
            self.assertEqual(self.heavy(["echo", long, last], cwd=folder).returncode, 75)
        keys = {os.path.splitext(n)[0] for n in os.listdir(os.path.join(self.t, "heavy.lock.rejoin"))}
        self.assertEqual(len(keys), 2, "commands that differ past the stored part keep their own places")
        waiter = self.spawn(["echo", long, "three"], cwd=folder, AI_DEV_TEAM_LOCK_WAIT="60")
        ticket = os.path.join(self.queue, str(waiter.pid))
        wait_until("the waiter queues", lambda: queued(ticket))
        stored = read(ticket)
        mode = os.stat(ticket).st_mode & 0o777
        status = out_of(self.heavy(["--status"]))
        waiter.terminate()
        waiter.wait(timeout=30)
        holder.close()
        self.assertEqual(mode, 0o600)
        self.assertIn("echo a ]0;x", stored)
        self.assertNotIn("z" * 80, stored)
        self.assertIn("z" * 100, seen, "the clean-up finds a worktree's path in the holder's whole command")
        log = read(self.log).replace("\t", "")
        for what, shown in [("owner", seen), ("ticket", stored), ("log", log), ("status", status)]:
            with self.subTest(what):
                self.assertEqual(re.findall(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", shown), [], repr(shown))

    def test_run_heavy_cuts_long_commands_where_they_are_shown(self):
        files = ["test/some/folder/part_%03d_test.dart" % n for n in range(300)] + ["last/worktree"]
        owner = os.path.join(self.t, "heavy.lock.owner")
        running = self.spawn(["sh", "-c", "sleep 60", "sh"] + files)
        wait_until("it runs", lambda: os.path.exists(owner) and "last/worktree" in read(owner))
        waiting = err_of(self.heavy(["true"]))
        status, whole = out_of(self.heavy(["--status"])), out_of(self.heavy(["--status", "--whole"]))
        self.reap(running)
        for shown in (waiting, status):
            held = next(line for line in shown.split("\n") if "slot 1/1: " in line)
            command, _, place = held.partition("  [")
            self.assertIn("sh -c sleep 60 sh test/some/folder/part_000_test.dart", command)
            self.assertTrue(command.endswith(" ..."), command)
            self.assertLessEqual(len(command), 120 + len("  slot 1/1:  ..."))
            self.assertRegex(place, r"^/.*, since [0-9:]{8}, needs \d+ MB\]$")
            self.assertLess(len(shown), 1500)
        self.assertIn("last/worktree  [", whole, "the clean-up looks for a worktree's path in the whole command")

    def test_run_heavy_shows_and_stores_no_token_of_a_command(self):
        token = "gh" + "p_" + "Ab3x" * 9
        owner = os.path.join(self.t, "heavy.lock.owner")
        leaves = "cat \"$1\"; sh -c 'sleep 60; :' x " + token + " >/dev/null 2>&1 & sleep 0.3; cat \"$1\""
        run = self.heavy(["sh", "-c", leaves, "sh", owner, token], AI_DEV_TEAM_KEEP_CHILDREN="0")
        self.assertIn("<masked:github>", out_of(run))
        self.assertIn("left running", err_of(run))
        self.assertIn("sleep 60; : x <masked:github>", err_of(run))
        slow = self.heavy(["sh", "-c", "sleep 60", token], AI_DEV_TEAM_TIMEOUT="1")
        self.assertIn("<masked:github>", err_of(slow))
        shown = [out_of(run), err_of(run), err_of(slow), read(self.log)]
        self.assertNotIn(token, "".join(shown))

    def test_run_heavy_never_runs_more_than_any_waiting_caller_allows(self):
        self.hold_slot()
        callers = [self.spawn(["true"], AI_DEV_TEAM_AGED="0", AI_DEV_TEAM_LOCK_WAIT="4") for _ in range(2)]
        for c in callers:
            self.assertEqual(c.wait(timeout=60), 75, "every caller counts one slot")

    def test_run_heavy_logs_a_stopped_waiter_and_a_stopped_run(self):
        started = os.path.join(self.t, "started")
        pid_file = os.path.join(self.t, "pid")

        def stop_sleeper():
            try:
                os.kill(int(read(pid_file).strip()), signal.SIGTERM)
            except (OSError, ValueError):
                pass

        self.addCleanup(stop_sleeper)
        runner = self.spawn(["bash", "-c", "touch started; sleep 60 & echo $! > pid; wait"])
        wait_until("the run starts", lambda: os.path.exists(started) and os.path.exists(pid_file))
        waiter = self.spawn(["true"], AI_DEV_TEAM_LOCK_WAIT="60")
        ticket = os.path.join(self.queue, str(waiter.pid))
        wait_until("the waiter queues", lambda: os.path.exists(ticket))
        time.sleep(0.3)
        waiter.terminate()
        self.assertNotEqual(waiter.wait(timeout=30), 0)
        self.assertFalse(os.path.exists(ticket))
        self.assertEqual(self.log_codes(), ["143"], "the waiter")
        runner.terminate()
        self.assertEqual(runner.wait(timeout=30), 143)
        self.assertEqual(self.log_codes(), ["143", "143"], "the run")
        self.assertFalse(os.path.exists(os.path.join(self.t, "heavy.lock.owner")))

    def test_run_heavy_keeps_the_place_of_a_caller_that_reruns_after_exit_75(self):
        rejoin = os.path.join(self.t, "heavy.lock.rejoin")
        self.hold_slot()

        def give_up():
            self.assertEqual(self.heavy(["echo", "same"]).returncode, 75)

        def places():
            return [os.path.join(rejoin, n) for n in os.listdir(rejoin)]

        give_up()
        left = places()
        self.assertEqual(len(left), 1, left)
        first = epoch() - 200
        put(left[0], "%d\n" % first)
        callers = [
            self.spawn(["echo", word], AI_DEV_TEAM_LOCK_WAIT="60") for word in ("same", "same", "other")
        ]

        def arrival(child):
            try:
                return int(read(os.path.join(self.queue, str(child.pid))).split(" ")[0])
            except (OSError, ValueError):
                return None

        wait_until("all three queue", lambda: all(arrival(c) is not None for c in callers))
        got = [arrival(c) for c in callers]
        for c in callers:
            c.terminate()
            c.wait(timeout=30)
        self.assertEqual(got[:2].count(first), 1, "one rerun takes the place: %s" % got)
        self.assertGreater(got[2], first, "another command starts fresh: %s" % got)

        give_up()
        left = places()[0]
        old = time.time() - 900
        put(left, "%d\n" % first)
        os.utime(left, (old, old))
        give_up()
        self.assertNotEqual(read(places()[0]).strip(), str(first), "an old place expires")

    def test_run_heavy_bounds_live_fast_runs(self):
        bin_dir = os.path.join(self.t, "bin")
        os.makedirs(bin_dir)
        stub(bin_dir, "nproc", "echo 4")
        stub(bin_dir, "cat", ONLINE_CAT)
        stub(bin_dir, "pytest", 'touch "up.$$"; n=0; while [ ! -e stop ] && [ $n -lt 600 ]; do sleep 0.1; n=$((n+1)); done')
        put(os.path.join(self.t, "test_a.py"), "x\n")
        self.hold_slot()
        self.addCleanup(put, os.path.join(self.t, "stop"), "")
        real = os.environ["PATH"]
        env = {"PATH": "%s:%s" % (bin_dir, real), "REAL_PATH": real, "ONLINE": "0-3"}

        def fast():
            return self.spawn(["pytest", "test_a.py"], **env)

        def up():
            return sum(1 for n in os.listdir(self.t) if n.startswith("up."))

        live = []
        for n in (1, 2):
            live.append(fast())
            wait_until("a fast run starts", lambda: up() == n)
        third = fast()
        wait_until("the third run queues or starts", lambda: up() == 3 or "75" in self.log_codes())
        put(os.path.join(self.t, "stop"), "")
        self.assertEqual(third.wait(timeout=90), 75, "4 threads allow 2 fast runs")
        for c in live:
            self.assertEqual(c.wait(timeout=90), 0)
        self.assertEqual(self.heavy(["pytest", "test_a.py"], **env).returncode, 0, "ended runs free their places")

    def test_run_heavy_without_flock_queues_in_order(self):
        bin_dir = os.path.join(self.t, "bin")
        os.makedirs(bin_dir)
        self.only_these(bin_dir, [
            "bash", "sh", "env", "nproc", "awk", "sed", "grep", "cat", "date", "mkdir", "mv", "rm", "ls", "sleep",
            "stat", "tr", "cut", "head", "sort", "dirname", "df", "timeout", "nice", "tail", "wc", "touch", "cksum",
            "git", "true",
        ])

        def call(args, wait):
            return self.heavy(args, PATH=bin_dir, AI_DEV_TEAM_LOCK_WAIT=wait).returncode

        self.assertEqual(call(["sh", "-c", "exit 6"], "0"), 6)
        folder = os.path.join(self.t, "heavy.lock.d")
        self.assertFalse(os.path.exists(folder), "released")
        self.assertFalse(os.path.exists(os.path.join(self.t, "heavy.lock.owner")))

        me = os.getpid()
        ticket = os.path.join(self.queue, str(me))
        with open(ticket, "w") as f:
            f.write("1 %d 1\n" % me)
        self.assertEqual(call(["true"], "0"), 75, "an earlier live waiter goes first")
        os.remove(ticket)

        os.mkdir(folder)
        put(os.path.join(folder, "pid"), "%d\n" % me)
        self.assertEqual(call(["sh", "-c", "true"], "0"), 75, "held")
        put(os.path.join(folder, "pid"), "%d\n" % self.gone_pid())
        self.assertEqual(call(["sh", "-c", "exit 0"], "10"), 0, "a gone holder's lock is broken")
        self.assertEqual(self.log_codes(), ["6", "75", "75", "0"])

    def test_run_heavy_warns_on_a_shell_chain_of_heavy_commands(self):
        for script, warns in [
            ("true scripts/ci.sh > a.log 2>&1; true && true flutter test --no-pub", True),
            ("true cargo build\ntrue cargo test", True),
            ("true; true flutter test --no-pub > test.log", False),
            ("true && echo done", False),
        ]:
            with self.subTest(script):
                out = self.heavy(["bash", "-c", script])
                self.assertEqual(out.returncode, 0, "warning only")
                self.assertEqual("COST-23" in err_of(out), warns, err_of(out))


class RunHeavyFairQueue(HeavyCase):
    """Whose turn it is. Tickets are written by hand with arrivals far apart, so no result hangs on the clock."""

    def setUp(self):
        super().setUp()
        os.makedirs(self.queue)
        os.makedirs(os.path.join(self.t, "heavy.lock.rejoin"))
        self.waiting, self.held = {}, {}

    def folder(self, name):
        path = os.path.join(self.t, name)
        os.makedirs(path, exist_ok=True)
        return path

    def holder(self, number, folder, age=0):
        """A heavy command that runs in `folder` and started `age` s ago."""
        path = os.path.join(self.t, "heavy.lock" + (".%d" % number if number > 1 else ""))
        if path not in self.held:
            self.held[path] = open(path, "w")
            self.addCleanup(self.held[path].close)
            fcntl.flock(self.held[path], fcntl.LOCK_EX)
        put(path + ".owner", "build  [%s, since 01:00:00, needs 256 MB]\n%d\n" % (folder, os.getpid()))
        os.utime(path + ".owner", (epoch() - age,) * 2)

    def ticket(self, name, age, folder, old=False, need=256, lines=4):
        self.leave(name)
        child = self.sleeper(300)
        text = "%d %d 0\n%d\n%s  [%s, since 01:00:00, needs %d MB]\n%s" % (
            epoch() - age, child.pid, epoch(), name, folder, need, "" if old else "fair\n")
        self.waiting[name] = (os.path.join(self.queue, str(child.pid)), "".join(text.splitlines(True)[:lines]))

    def leave(self, name):
        """Takes a waiter out of the queue; returns its ticket."""
        path, text = self.waiting.pop(name, ("", ""))
        if os.path.exists(path):
            os.remove(path)
        return path, text

    def refresh(self):
        for path, text in self.waiting.values():
            put(path, text)

    def order(self, served=""):
        """The waiters in the order they start when one runs at a time: each goes to the log once it was first. A run in
        the directory `served` ended just before."""
        got, kept = [], dict(self.waiting)
        put(self.log, "torn line\n%d\t0\t9\t0\tslot\t%s\tx\t-\t1-1\n" % (epoch() - 15, served))
        while self.waiting:
            self.refresh()
            out = out_of(self.heavy(["--status"]))
            line = next(x for x in out.split("\n") if x.startswith("queue: "))
            self.assertIn("; %d caller(s) behind it" % (len(self.waiting) - 1), line)
            got.append(next(n for n in self.waiting if line.startswith(("queue: %s  [" % n, "queue: pid %s waits" % (
                os.path.basename(self.waiting[n][0]))))))
            place = self.leave(got[-1])[1].split("  [")[-1].split(", since ")[0]
            with open(self.log, "a", encoding="utf-8") as f:
                f.write("%d\t0\t9\t0\tslot\t%s\tx\t-\t1-1\n" % (epoch() - 15 + len(got), place))
        self.waiting = kept
        return got

    def caller(self, age, folder, **env):
        """A real caller that arrived `age` s ago and looks once."""
        text = subprocess.run(
            ["cksum"], input=("%s\ntrue" % folder).encode(), stdout=subprocess.PIPE, check=True).stdout.decode()
        put(os.path.join(self.t, "heavy.lock.rejoin", "-".join(text.split()) + ".1"), "%d\n" % (epoch() - age))
        self.refresh()
        return self.heavy(["true"], cwd=folder, **env)

    def test_run_heavy_one_directory_keeps_the_arrival_order(self):
        self.holder(1, "/p/a")
        for n in range(4):
            self.ticket("a%d" % n, 90 - n * 10, "/p/a", old=n == 2)
        self.assertEqual(self.order(), ["a0", "a1", "a2", "a3"])

    def test_run_heavy_shares_the_queue_between_directories(self):
        for n in range(4):
            self.ticket("a%d" % n, 100 - n, "/p/a")
        self.ticket("b0", 50, "/p/a b")
        self.ticket("b1", 49, "/p/a b")
        self.assertEqual(self.order(), ["a0", "b0", "a1", "b1", "a2", "a3"])
        self.ticket("c0", 20, "/p/c")
        self.assertEqual(self.order(), ["a0", "b0", "c0", "a1", "b1", "a2", "a3"])

    def test_run_heavy_counts_running_commands_of_a_directory(self):
        self.holder(1, "/p/a")
        self.holder(2, "/p/a")
        self.holder(3, "/p/b")
        self.ticket("a0", 90, "/p/a")
        self.ticket("b0", 80, "/p/b")
        self.ticket("b1", 70, "/p/b")
        self.ticket("c0", 60, "/p/c")
        self.ticket("c1", 50, "/p/c")
        self.ticket("c2", 40, "/p/c")
        self.assertEqual(self.order(), ["c0", "c1", "c2", "b0", "b1", "a0"])

    def test_run_heavy_directory_that_got_nothing_for_20_minutes_goes_first(self):
        self.holder(1, "/p/a", age=1450)
        self.ticket("a0", 1400, "/p/a")
        self.ticket("a1", 1300, "/p/a")
        self.ticket("b0", 1000, "/p/b")
        self.ticket("c0", 20, "/p/c")
        self.assertEqual(self.order(), ["a0", "b0", "c0", "a1"])

    def test_run_heavy_old_waiters_of_a_directory_just_served_keep_sharing(self):
        for n in range(4):
            self.ticket("a%d" % n, 1300 - n, "/p/a")
        self.ticket("b0", 20, "/p/b")
        self.assertEqual(self.order(served="/p/a"), ["b0", "a0", "a1", "a2", "a3"])
        self.holder(1, "/p/a")
        self.assertEqual(self.order(), ["b0", "a0", "a1", "a2", "a3"], "a start counts as an end does")

    def test_run_heavy_never_moves_an_older_version_before_an_earlier_arrival(self):
        self.holder(1, "/p/a")
        self.ticket("a0", 1400, "/p/a")
        self.ticket("old", 1300, "/p/b", old=True)
        self.ticket("c0", 20, "/p/c")
        self.assertEqual(self.order(), ["c0", "a0", "old"])

    def test_run_heavy_every_waiter_sees_the_same_order(self):
        odd = self.folder("b  [c, since \t\u1ea1] $(x) 'q")
        plain = self.folder("plain")
        self.holder(1, odd.replace("\t", " "))
        entries = [
            ("a0", 90, plain, False), ("a1", 80, plain, False), ("o0", 70, plain, True), ("b0", 60, odd, False),
            ("o1", 50, odd, True), ("a2", 40, plain, False), ("c0", 30, self.t, False),
        ]
        for name, age, folder, old in entries:
            self.ticket(name, age, folder.replace("\t", " "), old)
        order = ["a0", "c0", "a1", "b0", "o0", "o1", "a2"]
        for name, age, folder, old in entries:
            if old:
                continue
            with self.subTest(name):
                mine = self.leave(name)
                out = self.caller(age, folder)
                self.waiting[name] = mine
                self.assertEqual(out.returncode, 75)
                place = order.index(name)
                self.assertIn("queued behind %d caller(s)" % place if place else "at most 1 allowed", err_of(out))

    def test_run_heavy_never_goes_behind_an_older_version_that_waits_for_it(self):
        ages = {"n0": 90, "n1": 80, "old": 70, "n2": 60}
        self.ticket("n0", 90, "/p/a")
        self.ticket("n1", 80, "/p/a")
        self.ticket("n2", 60, "/p/b")
        for lines in (3, 1):
            with self.subTest("%d lines" % lines):
                self.ticket("old", 70, "/p/c", old=True, lines=lines)
                order = self.order()
                self.assertEqual(order, ["n0", "n2", "n1", "old"])
                before = order[:order.index("old")]
                self.assertEqual([n for n in ages if ages[n] > ages["old"] and n not in before], [])

    def test_run_heavy_ram_held_waiter_is_passed_only_while_young_and_only_from_behind(self):
        fake_proc(self.proc, total=10, used=5)
        mine, other = self.folder("mine"), self.folder("other")
        room = {"AI_DEV_TEAM_SLOTS": "9"}
        self.holder(1, other)
        self.ticket("big", 50, "/p/big", need=8000)
        self.assertEqual(self.caller(20, mine, **room).returncode, 0, "a young one that does not fit is passed")
        self.ticket("big", 300, "/p/big", need=8000)
        held = self.caller(20, mine, **room)
        self.assertEqual(held.returncode, 75)
        self.assertIn("queued behind 1 caller(s)", err_of(held))
        self.ticket("big", 300, other, need=8000)
        self.assertEqual(self.caller(20, mine, **room).returncode, 0, "one of a directory that runs less goes first")
        self.holder(1, other, age=1300)
        self.ticket("big", 1300, other, need=8000)
        self.assertEqual(self.caller(20, mine, **room).returncode, 75, "until that one got nothing for 20 minutes")

    def test_run_heavy_waiters_start_one_by_one_in_the_shared_order(self):
        busy = self.hold_slot()
        line = 'mkdir alone || echo overlap >> order; echo "$0" >> order; sleep 1.2; rmdir alone'
        callers = []
        for name, folder in [("a0", "a"), ("a1", "a"), ("a2", "a"), ("b0", "b"), ("c0", "c")]:
            before = epoch()
            callers.append(self.spawn(
                ["sh", "-c", 'cd "$1" && ' + line, name, self.t], cwd=self.folder(folder), AI_DEV_TEAM_LOCK_WAIT="90"))
            wait_until(name + " queues", lambda: queued(os.path.join(self.queue, str(callers[-1].pid))))
            wait_until("the next second", lambda: epoch() > before)
        busy.close()
        for c in callers:
            self.assertEqual(c.wait(timeout=120), 0)
        self.assertEqual(lines_of(os.path.join(self.t, "order")), ["a0", "b0", "c0", "a1", "a2"])

    def test_run_heavy_writes_a_lost_ticket_again(self):
        self.hold_slot()
        waiter = self.spawn(["true"], AI_DEV_TEAM_LOCK_WAIT="90")
        ticket = os.path.join(self.queue, str(waiter.pid))
        wait_until("it queues", lambda: queued(ticket))
        first = read(ticket).split("\n")[0]
        os.remove(ticket)
        wait_until("it queues again", lambda: queued(ticket))
        self.assertEqual(read(ticket).split("\n")[0], first)


# Names itself in the file `order` and runs until the file `stop` or `stop.<name>` is there, or the folder is gone.
UNTIL_STOPPED = (
    'echo "$0" >> "$1/order"; n=0; '
    'while [ -e "$1/order" ] && [ ! -e "$1/stop" ] && [ ! -e "$1/stop.$0" ] && [ $n -lt 900 ]; do sleep 0.1; n=$((n+1)); done'
)


class RunHeavyLoad(HeavyCase):
    """Starts by what the machine has free: no caller has a ceiling unless the test sets one."""

    def setUp(self):
        super().setUp()
        self.addCleanup(put, os.path.join(self.t, "stop"), "")

    def isolated(self, **more):
        over = {"AI_DEV_TEAM_SLOTS": None, "AI_DEV_TEAM_LOCK_WAIT": "60"}
        over.update(more)
        return super().isolated(**over)

    def project(self, need_gb):
        folder = os.path.join(self.t, "needs%s" % need_gb)
        put(os.path.join(folder, ".ai-dev-team/local.md"), "build_gb: %s\n" % need_gb)
        return folder

    def run_as(self, name, cwd=None, **env):
        return self.spawn(["sh", "-c", UNTIL_STOPPED, name, self.t], cwd=cwd, **env)

    def order(self):
        return lines_of(os.path.join(self.t, "order"))

    def started(self, name):
        wait_until("%s starts" % name, lambda: name in self.order())

    def stop(self, name):
        put(os.path.join(self.t, "stop." + name), "")

    def status(self, **env):
        return out_of(self.heavy(["--status"], **env))

    def waits(self, reason, **env):
        """The first waiter's line, once it names `reason`."""
        seen = []

        def named():
            seen.append(next((x for x in self.status(**env).split("\n") if x.startswith("queue: ")), ""))
            return reason in seen[-1]

        wait_until("a waiter waits: " + reason, named)
        return seen[-1]

    def cpu(self, share):
        """Keeps the fake CPU busy for share[0] % of the time; the caller may change it."""
        done = threading.Event()

        def tick():
            busy = ticks = 0
            while not done.is_set():
                ticks += 1000
                busy += share[0] * 10
                fake_proc(self.proc, busy=busy, ticks=ticks)
                done.wait(0.05)

        thread = threading.Thread(target=tick)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(done.set)
        return share

    def test_run_heavy_starts_beside_running_commands_while_the_machine_has_room(self):
        for name in ("one", "two", "three", "four"):
            self.run_as(name)
            self.started(name)
        status = self.status()
        for number in (1, 2, 3, 4):
            self.assertRegex(status, r"(?m)^slot %d/5: sh -c .* needs 1536 MB\]$" % number)
        self.assertIn("slot 5/5: free\n", status)
        self.assertIn("load: CPU 0% busy, RAM 6% in use, 15% with what running commands may still take (start gate 90%)",
                      status)

    def test_run_heavy_waits_for_the_cpu_and_starts_when_it_falls(self):
        share = self.cpu([95])
        gap = {"AI_DEV_TEAM_START_GAP": "1"}
        self.run_as("alone", **gap)
        self.started("alone")
        self.run_as("second", **gap)
        self.assertRegex(self.waits("CPU 9", **gap), r"waits first: CPU 9\d% busy \(start gate 90%\); 0 caller")
        put(os.path.join(self.t, "test_a.py"), "x\n")
        bin_dir = os.path.join(self.t, "bin")
        stub(bin_dir, "pytest", "exit 3")
        fast = self.heavy(["pytest", "test_a.py"], PATH="%s:%s" % (bin_dir, os.environ["PATH"]),
                          AI_DEV_TEAM_LOCK_WAIT="0", **gap)
        self.assertEqual(fast.returncode, 3, "the fast lane does not look at the CPU: " + err_of(fast))
        self.assertEqual(self.order(), ["alone"])
        self.waits("CPU 9", AI_DEV_TEAM_MAX_LOAD="94", **gap)
        share[0] = 80
        self.started("second")

    def test_run_heavy_queues_a_one_file_flutter_run_with_the_small_ram_need(self):
        put(os.path.join(self.t, "test/a_test.dart"), "x\n")
        bin_dir = os.path.join(self.t, "bin")
        stub(bin_dir, "flutter", 'exec sh -c "$UNTIL_STOPPED" flutter "$STOP_DIR"')
        stub(bin_dir, "dart", "exit 3")
        env = {"PATH": "%s:%s" % (bin_dir, os.environ["PATH"]), "AI_DEV_TEAM_START_GAP": "1"}
        share = self.cpu([95])
        self.run_as("alone", AI_DEV_TEAM_START_GAP="1")
        self.started("alone")
        put(os.path.join(self.t, ".ai-dev-team/local.md"), "build_gb: 8\n")
        test = ["test", "test/a_test.dart"]
        flutter = self.spawn(["flutter"] + test, UNTIL_STOPPED=UNTIL_STOPPED, STOP_DIR=self.t, **env)
        self.waits("CPU 9", **env)
        dart = self.heavy(["dart"] + test, AI_DEV_TEAM_LOCK_WAIT="0", **env)
        self.assertEqual(dart.returncode, 3, "dart stays in the fast lane: " + err_of(dart))
        share[0] = 10
        small = r"(?m)^slot \d+/\d+: flutter test test/a_test\.dart .* needs 1536 MB\]$"
        wait_until("it starts with the small need, not build_gb", lambda: re.search(small, self.status(**env)))
        put(os.path.join(self.t, "stop"), "")
        self.assertEqual(flutter.wait(timeout=90), 0)

    def test_run_heavy_counts_iowait_as_idle(self):
        self.cpu([40])
        self.assertRegex(self.status(AI_DEV_TEAM_START_GAP="1"), r"load: CPU (39|4[01])% busy")

    def test_run_heavy_counts_the_ram_running_commands_may_still_take(self):
        fake_proc(self.proc, total=10, used=2)
        holder = self.run_as("four", cwd=self.project(4))
        self.started("four")
        waiter = self.run_as("later", cwd=self.project(3.5))
        self.assertIn("RAM would reach 95% with the 3584 MB it needs (start gate 90%)", self.waits("RAM would"))
        scope = "cgroup/user.slice/user-1.slice/user@1.service/app.slice/ai-dev-team-heavy-%d-1.scope" % holder.pid
        put(os.path.join(self.t, scope, "memory.stat"), "anon 1000000000\nfile 9000000000\nshmem 73741824\n")
        self.started("later")
        self.assertIsNone(waiter.poll())

    def test_run_heavy_starts_at_once_when_nothing_runs_on_a_full_machine(self):
        fake_proc(self.proc, total=10, used=9.9)
        out = self.heavy(["sh", "-c", "exit 4"], cwd=self.project(20), AI_DEV_TEAM_LOCK_WAIT="0",
                         AI_DEV_TEAM_START_GAP="10")
        self.assertEqual(out.returncode, 4, err_of(out))

    def test_run_heavy_spaces_the_starts_of_waiters_that_poll_together(self):
        gap = {"AI_DEV_TEAM_START_GAP": "3"}
        fake_proc(self.proc, total=100, used=10)
        for n in range(5):
            self.run_as("w%d" % n, **gap)
        wait_until("all start", lambda: len(self.order()) == 5)
        owners = [os.path.join(self.t, "heavy.lock.owner")]
        owners += [os.path.join(self.t, "heavy.lock.%d.owner" % n) for n in (2, 3, 4, 5)]
        at = sorted(int(os.stat(f).st_mtime) for f in owners)
        self.assertGreaterEqual(min(b - a for a, b in zip(at, at[1:])), 3, at)

    def test_run_heavy_waiters_that_poll_together_never_overbook_the_ram(self):
        fake_proc(self.proc, total=10, used=1)
        folder = self.project(3)
        for n in range(6):
            self.run_as("w%d" % n, cwd=folder)
        wait_until("two start", lambda: len(self.order()) == 2)
        self.waits("RAM would reach 100%")
        time.sleep(3)
        self.assertEqual(len(self.order()), 2, "1 GB in use + 2 x 3 GB leave no room for a third under 9 GB")

    def test_run_heavy_start_lock_and_reservation_go_with_a_killed_process(self):
        fake_proc(self.proc, total=10, used=3)
        folder = self.project(4)
        locker = subprocess.Popen(
            [sys.executable, "-c", "import fcntl, sys, time\nf = open(sys.argv[1], 'w')\n"
             "fcntl.flock(f, fcntl.LOCK_EX)\nprint('held', flush=True)\ntime.sleep(60)",
             os.path.join(self.t, "heavy.lock.start")], stdout=subprocess.PIPE)
        self.addCleanup(locker.stdout.close)
        self.addCleanup(self.reap, locker)
        locker.stdout.readline()
        holder = self.run_as("holder", cwd=folder)
        wait_until("the first caller queues", lambda: queued(os.path.join(self.queue, str(holder.pid))))
        time.sleep(1)
        self.assertEqual(self.order(), [], "one start at a time")
        locker.kill()
        self.started("holder")
        # The second runs in its own systemd scope or session, as commands do outside these tests.
        second = self.run_as("second", cwd=folder, AI_DEV_TEAM_KEEP_CHILDREN=None)
        self.waits("RAM would reach 110%")
        holder.kill()
        self.started("second")
        self.run_as("third", cwd=folder)
        self.waits("RAM would reach 110%")
        self.assertIn("slot 1/2: sh -c", self.status(), "the slot number is used again")
        second.kill()
        self.started("third")

    def test_run_heavy_small_command_passes_a_big_one_for_a_while(self):
        fake_proc(self.proc, total=10, used=1)
        aged = {"AI_DEV_TEAM_AGED": "8"}
        self.run_as("runs", cwd=self.project(1), **aged)
        self.started("runs")
        big = self.run_as("big", cwd=self.project(8), **aged)
        self.waits("RAM would reach 100%")
        self.run_as("small", cwd=self.project(1), **aged)
        self.started("small")
        self.assertNotIn("big", self.order())
        arrived = int(read(os.path.join(self.queue, str(big.pid))).split(" ")[0])
        wait_until("the big one ages", lambda: epoch() > arrived + 8)
        self.run_as("late", cwd=self.project(1), **aged)
        self.assertIn("1 caller(s) behind it", self.waits("1 caller(s) behind"))
        self.stop("small")
        time.sleep(3)
        self.assertEqual(self.order(), ["runs", "small"], "nobody passes it any more")
        self.stop("runs")
        self.started("big")
        self.stop("big")
        self.started("late")

    def test_run_heavy_ceiling_is_optional_and_drains_for_its_waiter(self):
        self.run_as("a")
        self.started("a")
        self.run_as("alone", AI_DEV_TEAM_SLOTS="1", AI_DEV_TEAM_AGED="4")
        self.waits("1 heavy command(s) running, at most 1 allowed for it")
        self.run_as("b", AI_DEV_TEAM_AGED="4")
        self.started("b")
        self.assertRegex(self.status(AI_DEV_TEAM_SLOTS="1"), r"(?m)^slot 2/1: sh -c ", "a holder past the ceiling")
        self.stop("a")
        self.stop("b")
        self.started("alone")

    def test_run_heavy_reads_the_files_of_older_versions(self):
        os.makedirs(self.queue)
        me = os.getpid()
        with open(os.path.join(self.t, "heavy.lock.2"), "w") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            owner = os.path.join(self.t, "heavy.lock.2.owner")
            put(owner, "cargo build  [/p/old, since 01:00:00]\n%d\n" % me)
            os.utime(owner, (time.time() - 60,) * 2)
            fake_proc(self.proc, total=10, used=4)
            status = self.status()
            self.assertIn("slot 1/3: free\nslot 2/3: cargo build  [/p/old, since 01:00:00]\nslot 3/3: free\n", status)
            self.assertIn("RAM 40% in use, 55% with what", status, "a holder without a need counts 1.5 GB")
            put(owner, "")
            self.assertIn("55% with what", self.status(), "nor does a half-written file hide it")

            ticket = os.path.join(self.queue, str(me))
            fake_proc(self.proc)
            put(ticket, "%d %d 2\n%d\nnpm test  [/p/old, since 01:00:00]\n" % (epoch() - 5, me, epoch()))
            self.assertEqual(self.heavy(["true"], AI_DEV_TEAM_LOCK_WAIT="0").returncode, 75, "it counts 2, 1 runs")
            put(ticket, "%d %d 1\n%d\nnpm test  [/p/old, since 01:00:00]\n" % (epoch() - 5, me, epoch()))
            self.assertEqual(self.heavy(["true"], AI_DEV_TEAM_LOCK_WAIT="0").returncode, 0, "it cannot start yet")
            os.remove(ticket)
            waiter = self.run_as("new", AI_DEV_TEAM_SLOTS="1")
            wait_until("it queues", lambda: queued(os.path.join(self.queue, str(waiter.pid))))
            mine = lines_of(os.path.join(self.queue, str(waiter.pid)))
            self.assertRegex(mine[0], r"^[0-9]+ %d 1$" % waiter.pid)
            self.assertRegex(mine[1], r"^[0-9]+$")

    def key(self, args, cwd=None):
        """What the log calls runs of this command in this directory."""
        both = "%s\n%s" % (cwd or self.t, " ".join(args))
        return subprocess.run(["cksum"], input=both.encode(), stdout=subprocess.PIPE).stdout.decode().strip().replace(" ", "-")

    def record(self, args, peak, code=0, cwd=None):
        with open(self.log, "a", encoding="utf-8") as f:
            f.write("%d\t0\t9\t%s\tslot\t%s\tx\t%s\t%s\n" % (epoch(), code, cwd or self.t, peak, self.key(args, cwd)))

    def two_running(self, peak):
        """Two of four commands that needed `peak` MB before run on a machine whose RAM is 55 % in use."""
        fake_proc(self.proc, total=19.9, used=1)
        for name in ("one", "two", "three", "four"):
            self.record(["sh", "-c", UNTIL_STOPPED, name, self.t], peak)
        for name in ("one", "two"):
            self.run_as(name)
            self.started(name)
        fake_proc(self.proc, total=19.9, used=19.9 * 0.55)

    def test_run_heavy_starts_more_commands_that_used_little_before(self):
        self.two_running(1024)
        for name in ("three", "four"):
            self.run_as(name)
            self.started(name)

    def test_run_heavy_holds_back_a_command_that_used_much_before(self):
        self.two_running(4096)
        self.run_as("three")
        self.assertRegex(self.waits("with the 4915 MB it needs"), r"RAM would reach 12\d% with the 4915 MB it needs")
        self.assertEqual(self.order(), ["one", "two"])

    def test_run_heavy_takes_the_need_from_the_log(self):
        local = os.path.join(self.t, ".ai-dev-team/local.md")
        me = ["sh", "-c", 'sed -n "1s/.*needs \\([0-9]*\\) MB.*/\\1/p" "$1"', "sh", os.path.join(self.t, "heavy.lock.owner")]

        def need(*runs, build=None, cwd=None):
            """The need this command counts after `runs`, each a peak and an exit code."""
            put(local, "build_gb: %s\n" % build if build else "")
            put(self.log, "")
            for peak, code in runs:
                self.record(me, peak, code, cwd=cwd)
            out = self.heavy(me)
            self.assertEqual(out.returncode, 0, err_of(out))
            return int(out_of(out))

        for expected, why, got in [
            (1536, "no run", need()),
            (2560, "no run, build_gb", need(build=2.5)),
            (1200, "20 % more, whatever build_gb says", need((1000, 0), build=2.5)),
            (2560, "a small failed run keeps build_gb", need((1, 1), build=2.5)),
            (4800, "a small failed run keeps the peak before it", need((4000, 0), *[(100, 1)] * 6)),
            (4800, "a big failed run", need((1000, 0), (4000, 1))),
            (6000, "the highest of five", need((5000, 0), *[(1000, 0)] * 4)),
            (1200, "only the last five", need((5000, 0), *[(1000, 0)] * 5)),
            (256, "the least", need((1, 0))),
            (4800, "killed at its cap", need((1000, 0), (4000, 137))),
            (1200, "killed, then five whole runs", need((4000, 137), *[(1000, 0)] * 5)),
            (4800, "timed out early", need((4000, 0), *[(100, 124)] * 6)),
            (1536, "stopped at the start", need((100, 143))),
            (1536, "in another directory", need((4000, 0), cwd=os.path.join(self.t, "x"))),
        ]:
            with self.subTest(why):
                self.assertEqual(got, expected)
        for value in ("-", "", "0", "12x", "-5", "1e9", "999999999999"):
            with self.subTest(value):
                self.assertEqual(need((value, 0)), 1536, "not recorded")
        put(self.log, "%d\t0\t9\t0\tslot\t%s\t%s\n" % (epoch(), self.t, " ".join(me)[:80]))
        self.assertEqual(int(out_of(self.heavy(me))), 1536, "a line of an older version")

    def test_run_heavy_records_the_peak_without_page_cache(self):
        env = self.scope_stubs()
        bin_dir = os.path.join(self.t, "bin")
        stub(bin_dir, "systemctl", 'case "$*" in *"-p Result"*) [ -e "%s/oom" ] && echo oom-kill ;; esac' % self.t)
        # Every pause between two readings leaves a line, so the command knows when its RAM was read.
        stub(bin_dir, "sleep", 'echo "$1" >> "%s/naps"; exec /bin/sleep "$@"' % self.t)
        measured = [
            "sh", "-c",
            'root=$1; d=$root/cgroup/user.slice/user-1.slice/user@1.service/app.slice/ai-dev-team-heavy-$PPID-1.scope\n'
            'naps() { cat "$root/naps" 2>/dev/null | wc -l; }\n'
            'use() { printf "anon %d\\nfile 9000000000\\nshmem 1048576\\n" "$1" > "$d/new"; mv "$d/new" "$d/memory.stat"\n'
            '  c=$(naps); n=0\n'
            '  while [ $(naps) -lt $((c + 2)) ] && [ $n -lt 300 ]; do /bin/sleep 0.1; n=$((n + 1)); done; }\n'
            'mkdir -p "$d"; use 1047527424; use 10485760; rm -r "$d"; exit "$(cat "$root/code")"', "sh", self.t,
        ]

        def run(code):
            put(os.path.join(self.t, "code"), str(code))
            out = self.heavy(measured, **dict(env, AI_DEV_TEAM_TIMEOUT="0"))
            row = lines_of(self.log)[-1].split("\t")
            self.assertEqual((out.returncode, len(row)), (code, 9), err_of(out))
            self.assertEqual(row[3:6], [str(code), "slot", self.t])
            self.assertTrue(row[6].startswith("sh -c root=$1; "), "the seven columns older versions read")
            return row[7:]

        self.assertEqual(run(3), ["1000", self.key(measured)])
        self.assertLessEqual(max(float(x) for x in lines_of(self.t + "/naps")), 0.2, "a short peak is read too")
        put(os.path.join(self.t, "oom"), "")
        self.assertEqual(run(137)[0], str(53 * 1024), "killed at its cap: it needs at least that")

    def test_run_heavy_measures_a_real_scope_and_leaves_no_helper(self):
        try:
            works = self.run_cmd(["systemd-run", "--user", "--scope", "--quiet", "true"]).returncode == 0
        except OSError:
            works = False
        if not works:
            self.skipTest("no systemd user scope here")
        # a file on tmpfs is held in RAM and rightly counts, so the page cache needs a folder on a disk
        folders = [self.t, "/var/tmp", os.path.dirname(os.path.abspath(__file__))]
        disk = next((folder for folder in folders if os.access(folder, os.W_OK) and out_of(
            self.run_cmd(["stat", "-f", "-c", "%T", folder])).strip() not in ("", "tmpfs", "ramfs")), None)
        if disk is None:
            self.skipTest("no writable folder on a disk here")
        script = os.path.join(self.t, "job.py")
        # the file has no name, so nothing stays behind even when the job is killed
        put(script, "import sys, tempfile, time\nheld = bytearray(64 << 20)\n"
                    "with tempfile.TemporaryFile(dir=sys.argv[1]) as f:\n"
                    "    for _ in range(300):\n        f.write(held[:1 << 20])\n    f.flush()\n    time.sleep(2)\n")
        out = self.heavy([sys.executable, script, disk], AI_DEV_TEAM_KEEP_CHILDREN=None, AI_DEV_TEAM_CGROUP_DIR=None)
        self.assertEqual((out.returncode, err_of(out)), (0, ""), "no helper is taken for a leak of the command")
        peak = int(lines_of(self.log)[-1].split("\t")[7])
        self.assertTrue(64 <= peak < 200, "64 MB held, 300 MB in the page cache: %d" % peak)

    def test_run_heavy_reads_commands_cut_inside_a_character(self):
        utf8 = {"LC_ALL": "C.UTF-8"}
        fake_proc(self.proc, total=10, used=2)
        self.run_as("four", cwd=self.project(4))
        self.started("four")
        folder = self.project(5)
        for pad in ("x ", "xx ", "xxx "):
            with self.subTest(pad):
                waiter = self.spawn(["sh", "-c", "sleep 0", pad + "\u1ea1" * 60], cwd=folder, **utf8)
                ticket = os.path.join(self.queue, str(waiter.pid))
                wait_until("it queues", lambda: os.path.exists(ticket) and read_bytes(ticket).count(b"\n") == 4)
                self.assertLessEqual(len(read(ticket).split("\n")[2].split("  [")[0].encode()), 80)
                out = self.heavy(["--status"], **utf8)
                self.assertEqual(out.returncode, 0, err_of(out))
                self.assertIn("RAM would reach 110% with the 5120 MB it needs", out_of(out))
                self.assertIn("last 60 min: ", out_of(out))
                self.reap(waiter)
        self.assertEqual(len(lines_of(self.log)), 3, "the log reads as UTF-8")
        fake_proc(self.proc, total=10, used=8)
        me = os.getpid()
        for need, shown in [(b"6144", "6144"), (b"", "1536"), (b"9999999999", "1536")]:
            with self.subTest(need):
                with open(os.path.join(self.queue, str(me)), "wb") as f:
                    f.write(b"%d %d 0\n%d\nsh \xe1\xba  [/p, since 01:00:00, needs %s MB]\n" % (epoch(), me, epoch(), need))
                out = self.heavy(["--status"], **utf8)
                self.assertEqual(out.returncode, 0, err_of(out))
                self.assertIn("with the %s MB it needs" % shown, out.stdout.decode(errors="replace"))

    def test_run_heavy_counts_the_ram_of_fast_runs(self):
        put(os.path.join(self.t, "test_a.py"), "x\n")
        bin_dir = os.path.join(self.t, "bin")
        stub(bin_dir, "pytest", 'echo up >> up; n=0; while [ ! -e stop ] && [ $n -lt 900 ]; do sleep 0.1; n=$((n+1)); done')
        env = {"PATH": "%s:%s" % (bin_dir, os.environ["PATH"]), "AI_DEV_TEAM_LOCK_WAIT": "0"}
        fake_proc(self.proc, total=10, used=6.2)
        self.hold_slot()
        put(os.path.join(self.t, "heavy.lock.owner"), "make  [/p, since 01:00:00, needs 1 MB]\n%d\n" % os.getpid())
        self.record(["pytest", "test_a.py"], 1280)
        self.spawn(["pytest", "test_a.py"], **env)
        wait_until("it starts", lambda: lines_of(os.path.join(self.t, "up")) == ["up"])
        self.assertIn("in use, 77% with what", self.status(), "1.5 GB: 1280 MB and 20 %")
        self.assertEqual(self.heavy(["pytest", "test_a.py"], **env).returncode, 75, "6.2 + 2 x 1.5 is over 9 GB")
        put(os.path.join(self.t, "stop"), "")
        wait_until("it ends", lambda: "in use, 62% with what" in self.status())
        put(os.path.join(self.t, "heavy.lock.fast", str(os.getpid())), "%d\n" % os.getpid())
        put(os.path.join(self.t, "heavy.lock.fast", str(self.gone_pid())), "1 9000\n")
        self.assertIn("in use, 77% with what", self.status(), "an older version's run; none of a dead one")

    def scope_stubs(self):
        """The environment for a machine of 16 threads whose systemd-run only notes its arguments."""
        bin_dir = os.path.join(self.t, "bin")
        real = os.environ["PATH"]
        stub(bin_dir, "nproc", "echo 16")
        stub(bin_dir, "cat", ONLINE_CAT)
        stub(bin_dir, "systemctl", "exit 1")
        stub(bin_dir, "systemd-run", 'case "$*" in *--unit=*) echo "$*" >> "%s/scopes"; while [ "$1" != -- ]; do '
             'shift; done; shift; exec "$@" ;; esac' % self.t)
        return {"PATH": "%s:%s" % (bin_dir, real), "REAL_PATH": real, "ONLINE": "0-15", "CARGO_BUILD_JOBS": None,
                "AI_DEV_TEAM_KEEP_CHILDREN": None, "AI_DEV_TEAM_MAX_GB": None}

    def test_run_heavy_sizes_jobs_and_cap_from_what_is_free_at_the_start(self):
        env = self.scope_stubs()
        local = os.path.join(self.t, ".ai-dev-team/local.md")
        jobs = ["sh", "-c", 'echo "$AI_DEV_TEAM_JOBS $CARGO_BUILD_JOBS"']

        def sized(**more):
            out = self.heavy(jobs, **dict(env, **more))
            self.assertEqual(out.returncode, 0, err_of(out))
            return out_of(out).strip(), re.findall(r"Memory(?:High|Max)=\S+", lines_of(self.t + "/scopes")[-1])

        put(local, "heavy_workers: 77\nheavy_slots: 1\nheavy_min_free_gb: 30\n")
        self.assertEqual(sized(), ("16 16", ["MemoryMax=53G"]), "57.6 GB less 4 in use")
        fake_proc(self.proc, total=10, used=8)
        self.assertEqual(sized(), ("2 2", ["MemoryMax=4G"]), "never under 4 GB and 2 jobs")
        put(local, "build_gb: 5.5\n")
        self.assertEqual(sized()[1], ["MemoryMax=6G"], "never under the need")
        self.record(jobs, 9000, 137)
        self.assertEqual(sized()[1], ["MemoryMax=6G"], "a kill at the cap does not raise the cap of the rerun")
        self.record(jobs, 6500, 1)
        self.assertEqual(sized()[1], ["MemoryMax=8G"], "what a failed run held without being killed does")
        for _ in range(5):
            self.record(jobs, 100)
        self.assertEqual(sized()[1], ["MemoryMax=6G"], "small runs never lower it under build_gb")
        self.record(jobs, 6500)
        self.assertEqual(sized()[1], ["MemoryMax=8G"], "what a whole run needed raises it")
        put(local, "build_gb: 5.5\nheavy_max_gb: 20\n")
        fake_proc(self.proc)
        self.assertEqual(sized(), ("10 10", ["MemoryMax=20G"]), "the user's cap")
        put(local, "")

        self.run_as("beside")
        self.started("beside")
        self.assertEqual(sized()[1], ["MemoryMax=52G"], "1.5 GB kept for the one that runs")
        self.cpu([50])
        got = int(sized(AI_DEV_TEAM_START_GAP="1")[0].split(" ")[0])
        self.assertIn(got, (7, 8), "half of 16 threads are idle")

    def test_run_heavy_status_and_clean_up_see_a_holder_on_a_high_slot(self):
        repo = os.path.join(self.t, "repo")
        put(os.path.join(repo, ".ai-dev-team/workspace/02_tasks.md"),
            "| ID | Task | Status |\n|---|---|---|\n| T1 | a | done |\n")
        put(os.path.join(repo, "target/debug/incremental/a"), "x")
        put(os.path.join(repo, ".gitignore"), "target/\n.ai-dev-team/\n")
        self.git(self.t, "init", "-q", "repo")
        self.git(repo, "add", ".")
        self.git(repo, "commit", "-qm", "init")
        kept = os.path.join(repo, "target/debug/incremental/a")

        def clean(*args):
            env = {"AI_DEV_TEAM_LOCK": os.path.join(self.t, "heavy.lock"), "AI_DEV_TEAM_PROC_SCAN": "0",
                   "AI_DEV_TEAM_DISK_MIN_MB": "0", "AI_DEV_TEAM_SLOTS": None}
            return out_of(self.script("rule-checks.sh", args, cwd=repo, env=env))

        with open(os.path.join(self.t, "heavy.lock.5"), "w") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            put(os.path.join(self.t, "heavy.lock.5.owner"), "make  [/p, since 01:00:00, needs 1 MB]\n%d\n" % os.getpid())
            self.assertIn("slot 5/6: make  [/p, since 01:00:00, needs 1 MB]\nslot 6/6: free\n", self.status())
            disk = clean("disk", repo, "999999", "--fix")
            self.assertIn("kept the build output of done tasks: a heavy command is running", disk)
            self.assertTrue(os.path.exists(kept), disk)
            ended = clean("end-clean", repo, "--fix")
            self.assertFalse(os.path.exists(kept), "the end of a run waits for nothing: " + ended)
        self.assertIn("slot 1/1: free\n", self.status())


if __name__ == "__main__":
    unittest.main()
