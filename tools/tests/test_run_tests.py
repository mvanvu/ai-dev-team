"""tools/run_tests.py on folders of small test files, and its count of this folder's tests."""
import contextlib
import io
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS))

import run_tests  # noqa: E402

GREEN = "import unittest\nclass A(unittest.TestCase):\n    def test_a(self): pass\n    def test_b(self): pass\n"
RED = "import unittest\nclass R(unittest.TestCase):\n    def test_r(self): self.fail('broken here')\n"
LINUX = sys.platform.startswith("linux")


class RunnerCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def put(self, **files):
        for name, body in files.items():
            with open(os.path.join(self.folder, name + ".py"), "w", encoding="utf-8") as file:
                file.write(body)

    def run_it(self, *args, **options):
        options = {"jobs": 4, "seconds": {}, "alone": (), "one_by_one": "", **options}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = run_tests.main(list(args), self.folder, **options)
        return code, out.getvalue()

    def logged(self, name, seconds=0.3):
        """A test file that logs its start and end."""
        log = os.path.join(self.folder, "log")
        return ("import time, unittest\ndef say(what):\n    with open(%r, 'a') as file: file.write(what + ' %s\\n')\n"
                "class T(unittest.TestCase):\n    def test_t(self):\n        say('start'); time.sleep(%s); say('end')\n"
                % (log, name, seconds))

    def log(self):
        with open(os.path.join(self.folder, "log"), encoding="utf-8") as file:
            return file.read().splitlines()


class ResultTests(RunnerCase):
    def test_one_line_per_file_and_the_sum(self):
        self.put(test_one=GREEN, test_two=GREEN, test_empty="X = 1\n", helper="raise SystemExit(3)\n")
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        for name, count in (("one", 2), ("two", 2), ("empty", 0)):
            self.assertRegex(out, r"(?m)^ok +[\d.]+s +%d tests  test_%s\.py$" % (count, name))
        self.assertRegex(out, r"(?m)^4 tests in 3 files, \d+ s, 4 side by side: ok$")
        self.assertNotIn("helper", out)

    def test_a_red_file_runs_again_alone_and_stays_red(self):
        self.put(test_one=GREEN, test_bad=RED)
        code, out = self.run_it()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("AssertionError: broken here"), 2, out)
        self.assertRegex(out, r"(?m)^alone:   RED .* test_bad\.py$")
        self.assertRegex(out, r"(?m)^3 tests in 2 files, .*: RED test_bad\.py$")

    def test_a_file_red_only_beside_others_is_told_and_still_fails_the_run(self):
        seen = os.path.join(self.folder, "seen")
        self.put(test_flaky="import os, unittest\nclass F(unittest.TestCase):\n    def test_f(self):\n"
                            "        if not os.path.exists(%r):\n            open(%r, 'w').close()\n"
                            "            self.fail('first time')\n" % (seen, seen))
        code, out = self.run_it()
        self.assertEqual(code, 1, out)
        self.assertIn("first time", out)
        self.assertRegex(out, r"(?m)^alone:   ok .* test_flaky\.py$")

    def test_a_file_that_does_not_load_or_ends_early_is_red(self):
        self.put(test_load="import nothing_like_this\n",
                 test_exit="import os, unittest\nclass E(unittest.TestCase):\n    def test_e(self): os._exit(0)\n"
                           "    def test_f(self): pass\n")
        code, out = self.run_it()
        self.assertEqual(code, 1)
        self.assertIn("No module named 'nothing_like_this'", out)
        self.assertRegex(out, r"(?m)^RED .* 0 tests  test_exit\.py \(2 collected\)$")
        self.assertRegex(out, r"RED test_\w+\.py test_\w+\.py\n$")

    def test_skipped_tests_are_counted_and_named(self):
        self.put(test_skip=GREEN.replace("    def test_b", "    @unittest.skip('no')\n    def test_b"))
        code, out = self.run_it()
        self.assertEqual(code, 0)
        self.assertRegex(out, r"2 tests  test_skip\.py \(1 skipped\)")

    def test_a_printed_summary_is_no_result(self):
        self.put(test_says="import os, unittest\nclass S(unittest.TestCase):\n    def test_a(self):\n"
                           "        print('\\nRan 2 tests in 0.1s\\n\\nOK', flush=True)\n        os._exit(0)\n"
                           "    def test_b(self): self.fail('never seen')\n",
                 test_fork="import os, unittest\nclass F(unittest.TestCase):\n    def test_a(self):\n"
                           "        pid = os.fork()\n        if pid:\n            os.waitpid(pid, 0)\n"
                           "            os._exit(0)\n    def test_b(self): pass\n")
        code, out = self.run_it(*(["test_says.py"] if os.name == "nt" else []))
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"(?m)^RED .* 0 tests  test_says\.py \(2 collected\)$")
        self.assertIn("ended without a result, exit code 0", out)
        if os.name != "nt":
            self.assertRegex(out, r"(?m)^RED .* 0 tests  test_fork\.py \(2 collected\)$")

    def test_a_class_or_module_skipped_by_its_set_up_is_green_and_named(self):
        set_up = "    @classmethod\n    def setUpClass(cls): raise unittest.SkipTest('no')\n"
        self.put(test_class=GREEN + "class B(unittest.TestCase):\n" + set_up + "    def test_c(self): pass\n",
                 test_set_up=GREEN + "def setUpModule(): raise unittest.SkipTest('no')\n",
                 test_module="import unittest\nraise unittest.SkipTest('no')\n")
        for seconds in ({}, {"test_class.py": 9}):
            with self.subTest(seconds=seconds):
                code, out = self.run_it(jobs=2, seconds=seconds)
                self.assertEqual(code, 0, out)
                self.assertRegex(out, r"2 tests  test_class\.py \(1 not run, their class or module is skipped\)")
                self.assertRegex(out, r"0 tests  test_set_up\.py \(2 not run, their class or module is skipped\)")
                self.assertRegex(out, r"1 tests  test_module\.py \(1 skipped\)")

    def test_a_module_that_prints_at_exit_or_ends_on_import_spoils_no_other_file(self):
        self.put(test_a=GREEN, test_prints="import atexit\natexit.register(print, 'bye')\n" + GREEN,
                 test_quits="import os\nos._exit(0)\n", test_raises="raise SystemExit(0)\n", test_z=GREEN)
        code, out = self.run_it()
        self.assertEqual(code, 1, out)
        for name in ("a", "prints", "z"):
            self.assertRegex(out, r"(?m)^ok .* 2 tests  test_%s\.py$" % name)
        self.assertRegex(out, r"(?m)^7 tests in 5 files, .*: RED( test_(quits|raises)\.py){2}$")


