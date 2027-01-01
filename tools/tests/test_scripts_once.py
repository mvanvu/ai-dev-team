"""`tool test-once`: what it skips, what it runs again and what it records, with a stand-in `flutter`."""
import json
import os
import sys
import threading
import unittest
from pathlib import Path

from scripts_support import Tmp, cmd, git, put, read, refs, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from team_tool import dart_inputs  # noqa: E402

# Passes every file but those that hold FAIL; RETRY fails once first. STOP_AFTER ends the run after so many files,
# 60 s apart, with no end event; EDIT names a file it appends a line to while it runs.
FLUTTER = '''#!%s
import json, os, sys
words = sys.argv[1:]
with open(os.environ["RAN"], "a") as log:
    log.write(" ".join(words) + "\\n")
files = [w for w in words if w.endswith("_test.dart")]
out = open(words[words.index("--file-reporter") + 1][5:], "w") if "--file-reporter" in words else open(os.devnull, "w")
def event(kind, **more):
    out.write(json.dumps(dict(more, type=kind, time=clock)) + "\\n")
clock, number, red = 0, 0, False
if os.environ.get("EDIT"):
    with open(os.environ["EDIT"], "a") as file:
        file.write("// edited\\n")
stop = int(os.environ.get("STOP_AFTER", "-1"))
for file in files:
    if stop == 0:
        sys.exit(124)
    stop -= 1
    body = open(file).read()
    event("suite", suite={"id": number, "platform": "vm", "path": os.path.abspath(file)})
    event("testStart", test={"id": number * 9, "name": "loading " + os.path.abspath(file), "suiteID": number, "groupIDs": []})
    event("testDone", testID=number * 9, result="success", hidden=True, skipped=False)
    event("group", group={"id": number, "suiteID": number, "parentID": None, "name": "", "testCount": 1})
    event("testStart", test={"id": number * 9 + 1, "name": "t", "suiteID": number, "groupIDs": [number]})
    bad = "FAIL" in body
    red = red or bad
    if bad or "RETRY" in body:
        event("error", testID=number * 9 + 1, error="x", stackTrace="", isFailure=True)
    event("testDone", testID=number * 9 + 1, result="failure" if bad else "success", hidden=False, skipped=False)
    clock += 60000
    number += 1
if stop < 0:
    event("done", success=not red)
sys.exit(1 if red else 0)
''' % sys.executable


class World:
    """A repository of two packages, an SDK and a cache, in one temporary folder."""

    def __init__(self):
        self.tmp = Tmp()
        self.top = self.tmp.path()
        self.repo = self.top / "repo"
        self.app = self.repo / "app"
        self.ran = self.top / "ran"
        put(self.ran, "")
        put(self.top / "sdk/bin/cache/flutter.version.json", '{"frameworkVersion": "1"}')
        put(self.top / "sdk/bin/flutter", FLUTTER)
        (self.top / "sdk/bin/flutter").chmod(0o755)
        put(self.app / "pubspec.yaml", "name: app\nflutter:\n  assets:\n    - assets/words.json\n")
        put(self.repo / "pubspec.lock", "one\n")
        put(self.app / "assets/words.json", "{}")
        put(self.app / "lib/a.dart", "import 'package:core/core.dart';\n")
        put(self.repo / "core/lib/core.dart", "export 'src/deep.dart';\n")
        put(self.repo / "core/lib/src/deep.dart", "const deep = 1;\n")
        put(self.repo / "core/pubspec.yaml", "name: core\n")
        put(self.app / "test/a_test.dart", "import 'package:app/a.dart';\nvoid main() {}\n")
        put(self.app / "test/b_test.dart", "import 'package:hosted/hosted.dart';\nvoid main() {}\n")
        self.resolve(self.repo)

    def resolve(self, repo):
        packages = [
            {"name": "app", "rootUri": "../app", "packageUri": "lib/"},
            {"name": "core", "rootUri": "../core", "packageUri": "lib/"},
            {"name": "hosted", "rootUri": "file://%s/pub/hosted/hosted-1.0.0" % self.top, "packageUri": "lib/"},
        ]
        config = {"configVersion": 2, "packages": packages, "pubCache": "file://%s/pub" % self.top}
        put(repo / ".dart_tool/package_config.json", json.dumps(config))

    def call(self, args, app=None, **env):
        call = cmd("bash").arg(refs() / "tool").arg("test-once").args(args).current_dir(app or self.app)
        call.env("PATH", "%s:%s" % (self.top / "sdk/bin", os.environ["PATH"])).env("RAN", self.ran)
        call.env("XDG_CACHE_HOME", self.top / "cache").env("AI_DEV_TEAM_HEAVY_HELD", "1")
        for name, value in env.items():
            call.env(name, value)
        return call

    def test(self, *args, **env):
        """(the files the runner got, the exit code, the output) of `test-once flutter test <args>`."""
        put(self.ran, "")
        app = env.pop("app", None)
        out = self.call(["flutter", "test"] + list(args), app, **env).output()
        return self.files(), out.returncode, text(out) + out.stderr.decode()

    def files(self):
        return sorted(word for word in read(self.ran).split() if word.endswith("_test.dart"))


