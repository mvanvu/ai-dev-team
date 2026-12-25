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


def lines_of(path):
    try:
        return read(path).split("\n")[:-1]
    except OSError:
        return []


def queued(ticket):
    try:
        return len(lines_of(ticket)) == 3
    except ValueError:
        return False


class HeavyCase(Case):
    def setUp(self):
        super().setUp()
        self.queue = os.path.join(self.t, "heavy.lock.queue")
        self.log = os.path.join(self.t, "heavy.lock.log")

    def isolated(self, **more):
        over = dict(LIMITS)
        over.update({
            "AI_DEV_TEAM_LOCK": os.path.join(self.t, "heavy.lock"),
            "AI_DEV_TEAM_SLOTS": "1",
            "AI_DEV_TEAM_LOCK_WAIT": "0",
            "AI_DEV_TEAM_MIN_FREE_GB": "0",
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
                "AI_DEV_TEAM_MIN_FREE_GB": "0",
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
        self.assertIn("queued behind 1 earlier", err_of(aged))

    def test_run_heavy_sizes_slots_and_jobs_from_the_machine_not_from_local_md(self):
        bin_dir = os.path.join(self.t, "bin")
        os.makedirs(bin_dir)
        real_path = os.environ["PATH"]
        stub(bin_dir, "nproc", "echo 16")
        stub(bin_dir, "cat", ONLINE_CAT)
        stub(
            bin_dir,
            "awk",
            'case "$1" in\n'
            "  '/^MemAvailable:/ {print'*) echo 1; exit ;;\n"
            "  '/^MemTotal:/ {print'*) echo 'MemTotal: 67108864 kB' | PATH=\"$REAL_PATH\" awk \"$1\"; exit ;;\n"
            "esac\n"
            'PATH="$REAL_PATH" exec awk "$@"',
        )
        put(
            os.path.join(self.t, ".ai-dev-team/local.md"),
            "---\nheavy_slots: 1\nheavy_workers: 77\nheavy_max_gb: 100\n---\n",
        )

        def run(args):
            env = dict(LIMITS)
            env.update({
                "PATH": "%s:%s" % (bin_dir, real_path),
                "REAL_PATH": real_path,
                "ONLINE": "0-15",
                "AI_DEV_TEAM_LOCK": os.path.join(self.t, "heavy.lock"),
                "AI_DEV_TEAM_LOCK_WAIT": "2",
                "AI_DEV_TEAM_SLOTS": None,
                "AI_DEV_TEAM_JOBS": None,
                "AI_DEV_TEAM_MIN_FREE_GB": None,
                "AI_DEV_TEAM_MAX_GB": None,
                "CARGO_BUILD_JOBS": None,
                "AI_DEV_TEAM_HEAVY_HELD": None,
            })
            return out_of(self.script("run-heavy.sh", args, cwd=self.t, env=env))

        status = run(["--status"])
        self.assertIn("slot 4/4: free", status, "16 threads / 4")
        self.assertEqual(run(["sh", "-c", "echo $CARGO_BUILD_JOBS"]).strip(), "4")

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

        def run(line, min_free):
            return self.heavy(line.split(" "), PATH=path, AI_DEV_TEAM_MIN_FREE_GB=min_free)

        for line in [
            "flutter test test/a_test.dart",
            "flutter test --no-pub -j 2 -r expanded test/a_test.dart test/b_test.dart test/c_test.dart"
            " test/d_test.dart test/e_test.dart",
            "dart test test/a_test.dart",
            "npx vitest run --maxWorkers=8 test/a.test.ts",
            "npx --no-install jest test/a.test.ts -t adds",
            "pnpm exec vitest run test/a.test.ts",
            "yarn jest --watchAll=false test/a.test.ts",
            "pytest -q test/test_a.py::test_one",
            "vendor/bin/phpunit --filter adds test/ATest.php",
            "node --test test/a.test.ts",
            "flutter test --reporter expanded --name adds --plain-name adds --update-goldens -j4 --timeout=2x"
            " test/a_test.dart",
            "npx jest --runInBand --ci --config jest.unit.js test/a.test.ts",
            "pytest -x -k one --tb=short -n 2 test/test_a.py",
            "vendor/bin/phpunit --colors=never --testdox test/ATest.php",
        ]:
            with self.subTest(line):
                out = run(line, "0")
                self.assertEqual(out.returncode, 3, "runs beside a held slot: %s: %s" % (line, err_of(out)))
                self.assertIn("held=no", out_of(out), "a heavy command inside it still queues")
                self.assertNotIn("nice=0", out_of(out), "low priority")
        for line in [
            "flutter test",
            "flutter test test",
            "flutter test test/a_test.dart test",
            "flutter test test/a_test.dart test/b_test.dart test/c_test.dart test/d_test.dart test/e_test.dart"
            " test/f_test.dart",
            "flutter test integration_test/app_test.dart",
            "flutter test -d linux test/a_test.dart",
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
            "flutter test --platform=chrome test/a_test.dart",
        ]:
            with self.subTest(line):
                self.assertEqual(run(line, "0").returncode, 75, "must queue: " + line)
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
                self.assertEqual(run(line, "0").returncode, 75, "must queue: " + config)
                put(file, "plain\n")
                self.assertEqual(run(line, "0").returncode, 3, "a plain %s: %s" % (config, line))
                os.remove(file)
        if os.path.exists("/proc/meminfo"):
            self.assertEqual(run("flutter test test/a_test.dart", "99999").returncode, 75, "low RAM queues")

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
        self.assertTrue(all(len(r) == 7 and r[5] == self.t for r in got), got)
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
        self.assertEqual(sum(1 for r in kept if len(r) == 7), 6, "no line lost beside a trim")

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

    def test_run_heavy_slot_count_ignores_the_callers_cpu_affinity(self):
        bin_dir = os.path.join(self.t, "bin")
        os.makedirs(bin_dir)
        path = os.environ["PATH"]
        self.only_these(bin_dir, [
            "bash", "sh", "awk", "sed", "grep", "date", "mkdir", "mv", "rm", "ls", "sleep", "stat", "tr", "cut", "head",
            "sort", "dirname", "df", "timeout", "nice", "tail", "wc", "touch", "cksum", "git", "true", "flock",
        ])
        put(os.path.join(self.t, ".ai-dev-team/local.md"), "build_gb: 0.1\n")

        def sized(online, allowed):
            """Slots shown by --status, then the jobs a command gets."""

            def call(args):
                return out_of(self.heavy(
                    args, clean=True, PATH=bin_dir, REAL_PATH=path, ONLINE=online, ALLOWED=allowed,
                    AI_DEV_TEAM_MAX_GB="0", AI_DEV_TEAM_SLOTS=None, AI_DEV_TEAM_JOBS=None, CARGO_BUILD_JOBS=None,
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
        bin_dir = os.path.join(self.t, "bin")
        os.makedirs(bin_dir)
        path = os.environ["PATH"]
        # 64 GB in every machine, so only build_gb decides the slots.
        awk = (
            "case \"$1\" in '/^MemTotal:/ {print'*) echo 'MemTotal: 67108864 kB' | PATH=\"$REAL_PATH\" awk \"$1\";"
            " exit ;; esac\n"
            'PATH="$REAL_PATH" exec awk "$@"'
        )
        stub(bin_dir, "cat", ONLINE_CAT)
        stub(bin_dir, "awk", awk)
        put(os.path.join(self.t, ".ai-dev-team/local.md"), "build_gb: 2.5\n")

        def check(locale):
            status = out_of(self.heavy(
                ["--status"], clean=True, PATH="%s:%s" % (bin_dir, path), REAL_PATH=path, ONLINE="0-255",
                LC_NUMERIC=locale, AI_DEV_TEAM_SLOTS=None,
            ))
            slots = sum(1 for line in status.split("\n") if line.startswith("slot "))
            self.assertEqual(slots, 25, "64 GB / 2.5 GB with LC_NUMERIC=%s: %s" % (locale, status))
            _, found, memory = status.partition("memory: ")
            if found:
                free = memory.split(" ")[0]
                self.assertRegex(free, r"^[0-9]+\.[0-9]+$", "LC_NUMERIC=%s: %s" % (locale, memory))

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

    def test_run_heavy_status_names_the_waiter_that_holds_a_free_slot_back(self):
        self.hold_slot()
        os.makedirs(self.queue)
        other = self.sleeper(60)
        me = os.getpid()

        def line(age, count, command, behind):
            now = epoch()
            put(os.path.join(self.queue, str(me)), "%d %d %d\n%d\n%s" % (now - age, me, count, now, command))
            nxt = os.path.join(self.queue, str(other.pid))
            if behind:
                put(nxt, "%d %d 4\n%d\n" % (now, other.pid, now))
            elif os.path.exists(nxt):
                os.remove(nxt)
            out = out_of(self.heavy(["--status"], AI_DEV_TEAM_SLOTS="4", AI_DEV_TEAM_AGED="20"))
            return next((x for x in out.split("\n") if x.startswith("queue: ")), "")

        named = "build all  [/p/one, since 01:00:00]\n"
        who = "queue: build all  [/p/one, since 01:00:00] holds 1 later caller(s) back from a free slot: "
        gate = "it waits at its memory or I/O gate, or starts within seconds"
        got = [
            line(25, 1, named, True),
            line(100, 1, named, True),
            line(100, 4, named, True),
            line(100, 1, "", True),
            line(1, 1, named, True),
            line(1, 4, named, True),
            line(100, 1, named, False),
        ]
        other.kill()
        other.wait()
        self.assertEqual(got, [
            who + "it counts 1 slot(s), 1 in use",
            who + "it counts 1 slot(s), 1 in use; " + gate,
            who + gate,
            "queue: pid %d holds 1 later caller(s) back from a free slot: it counts 1 slot(s), 1 in use" % me,
            "",
            "",
            "",
        ])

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

    def test_run_heavy_low_slot_count_holds_free_slots_only_for_a_while(self):
        def settings(slots):
            return {"AI_DEV_TEAM_SLOTS": slots, "AI_DEV_TEAM_AGED": "6", "AI_DEV_TEAM_LOCK_WAIT": "25"}

        def status():
            return out_of(self.heavy(["--status"], **settings("4")))

        holder = self.hold_slot()
        low = self.spawn(["sh", "-c", "echo low >> order"], **settings("1"))
        ticket = os.path.join(self.queue, str(low.pid))
        wait_until("the low caller queues", lambda: os.path.exists(ticket))
        self.assertNotIn("queue: ", status(), "nobody waits behind it")
        arrived = int(read(ticket).split(" ")[0])
        wait_until("the low caller ages", lambda: epoch() >= arrived + 6)
        later = [self.spawn(["sh", "-c", "echo later >> order"], **settings("4")) for _ in range(2)]
        wait_until(
            "both later callers queue", lambda: all(queued(os.path.join(self.queue, str(c.pid))) for c in later)
        )
        held = status()
        codes = [c.wait(timeout=60) for c in [low] + later]
        self.assertEqual(codes, [0, 0, 0], "all start while slot 1 stays held")
        holder.close()
        self.assertEqual(read(os.path.join(self.t, "order")), "low\nlater\nlater\n")
        line = next((x for x in held.split("\n") if x.startswith("queue: ")), None)
        self.assertIsNotNone(line, held)
        self.assertIn("sh -c echo low >> order  [", line)
        self.assertIn("holds 2 later caller(s) back", line)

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


if __name__ == "__main__":
    unittest.main()