class ChoiceTests(RunnerCase):
    def test_patterns_and_files_choose(self):
        self.put(test_a1=GREEN, test_a2=GREEN, test_b=GREEN)
        for args, names in (
            (["test_a*"], ["test_a1.py", "test_a2.py"]),
            (["test_b.py", "test_a1.py", "test_a1.py"], ["test_a1.py", "test_b.py"]),
            ([os.path.join(self.folder, "test_b.py")], ["test_b.py"]),
        ):
            with self.subTest(args=args):
                code, out = self.run_it(*args)
                self.assertEqual(code, 0)
                self.assertEqual(sorted(re.findall(r"test_\w+\.py", out)), names)

    def test_a_name_that_matches_nothing_runs_nothing(self):
        self.put(test_a=GREEN)
        for args in (["test_a.py", "test_gone.py"], ["elsewhere/test_a.py"]):
            with self.subTest(args=args):
                self.assertEqual(self.run_it(*args), (2, "no test file: %s\n" % args[-1]))

    def test_every_test_of_this_folder_is_collected(self):
        count = run_tests.NO_LOCK + (
            "import sys, unittest\n"
            "print('\\n%d' % unittest.TestLoader().discover(sys.argv[1]).countTestCases())")
        found = subprocess.run([sys.executable, "-c", count, TESTS], stdout=subprocess.PIPE, check=True)
        files = run_tests.collect(TESTS, run_tests.select(TESTS, [])[0])
        self.assertEqual(sum(sum(classes.values()) for classes in files.values()), int(found.stdout.split()[-1]))