A, B = "test/a_test.dart", "test/b_test.dart"


class TestOnce(unittest.TestCase):
    def setUp(self):
        self.w = World()

    def put(self, name, body):
        put(self.w.app / name, body)

    def runs(self, expected, *args, **env):
        files, code, out = self.w.test(*args, **env)
        self.assertEqual(files, sorted(expected), out)
        return code, out

    def test_unchanged_files_are_skipped_and_the_output_says_from_which_run(self):
        code, out = self.runs([A, B])
        self.assertEqual(code, 0, out)
        run = next(word for line in out.split("\n") if ": run " in line for word in [line.split()[2].strip(",")])
        code, out = self.runs([])
        self.assertEqual(code, 0, out)
        self.assertIn("skipped 2 of 2 files, the same content passed before", out)
        self.assertIn("in run %s [%s]" % (run, self.w.app), out)

    def test_harmless_options_share_a_result_and_others_do_not(self):
        self.runs([A, B], "-j", "2", "--reporter", "expanded")
        self.runs([], "--no-pub", "-j4", "test")
        self.runs([A], "--name", "x", A)
        self.runs([A], "--dart-define=X=1", A)
        self.runs([], "--name=x", A)

    def test_each_kind_of_input_runs_the_files_that_use_it_again(self):
        fixture = "import 'dart:io';\nconst f = 'test/fixtures';\nvoid main() { File('$f/x.json'); }\n"
        self.put("test/c_test.dart", fixture)
        self.put("test/fixtures/x.json", "1")
        self.put("test/d_test.dart", "import 'dart:io';\nfinal f = File('test/set/part_' + name);\n")
        self.put("test/set/part_1", "1")
        self.put("test/g_test.dart", "golden() => '${Directory.current.path}/test/goldens/${name}.png';\n")
        self.put("test/goldens/one.png", "1")
        self.put("test/e_test.dart", "final home = Platform.environment['ONLY_HERE'];\n")
        C, D, E, G = "test/c_test.dart", "test/d_test.dart", "test/e_test.dart", "test/g_test.dart"
        self.runs([A, B, C, D, E, G])
        self.runs([])
        for name, body, again in [
            ("../core/lib/src/deep.dart", "const deep = 2;\n", [A]),
            ("lib/a.dart", "import 'package:core/core.dart'; // x\n", [A]),
            ("test/fixtures/new.json", "1", [C]),
            ("test/goldens/one.png", "2", [G]),
            ("test/set/part_2", "2", [D]),
            ("assets/words.json", "{1}", [A, B, C, D, E, G]),
            ("../pubspec.lock", "two\n", [A, B, C, D, E, G]),
            ("dart_test.yaml", "timeout: 2m\n", [A, B, C, D, E, G]),
            ("test/flutter_test_config.dart", "x() {}\n", [A, B, C, D, E, G]),
            ("../../sdk/bin/cache/flutter.version.json", "{}", [A, B, C, D, E, G]),
        ]:
            with self.subTest(name):
                self.put(name, body)
                self.runs(again)
                self.runs([])
        self.runs([E], ONLY_HERE="1")

    def test_a_failed_file_is_not_recorded_and_others_of_the_run_are(self):
        self.put("test/b_test.dart", "// FAIL\n")
        code, out = self.runs([A, B])
        self.assertEqual(code, 1, out)
        code, _ = self.runs([B])
        self.assertEqual(code, 1)

    def test_a_flaky_file_always_runs(self):
        self.put("test/b_test.dart", "// RETRY\n")
        self.runs([A, B])
        self.runs([B])
        # failed once on this content, then passed: the outcome hangs on something the key does not hold
        runner = self.w.top / "sdk/bin/flutter"
        put(runner, FLUTTER.replace('"FAIL" in body', 'True'))
        self.runs([B], B)
        self.put("test/c_test.dart", "")
        self.runs(["test/c_test.dart"], "test/c_test.dart")
        put(runner, FLUTTER)
        for _ in range(2):
            self.assertEqual(self.runs(["test/c_test.dart"], "test/c_test.dart")[0], 0)

    def test_what_cannot_be_told_runs_every_time(self):
        for body, why in [
            ("import 'gone.dart';", "imports gone.dart, which does not exist"),
            ("import 'package:nobody/x.dart';", "which no package has"),
            ("import 'dart:mirrors';", "uses reflection"),
            ("final x = Process.runSync('git', []);", "starts a program"),
            ("final x = Platform.environment;", "reads the environment"),
            ("final x = Platform.environment[name];", "reads the environment"),
            ("final x = Directory.current;", "reads Directory.current"),
            ("final x = join('..', 'docs');", "names a folder by"),
            ("final x = 'http://localhost:8080/api';", "names a server on a fixed port"),
            ("final x = 'never closed;", "cannot be read as Dart"),
        ]:
            with self.subTest(body):
                self.put("test/c_test.dart", body)
                for _ in range(2):
                    code, out = self.runs(["test/c_test.dart"], "test/c_test.dart")
                    self.assertEqual(code, 0, out)
                    self.assertIn(why, out)
        self.put("../core/hook/build.dart", "")
        for _ in range(2):
            self.assertIn("builds code with a hook", self.runs([A], A)[1])

    def test_worktrees_share_their_results(self):
        put(self.w.repo / ".gitignore", ".dart_tool/\n")
        git(self.w.top, ["init", "-q", "repo"])
        git(self.w.repo, ["add", "."])
        git(self.w.repo, ["commit", "-qm", "x"])
        self.runs([A, B])
        other = self.w.top / "other"
        git(self.w.repo, ["worktree", "add", "-q", "--detach", str(other)])
        self.w.resolve(other)
        self.assertIn(str(self.w.app), self.runs([], app=other / "app")[1])
        put(other / "core/lib/src/deep.dart", "const deep = 3;\n")
        self.runs([A], app=other / "app")
        self.runs([])

    def test_two_runs_at_once_both_record(self):
        for number in range(40):
            self.put("test/many/m%d_test.dart" % number, "// %d\n" % number)
        done = []
        calls = [threading.Thread(target=lambda: done.append(self.w.call(["flutter", "test"]).output())) for _ in range(4)]
        for call in calls:
            call.start()
        for call in calls:
            call.join()
        self.assertEqual([out.returncode for out in done], [0] * 4, [out.stderr for out in done])
        self.runs([])
        left = [str(p) for p in (self.w.top / "cache").rglob("*") if ".new-" in p.name or p.parent.name == "reports"]
        self.assertEqual(left, [])

    def test_a_run_stopped_halfway_keeps_what_had_passed(self):
        self.put("test/c_test.dart", "")
        code, out = self.runs([A, B, "test/c_test.dart"], STOP_AFTER="2")
        self.assertEqual(code, 124, out)
        # the last file before the stop may still have had its tear-down to do
        self.runs([B, "test/c_test.dart"])
        self.runs([])

    def test_a_change_during_the_run_records_nothing_of_it(self):
        self.runs([A, B], EDIT=self.w.app / "lib/a.dart")
        self.runs([A])
        self.runs([])

    def test_an_input_restored_during_the_run_records_nothing_of_it(self):
        runner = self.w.top / "sdk/bin/flutter"
        put(runner, FLUTTER.replace('file.write("// edited\\n")', 'pass; os.utime(os.environ["EDIT"])'))
        self.runs([A, B], EDIT=self.w.app / "lib/a.dart")
        self.runs([A])

    def test_full_runs_everything_and_why_runs_nothing(self):
        self.runs([A, B])
        put(self.w.ran, "")
        out = text(self.w.call(["--why", "flutter", "test"]).output())
        self.assertIn("skip %s: passed in run" % A, out)
        self.assertEqual(self.w.files(), [])
        self.w.call(["--full", "flutter", "test"]).output()
        self.assertEqual(self.w.files(), [A, B])

    def test_what_it_does_not_know_passes_through_unchanged(self):
        self.runs([A], A)
        for args in (["--coverage", A], ["--update-goldens", A], ["--dart-define=URL=http://x", A], ["-d", "linux", A]):
            with self.subTest(args):
                _, out = self.runs([A], *args)
                self.assertIn("runs as given, nothing skipped or recorded", out)
                self.assertEqual(read(self.w.ran), "test %s\n" % " ".join(args))

    def test_a_script_goes_through_the_skip(self):
        script = self.w.repo / "ci.sh"
        for shell, head in (("sh", ""), ("bash", 'export PATH="%s:$PATH"\n' % (self.w.top / "sdk/bin"))):
            with self.subTest(shell):
                put(script, "set -e\n%scd app\nflutter analyze\nflutter test test\necho end\n" % head)
                put(self.w.ran, "")
                out = self.w.call([shell, str(script)], self.w.repo, LANG=shell).output()
                self.assertEqual((out.returncode, self.w.files()), (0, [A, B]), out.stderr)
                self.assertTrue(read(self.w.ran).startswith("analyze\n"))
                put(self.w.ran, "")
                out = self.w.call([shell, str(script)], self.w.repo, LANG=shell).output()
                self.assertEqual(read(self.w.ran), "analyze\n", text(out))
                self.assertTrue(text(out).endswith("end\n"))
                self.w.call(["--full", shell, str(script)], self.w.repo, LANG=shell).output()
                self.assertEqual(self.w.files(), [A, B])


