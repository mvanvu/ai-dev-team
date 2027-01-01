"""tools/run_tests.py on folders of small test files, and its count of this folder's tests."""
import contextlib
import io
import os
import re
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


@unittest.skipUnless(LINUX, "needs /proc")
class NothingLeftTests(RunnerCase):
    LEAVES = ("import subprocess, unittest\nclass L(unittest.TestCase):\n    def test_l(self):\n"
              "        child = subprocess.Popen(['sleep', '300'], start_new_session=True)\n"
              "        with open(%r, 'w') as file: file.write(str(child.pid))\n        %s\n")

    def gone(self, path):
        with open(path, encoding="utf-8") as file:
            pid = file.read()
        for _ in range(100):
            try:
                with open("/proc/%s/stat" % pid, encoding="utf-8") as file:
                    if file.read().rsplit(")", 1)[1].split()[0] == "Z":
                        return True
            except OSError:
                return True
            time.sleep(0.05)
        return False

    def test_a_process_a_test_leaves_is_stopped_and_named(self):
        path = os.path.join(self.folder, "pid")
        self.put(test_leaves=self.LEAVES % (path, "child.returncode = 0"))
        code, out = self.run_it()
        self.assertEqual(code, 0, out)
        self.assertIn("test_leaves.py (left running, stopped: sleep)", out)
        self.assertTrue(self.gone(path))

    def test_a_stopped_run_stops_its_tests(self):
        path = os.path.join(self.folder, "pid")
        self.put(test_hangs=self.LEAVES % (path, "child.wait()"))
        call = ("import signal, sys; sys.path.insert(0, %r); import run_tests\n"
                "signal.signal(signal.SIGTERM, run_tests.stop)\n"
                "run_tests.main([], %r, jobs=1)" % (os.path.dirname(TESTS), self.folder))
        runner = subprocess.Popen([sys.executable, "-c", call], stdout=subprocess.PIPE)
        for _ in range(200):
            if os.path.exists(path) and os.path.getsize(path):
                break
            time.sleep(0.05)
        runner.terminate()
        out = runner.communicate(timeout=20)[0].decode()
        self.assertEqual(runner.returncode, 143)
        self.assertIn("stopped: test_hangs.py", out)
        self.assertTrue(self.gone(path))


if __name__ == "__main__":
    unittest.main()