class OrderTests(RunnerCase):
    @unittest.skipIf(os.name == "nt", "needs fcntl")
    def test_counting_waits_for_no_lock_of_a_test_module(self):
        import fcntl
        path = os.path.join(self.folder, "lock")
        locks = "import fcntl, os\nheld = open(%r)\nfcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)\n" % path
        self.put(test_locks=locks + GREEN)
        with open(path, "w", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(run_tests.collect(self.folder, ["test_locks.py"]), {"test_locks.py": {"A": 2}})

    def test_slowest_first_and_at_most_the_given_number_at_once(self):
        self.put(test_a=self.logged("a"), test_b=self.logged("b"), test_c=self.logged("c"))
        self.assertEqual(self.run_it(jobs=1, seconds={"test_c.py": 9, "test_b.py": 5})[0], 0)
        self.assertEqual(self.log(), ["start c", "end c", "start b", "end b", "start a", "end a"])

    def test_a_file_that_measures_time_runs_after_the_others(self):
        self.put(test_a=self.logged("a"), test_b=self.logged("b"), test_z=self.logged("z"))
        self.assertEqual(self.run_it(alone=("test_a.py", "test_gone.py"))[0], 0)
        self.assertEqual(self.log()[4:], ["start a", "end a"])

    def test_files_of_one_lock_run_one_after_another_beside_the_rest(self):
        self.put(test_l1=self.logged("l1"), test_l2=self.logged("l2"), test_a=self.logged("a", 1))
        self.assertEqual(self.run_it(one_by_one="test_l*.py", seconds={"test_l1.py": 2, "test_l2.py": 1})[0], 0)
        log = self.log()
        self.assertEqual([line for line in log if "l" in line.split()[1]], ["start l1", "end l1", "start l2", "end l2"])
        self.assertLess(log.index("start a"), log.index("end l1"))

    def test_only_a_file_slower_than_the_rest_together_is_split_by_class(self):
        two = GREEN + GREEN.split("\n", 1)[1].replace("class A", "class B")
        self.put(test_big=two, test_small=two)
        units = []
        original = run_tests.Unit

        class Noted(original):
            def __init__(self, folder, file, name, expected):
                units.append(name)
                super().__init__(folder, file, name, expected)

        run_tests.Unit = Noted
        self.addCleanup(setattr, run_tests, "Unit", original)
        code, out = self.run_it(jobs=2, seconds={"test_big.py": 9, "test_small.py": 1})
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(units), ["test_big.A", "test_big.B", "test_small"])
        self.assertRegex(out, r"(?m)^ok .* 4 tests  test_big\.py$")
        self.assertIn("\n8 tests in 2 files", out)

    def test_the_pool_keeps_to_the_jobs_and_the_memory_it_is_given(self):
        before = os.environ.get("AI_DEV_TEAM_JOBS")
        self.addCleanup(lambda: os.environ.pop("AI_DEV_TEAM_JOBS", None) if before is None
                        else os.environ.update(AI_DEV_TEAM_JOBS=before))
        os.environ["AI_DEV_TEAM_JOBS"] = "1"
        self.assertEqual(run_tests.workers(), 1)
        os.environ["AI_DEV_TEAM_JOBS"] = "100000"
        self.assertLessEqual(run_tests.workers(), os.cpu_count() or 1)
        size = run_tests.WORKER_BYTES
        self.addCleanup(setattr, run_tests, "WORKER_BYTES", size)
        run_tests.WORKER_BYTES = 1 << 60
        self.assertEqual(run_tests.workers(), 1 if LINUX else os.cpu_count())


def runs(pid):
    try:
        with open("/proc/%s/stat" % pid, encoding="utf-8") as file:
            return file.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