class TestDartSource(unittest.TestCase):
    def test_directives(self):
        source = dart_inputs.parse(
            "// import 'no.dart';\n/* a /* nested */ import 'no.dart'; */ @TestOn('vm')\nlibrary x;\n"
            "import 'a.dart' if (dart.library.io) 'b.dart' if (x.y == 'z') \"c.dart\" as q show R;\n"
            "export 'd.dart';\npart 'e.g.dart';\nvoid main() { print('''\nimport 'no.dart';\n'''); }\n"
        )
        self.assertEqual(source.imports, ["a.dart", "b.dart", "c.dart", "d.dart", "e.g.dart"])

    def test_strings_keep_their_fixed_start(self):
        source = dart_inputs.parse(
            "final a = 'x/y/$n.json'; final b = '${m['k/l']}/tail/z'; final c = r'raw/$n';\n"
            "final d = {'build': 1, 'q': c ? 'lib' : 'bin'}; final e = '${f(() { return \"in/ner\"; })}';\n"
        )
        self.assertEqual(source.texts, ["bin", "in/ner", "k/l", "lib", "raw/$n", "x/y/"])

    def test_a_late_or_broken_source_has_no_answer(self):
        for text_ in ("void f() {}\nimport 'a.dart';\n", "final a = '", "/* open", "import '$x.dart';"):
            self.assertIsNone(dart_inputs.parse(text_), text_)


if __name__ == "__main__":
    unittest.main()