@unittest.skipUnless(LINUX, "needs /proc")
class NothingLeftTests(RunnerCase):
    """Runs a copy of the script, its tests folder beside it, as a process of its own."""
    def setUp(self):
        super().setUp()
        self.pids = os.path.join(self.folder, "pids")
        os.mkdir(self.pids)
        self.addCleanup(self.end_children)

    def end_children(self):
        for pid in self.children():
            if runs(pid):
                os.kill(pid, signal.SIGKILL)

    def children(self):
        return [int(name) for name in os.listdir(self.pids)]

    def leaves(self, *ways, then="child.wait()"):
        """A test file that starts one `sleep` per (environment, own session) and then waits or ends."""
        lines = "".join("        child = subprocess.Popen([%r, '300'], env=%s, start_new_session=%s)\n"
                        "        open(os.path.join(%r, str(child.pid)), 'w').close(); child.returncode = None\n"
                        % (shutil.which("sleep"), env, own, self.pids) for env, own in ways)
        end = "        %s\n" % then
        if then == "pass":
            lines = lines.replace("child.returncode = None", "child.returncode = 0")
        return "import os, subprocess, unittest\nclass L(unittest.TestCase):\n    def test_l(self):\n" + lines + end

    def script(self, name, change=lambda text: text, **files):
        folder = os.path.join(self.folder, name)
        os.makedirs(os.path.join(folder, "tests"))
        with open(run_tests.__file__, encoding="utf-8") as file:
            text = change(file.read())
        self.put(**{os.path.join(name, "run_tests"): text},
                 **{os.path.join(name, "tests", key): body for key, body in files.items()})
        return os.path.join(folder, "run_tests.py")

    def start(self, *call, count):
        runner = subprocess.Popen([sys.executable, *call], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  env={**os.environ, "AI_DEV_TEAM_JOBS": "4", "TMPDIR": self.folder})
        for _ in range(400):
            if len(self.children()) >= count or runner.poll() is not None:
                break
            time.sleep(0.05)
        self.assertEqual(len(self.children()), count)
        return runner

    def ends(self, runner, code, signals=()):
        for number in signals:
            runner.send_signal(number)
            time.sleep(0.005)
        out = runner.communicate(timeout=30)[0].decode()
        self.assertEqual(runner.returncode, code, out)
        for _ in range(40):
            left = [pid for pid in self.children() if runs(pid)]
            if not left:
                break
            time.sleep(0.05)
        self.assertEqual(left, [], out)
        return out

    def test_what_a_green_file_leaves_is_stopped_and_named(self):
        for name, way in (("marked", (None, True)), ("group", ({}, False))):
            with self.subTest(name):
                path = self.script(name, test_leaves=self.leaves(way, then="pass"))
                out = self.ends(subprocess.Popen([sys.executable, path], stdout=subprocess.PIPE), 0)
                self.assertIn("test_leaves.py (left running, stopped: sleep)", out)
        self.assertEqual(len(self.children()), 2)

    def test_each_way_to_stop_a_run_stops_all_its_tests(self):
        hangs = self.leaves((None, True), ({}, True), ({}, False))
        for name, code, signals in (("term", 143, [signal.SIGTERM]), ("hup", 129, [signal.SIGHUP]),
                                    ("int", 130, [signal.SIGINT] * 3), ("quit", 131, [signal.SIGQUIT]),
                                    ("mixed", 143, [signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGTERM])):
            with self.subTest(name):
                before = len(self.children())
                path = self.script(name, test_h1=hangs, test_h2=hangs, test_h3=hangs)
                out = self.ends(self.start(path, count=before + 9), code, signals)
                self.assertEqual(out.count("stopped: test_h"), 3, out)

    def test_a_stopped_run_without_proc(self):
        path = self.script("noproc", lambda text: text.replace('"/proc', '"/noproc'),
                           test_hangs=self.leaves((None, True), ({}, True), ({}, False)))
        self.ends(self.start(path, count=3), 143, [signal.SIGTERM])

    def test_a_stopped_run_stops_the_runner_a_test_started(self):
        inner = self.script("inner", test_hangs=self.leaves((None, True), ({}, False)))
        outer = self.script("outer", test_outer="import subprocess, sys, unittest\nclass O(unittest.TestCase):\n"
                            "    def test_o(self): subprocess.run([sys.executable, %r])\n" % inner)
        self.ends(self.start(outer, count=2), 143, [signal.SIGTERM])

    def test_a_signal_while_a_file_starts_or_is_counted(self):
        hangs = self.leaves((None, True))
        path = self.script("starts", test_hangs=hangs)
        early = ("import os, runpy, signal, subprocess, sys, time\nsubprocess_popen = subprocess.Popen\n"
                 "def popen(call, **options):\n    process = subprocess_popen(call, **options)\n"
                 "    if call[-1] == 'test_hangs':\n"
                 "        while not os.listdir(%r): time.sleep(0.02)\n"
                 "        os.kill(os.getpid(), signal.SIGTERM)\n    return process\n"
                 "subprocess.Popen = popen\nsys.argv = [%r]\nrunpy.run_path(%r, run_name='__main__')\n"
                 % (self.pids, path, path))
        self.ends(self.start("-c", early, count=1), 143)
        path = self.script("counted", test_import=hangs + "L().test_l()\n")
        self.ends(self.start(path, count=2), 143, [signal.SIGTERM])

    def test_other_processes_and_a_neighbour_run_go_on(self):
        group = subprocess.Popen(["sleep", "300"])
        self.addCleanup(group.wait)
        self.addCleanup(group.kill)
        neighbour = self.start(self.script("one", test_hangs=self.leaves((None, True))), count=1)
        beside = self.children()
        runner = self.start(self.script("two", test_hangs=self.leaves((None, True))), count=2)
        runner.terminate()
        runner.communicate(timeout=30)
        self.assertIsNone(group.poll())
        self.assertIsNone(neighbour.poll())
        self.assertTrue(runs(beside[0]))
        self.ends(neighbour, 143, [signal.SIGTERM])

    def test_a_process_that_does_not_end_holds_the_clean_up_only_for_its_limit(self):
        self.addCleanup(setattr, run_tests, "CLEAN_SECONDS", run_tests.CLEAN_SECONDS)
        run_tests.CLEAN_SECONDS = 0.3
        job = run_tests.Job("", self.folder)
        job.left, job.kill = lambda: {7: "stuck"}, lambda pids: None
        began = time.monotonic()
        self.assertIn("stuck (process 7 does not end)", job.stop())
        self.assertLess(time.monotonic() - began, 5)


if __name__ == "__main__":
    unittest.main()
