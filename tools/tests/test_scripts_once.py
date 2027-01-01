"""`tool test-once`: what it skips, what it runs again and what it records, with a stand-in `flutter`."""
import json
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts_support import Tmp, cmd, git, put, read, refs, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from team_tool import dart_inputs, test_store  # noqa: E402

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

# the sources of packages that the lock file pins
HOSTED = {
    "collection-1.0.0/lib/collection.dart": "bool has(List<Object> all, File? one) => all.contains(one);",
    "path-1.0.0/lib/path.dart": "String get current => Uri.base.toString();",
    "http-1.0.0/lib/http.dart": "export 'src/client.dart' if (dart.library.io) 'src/io.dart';",
    "http-1.0.0/lib/src/io.dart": "import 'dart:io';\nget(url) => HttpClient().getUrl(url);",
    "postgres-1.0.0/lib/postgres.dart": "import 'dart:io';\nopen(host, port) => Socket.connect(host, port);",
    "golden_pack-1.0.0/lib/golden_pack.dart": "import 'dart:io';\ngolden(name) => File(name).readAsBytes();",
    "glob-1.0.0/lib/glob.dart": "import 'dart:io';\nclass Glob { list(at) => Directory(at).list(); }",
    "battery-1.0.0/pubspec.yaml": "flutter:\n  plugin:\n    platforms:\n      linux:\n        dartPluginClass: BatteryLinux\n",
    "battery-1.0.0/lib/battery.dart": "export 'src/linux.dart' if (dart.library.js_interop) 'src/web.dart';\nclass Battery {}",
    "battery-1.0.0/lib/src/linux.dart": "import 'dart:io';\nclass BatteryLinux {}\nclass Supply { read() => File('/sys/x'); }",
}
PUBSPEC = "name: app\ndependencies:\n  core:\n    path: ../core\nflutter:%s\n"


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
        put(self.app / "pubspec.yaml", PUBSPEC % "\n  assets:\n    - assets/words.json")
        put(self.repo / "pubspec.lock", "one\n")
        put(self.app / "assets/words.json", "{}")
        put(self.app / "lib/a.dart", "import 'package:core/core.dart';\n")
        put(self.repo / "core/lib/core.dart", "export 'src/deep.dart';\n")
        put(self.repo / "core/lib/src/deep.dart", "const deep = 1;\n")
        put(self.repo / "core/pubspec.yaml", "name: core\n")
        put(self.app / "test/a_test.dart", "import 'package:app/a.dart';\nvoid main() {}\n")
        put(self.app / "test/b_test.dart", "import 'package:collection/collection.dart';\nvoid main() {}\n")
        for name, body in HOSTED.items():
            put(self.top / "pub/hosted" / name, body)
        self.resolve(self.repo)

    def resolve(self, repo):
        packages = [
            {"name": "app", "rootUri": "../app", "packageUri": "lib/"},
            {"name": "core", "rootUri": "../core", "packageUri": "lib/"},
        ]
        for name in ("collection", "postgres", "golden_pack", "glob", "flutter_test", "http", "path", "battery"):
            packages.append({"name": name, "rootUri": "file://%s/pub/hosted/%s-1.0.0" % (self.top, name)})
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
C = "test/c_test.dart"
IO = "import 'dart:io';\n"


class TestOnce(unittest.TestCase):
    def setUp(self):
        self.w = World()

    def put(self, name, body):
        put(self.w.app / name, body)

    def runs(self, expected, *args, **env):
        files, code, out = self.w.test(*args, **env)
        self.assertEqual(files, sorted(expected), out)
        return code, out

    def key(self, test=C, **env):
        """(the content key of a test, None when it always runs; why)."""
        with patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.w.top / "cache"), **env}):
            keys = test_store.Keys(str(self.w.app), [], test_store.Store())
            found = keys.of([test]).get(test)
        return found and found[0], keys.why.get(test, "")

    def changes(self, change, body="2"):
        """A test that is skipped while nothing changes, and runs again after the change."""
        before, why = self.key()
        self.assertTrue(before, why)
        self.assertEqual(self.key()[0], before)
        self.put(change, body)
        self.assertNotEqual(self.key()[0], before)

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
        self.put(C, IO + "final f = Directory('test/fixtures');\n")
        self.put("test/fixtures/x.json", "1")
        self.put("test/d_test.dart", IO + "final f = Directory('test/set');\n")
        self.put("test/set/part_1", "1")
        self.put("test/g_test.dart", "final f = matchesGoldenFile('goldens/one.png');\n")
        self.put("test/h_test.dart", IO + "final f = File(name);\n")
        self.put("test/goldens/one.png", "1")
        self.put("test/e_test.dart", "final home = Platform.environment['ONLY_HERE'];\n")
        D, E, G, H = ("test/%s_test.dart" % name for name in "degh")
        self.runs([A, B, C, D, E, G, H])
        self.runs([])
        for name, body, again in [
            ("../core/lib/src/deep.dart", "const deep = 2;\n", [A, H]),
            ("lib/a.dart", "import 'package:core/core.dart'; // x\n", [A, H]),
            ("test/fixtures/new.json", "1", [C, H]),
            ("test/goldens/one.png", "2", [G, H]),
            ("test/set/part_2", "2", [D, H]),
            ("assets/words.json", "{1}", [A, B, C, D, E, G, H]),
            ("../pubspec.lock", "two\n", [A, B, C, D, E, G, H]),
            ("dart_test.yaml", "timeout: 2m\n", [A, B, C, D, E, G, H]),
            ("test/flutter_test_config.dart", "x() {}\n", [A, B, C, D, E, G, H]),
            ("../../sdk/bin/cache/flutter.version.json", "{}", [A, B, C, D, E, G, H]),
        ]:
            with self.subTest(name):
                self.put(name, body)
                self.runs(again)
                self.runs([])
        self.runs([E], ONLY_HERE="1")

    def follows(self, files, change, body="2"):
        """`changes` in a new repository with these files."""
        self.w = World()
        git(self.w.top, ["init", "-q", "repo"])
        put(self.w.repo / ".gitignore", "secret.json\ngen/\n")
        for name, text_ in files.items():
            self.put(name, text_)
        self.changes(change, body)

    def test_inputs_reached_by_a_computed_name(self):
        helper = "import 'package:core/helper.dart';\nvoid main() { use('contracts', 'login'); }\n"
        golden = "import 'package:flutter_test/flutter_test.dart';\nuse(d, n) => matchesGoldenFile(%s);\n"
        api, part = "../contracts/api.json", "part of 'c_test.dart';\n"
        parent = "File('${File('pubspec.yaml').absolute.parent.parent.path}/contracts/$n')"
        for why, body, change in [
            ("a folder kept in a constant", "const root = '../';\nfinal x = File('$root/contracts/$n');", api),
            ("a file git ignores", "const root = '../';\nfinal x = File('$root/contracts/$n.json');", "../contracts/secret.json"),
            ("a folder git ignores", "const root = '..';\nfinal x = File('$root/gen/$n.json');", "../gen/a.json"),
            ("a climb in a list", "final x = File(joinAll(['..', 'contracts', n]));", api),
            ("strings side by side", "const root = '..' '/';\nfinal x = File('${root}contracts/a.json');", api),
            ("a climb before a name", "final x = File('..$path');", api),
            ("a climb behind a name", "final x = File('test/$kind/../../../contracts/x.json');", api),
            ("a climb in the name", "const n = '../contracts/a.json';\nfinal x = File('test/sets/$n');", "test/contracts/a.json"),
            ("the current folder", "import 'package:path/path.dart' as p;\nfinal x = File(p.join(p.dirname(p.current), n));", api),
            ("the folder above a file", "final x = %s;" % parent, api),
            ("a list of the folder above", "final x = Directory('lib').parent.parent.listSync(recursive: true);", api),
            ("text that is cut", "final r = Directory('test').absolute.path;\nfinal x = File(r.replaceAll('/app/test', '') + n);", api),
            ("an address", "final x = File.fromUri(Uri.base.resolve('../contracts/$n'));", api),
            ("another name of the class", "typedef F = File;\nfinal x = F(n);", api),
            ("a constructor handed on", "final x = names.map(File.new);", api),
            ("a prefix", "import 'dart:io' as io;\nfinal x = io.File(n);", api),
            ("a static member", "final x = FileSystemEntity.typeSync(n);", api),
            ("a function with two bodies", "String at(n) => 'test/$n';\nfinal x = File(at(1));\nclass A { String at(n) { return n; } }", api),
            ("the package folder", "final x = Directory('.').listSync();", "deep/er/a.json"),
            ("the package folder in a constant", "const at = '.';\nfinal x = Directory(at);", "deep/er/a.json"),
            ("its own folder", "final x = Directory('test').listSync();", "test/sets/a.json"),
            ("a separator of the system", "final x = File('test${Platform.pathSeparator}sets$n');", "test/sets/a.json"),
            ("a start of a name", "final x = File('test/sets/a' + end);", "test/sets/a.json"),
            ("a file another change adds", "final x = File('../gone/a.json').existsSync();", "../gone/a.json"),
            ("part", {C: IO + "part 'c.dart';", "test/c.dart": part + "load() => %s;" % parent}, api),
            ("re-export", {C: "import 'io.dart';\nfinal x = %s;" % parent, "test/io.dart": "export 'dart:io';"}, api),
            ("helper: a climb", {C: helper, "../core/lib/helper.dart": IO + "use(d, n) => File('../$d/$n');"}, api),
            ("helper: a constant", {C: helper, "../core/lib/helper.dart": IO + "const root = '..';\nuse(d, n) => File('$root/$d/$n');"}, api),
            ("helper: folder above", {C: helper, "../core/lib/helper.dart": IO + "use(d, n) => %s;" % parent}, api),
            ("helper: a list", {C: helper, "../core/lib/helper.dart": IO + "use(d, n) => Directory('.').listSync();"}, "db/x.sql"),
            ("helper: fixtures", {C: helper, "../core/lib/helper.dart": IO + "use(d, n) => File(join('test', 'sets', n));"}, "test/sets/a.json"),
            ("golden helper, folder fixed", {C: helper, "../core/lib/helper.dart": golden % "'goldens/$n.png'"}, "test/goldens/login.png"),
            ("golden helper, name only", {C: helper, "../core/lib/helper.dart": golden % "'$n.png'"}, "test/login.png"),
            ("golden helper, a climb", {C: helper, "../core/lib/helper.dart": golden % "'../pictures/$n.png'"}, "pictures/login.png"),
            ("golden helper without the package", {C: helper, "../core/lib/helper.dart": "use(d, n) => matchesGoldenFile('$n.png');"}, "test/login.png"),
            ("golden helper behind another file", {
                C: helper, "../core/lib/helper.dart": "import 'kit.dart';\nuse(d, n) => look('images/$n.png');",
                "../core/lib/kit.dart": "look(n) => matchesGoldenFile(n);",
            }, "test/images/login.png"),
            ("golden comparator", {C: "final x = matchesGoldenFile('a.png'), y = LocalFileComparator(Uri.parse('pics/x'));",
                                   "test/flutter_test_config.dart": "f() { goldenFileComparator = y; }"}, "pics/a.png"),
        ]:
            with self.subTest(why):
                files = dict(body) if isinstance(body, dict) else {C: IO + body}
                if "adds" not in why:
                    files[change] = "1"
                self.follows(files, change)

    def test_a_folder_is_read_whole(self):
        reads = {C: IO + "final x = Directory('test/sets');", "test/sets/a/x.json": "1"}
        for name in ("failures", "build", "__pycache__"):
            with self.subTest(name):
                self.follows({**reads, "test/sets/%s/x.json" % name: "1"}, "test/sets/%s/x.json" % name)
        self.follows(reads, "test/sets/a/x.json")
        keys = {self.key()[0]}
        (self.w.app / "test/sets/empty").mkdir()
        keys.add(self.key()[0])
        (self.w.app / "test/sets/a/x.json").chmod(0o755)
        keys.add(self.key()[0])
        self.assertEqual(len(keys), 3)
        (self.w.app / "test/sets/linked").symlink_to(self.w.repo / "core")
        self.assertIn("holds a link to a folder", self.key()[1])

    def test_a_package_without_a_workspace_reaches_its_repository(self):
        self.put(C, IO + "final x = File('../contracts/api.json');")
        self.put("../contracts/api.json", "1")
        config = json.loads(read(self.w.repo / ".dart_tool/package_config.json"))
        config["packages"][0]["rootUri"], config["packages"][1]["rootUri"] = "../", "../../core"
        put(self.w.app / ".dart_tool/package_config.json", json.dumps(config))
        (self.w.repo / "pubspec.lock").rename(self.w.app / "pubspec.lock")
        self.changes("../contracts/api.json")

    def test_declared_assets_and_settings_are_inputs(self):
        main = {C: "void main() {}"}
        block = "\n  assets:\n    - %s"
        for why, files, change in [
            ("at the root", {"pubspec.yaml": PUBSPEC % block % ".env"}, ".env"),
            ("one line", {"pubspec.yaml": PUBSPEC % "\n  assets: [assets/words.json]"}, "assets/words.json"),
            ("a comment", {"pubspec.yaml": PUBSPEC % (" # ui" + block % "assets/words.json # x")}, "assets/words.json"),
            ("a space in the name", {"pubspec.yaml": PUBSPEC % block % '"assets/two words.json"'}, "assets/two words.json"),
            ("another density", {"pubspec.yaml": PUBSPEC % block % "assets/a.png", "assets/a.png": ""}, "assets/2.0x/a.png"),
            ("the texts it generates", {"pubspec.yaml": PUBSPEC % "\n  generate: true"}, "lib/l10n/app_en.arb"),
            ("included settings", {"dart_test.yaml": "include: conf/base.yaml\n"}, "conf/base.yaml"),
        ]:
            with self.subTest(why):
                self.follows({**main, **files, change: "timeout: 30s"}, change, "timeout: 1s")
        for section in ("\n  assets: *shared", block % "assets/gone.json"):
            self.put("pubspec.yaml", PUBSPEC % section)
            self.assertIn("package app", self.key()[1])
        self.put("pubspec.yaml", PUBSPEC % block % "path: assets/words.json\n      transformers:\n        - package: core")
        self.assertIn("changes its assets with a package of the repository", self.key()[1])

    def test_the_language_the_time_zone_and_the_day_are_inputs(self):
        self.runs([A, B])
        self.runs([A, B], LC_MESSAGES="vi_VN.UTF-8")
        self.runs([A, B], TZ="Asia/Tokyo")
        self.put("lib/a.dart", "now() => DateTime.now();\n")
        keys = []
        for day in ("2026-12-31", "2027-01-01"):
            with patch.object(test_store.time, "strftime", return_value=day):
                keys.append((self.key(A)[0], self.key(B)[0]))
        self.assertNotEqual(keys[0][0], keys[1][0])
        self.assertEqual(keys[0][1], keys[1][1])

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
            (IO + "void main() { Directory.current = 'test'; }", "changes the current folder"),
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

    def test_what_leaves_the_repository_runs_every_time(self):
        connects, asks = "connects to a server or starts one", "asks the system"
        cases = [
            ("final x = Socket.connect('localhost', port());", connects),
            ("import 'dart:io' as io;\nfinal x = io.HttpClient().getUrl(url);", connects),
            ("final x = HttpClient.new;", connects),
            ("final x = WebSocket.connect(url);", connects),
            ("final x = HttpServer.bind('127.0.0.1', 0);", connects),
            ("final x = NetworkInterface.list();", connects),
            ("void main() { HttpOverrides.global = null; }", connects),
            ("typedef S = Socket;\nfinal x = S.connect('localhost', port());", "another name"),
            ("final x = Platform.localHostname;", asks),
            ("final x = Directory.systemTemp.listSync();", asks),
            ("final x = stdin.readLineSync();", asks),
            ("final x = DynamicLibrary.open('libc.so.6');", "loads native code"),
            ("final x = Isolate.spawnUri(uri, [], null);", "loads code at run time"),
            ("final x = spawnHybridUri('server.dart');", "loads code at run time"),
            ("final x = Process.run;", "starts a program"),
            ("import 'package:http/http.dart' as http;\nfinal x = http.get(url);", "uses package:http, which connects"),
            ("import 'package:postgres/postgres.dart';", "uses package:postgres, which connects"),
            ("import 'package:golden_pack/golden_pack.dart';", "uses package:golden_pack, which reads files"),
            ("import 'package:glob/glob.dart';\nfinal x = Glob('lib/**');", "uses package:glob, which reads files"),
            ("import 'package:battery/battery.dart';\nfinal x = Supply().read();", "the side of a plugin for one system"),
            ("final x = Directory('/etc/ssl');", "a folder of the machine"),
            ("const at = '/etc/ssl';\nfinal x = Directory(at);", "a folder of the machine"),
            ("final x = Directory('../.dart_tool');", "which runs change"),
            ("final x = File(join(top, 'node_modules', n));", "which runs change"),
            ("const up = '../../';\nfinal x = File('$up$n');", "outside the repository"),
        ]
        for body, why in cases:
            for where in ("the test", "a part", "a helper of the app"):
                files = {C: IO + body}
                if where == "a part":
                    lines = (IO + body).split("\n")
                    heads = "\n".join(line for line in lines if line.startswith("import"))
                    rest = "\n".join(line for line in lines if not line.startswith("import"))
                    files = {C: heads + "\npart 'c.dart';", "test/c.dart": "part of 'c_test.dart';\n" + rest}
                elif where != "the test":
                    files = {C: "import 'package:app/a.dart';", "lib/a.dart": "export 'b.dart';", "lib/b.dart": IO + body}
                with self.subTest(body, where=where):
                    for name, text_ in files.items():
                        self.put(name, text_)
                    key, found = self.key()
                    self.assertIsNone(key)
                    self.assertIn(why, found)
        self.put(C, "final x = Platform.environment['ONLY_HERE'];")
        self.assertTrue(self.key(ONLY_HERE="1")[0])
        for value in ("/srv/x", "db.internal:5432"):
            self.assertIn("names a path or a server", self.key(ONLY_HERE=value)[1])

    def test_what_reaches_nothing_keeps_a_narrow_key(self):
        """Types, addresses and harmless members are no access; a file named in full is the only one that counts."""
        self.put("test/x.json", "1")
        for body in (
            "const shop = 'https://shop.vn', at = '192.168.1.20', body = {'build': 7};",
            "save(File to, {Socket? by, HttpClient? client}) => to is Directory ? <Link>[] : by;",
            "final x = Platform.isLinux, y = InternetAddress.loopbackIPv4, z = Isolate.run(() => 1);",
            "final x = Directory.systemTemp.createTempSync('x'), y = Process.runSync('chmod', ['1', x.path]);",
            "final x = File('test/x.json').readAsStringSync();",
            "import 'package:battery/battery.dart';\nfinal x = Battery();",
        ):
            with self.subTest(body):
                self.put(C, IO + body)
                before, why = self.key()
                self.assertTrue(before, why)
                self.put("test/other.json", body)
                self.assertEqual(self.key()[0], before)

    def test_worktrees_share_their_results(self):
        put(self.w.repo / ".gitignore", ".dart_tool/\n")
        git(self.w.top, ["init", "-q", "repo"])
        git(self.w.repo, ["add", "."])
        git(self.w.repo, ["commit", "-qm", "x"])
        self.put(C, IO + "final x = File(name);")
        self.runs([A, B, C])
        nested = self.w.repo / "one"
        git(self.w.repo, ["worktree", "add", "-q", "--detach", str(nested)])
        self.runs([])
        git(self.w.repo, ["worktree", "remove", "--force", str(nested)])
        other = self.w.top / "other"
        git(self.w.repo, ["worktree", "add", "-q", "--detach", str(other)])
        self.w.resolve(other)
        put(other / "app/test/c_test.dart", read(self.w.app / C))
        self.assertIn(str(self.w.app), self.runs([], app=other / "app")[1])
        put(other / "core/lib/src/deep.dart", "const deep = 3;\n")
        self.runs([A, C], app=other / "app")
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

    def test_what_a_run_writes_into_the_repository_does_not_count(self):
        self.put(C, IO + "final x = File(name);")
        for name in ("build/out", "linux/flutter/ephemeral/lock", ".flutter-plugins-dependencies", "../.dart_tool/x"):
            with self.subTest(name):
                self.put(name, "")
                self.put(C, IO + "final x = File(name); // %s" % name)
                self.runs([C], C, EDIT=self.w.app / name)
                self.runs([], C)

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
        self.put("integration_test/app_test.dart", "")
        for args in (
            ["--coverage", A], ["--update-goldens", A], ["--dart-define=URL=http://x", A], ["-d", "linux", A],
            ["--dart-define=HOST=10.0.2.2:8080", A], ["--dart-define=DATA=../data", A],
            ["--test-randomize-ordering-seed=random", A], ["integration_test/app_test.dart"],
        ):
            with self.subTest(args):
                _, out = self.runs(args[-1:], *args)
                self.assertIn("runs as given, nothing skipped or recorded", out)
                self.assertEqual(read(self.w.ran), "test %s\n" % " ".join(args))

    def test_files_the_configuration_chooses_are_left_to_the_runner(self):
        (self.w.app / "test/more").symlink_to(self.w.repo / "core")
        self.assertIn("runs as given", self.runs([], "test")[1])
        (self.w.app / "test/more").unlink()
        for body in ("filename: '*_spec.dart'", "{paths: [spec]}", "platforms: [chrome]", "include: gone.yaml"):
            with self.subTest(body):
                self.put("dart_test.yaml", body)
                _, out = self.runs([], "test")
                self.assertIn("runs as given", out)
                self.assertEqual(read(self.w.ran), "test test\n")
        self.put("dart_test.yaml", "filename: '*_spec.dart'")
        self.runs([A], A)
        self.runs([], A)

    def test_a_filter_that_matches_nothing_is_no_pass_of_its_own(self):
        self.put(A, "// WANTED\n")
        runner = FLUTTER.replace('"testCount": 1}', '"testCount": int("WANTED" in body)}')
        runner = runner.replace('    event("testStart", test={"id": number * 9 + 1', '''    if "WANTED" not in body:
        number += 1
        continue
    event("testStart", test={"id": number * 9 + 1''').replace("red else 0)", "red else 0 if clock else 79)")
        put(self.w.top / "sdk/bin/flutter", runner)
        self.assertEqual(self.runs([A, B], "--name", "x", A, B)[0], 0)
        self.assertEqual(self.runs([], "--name", "x", A, B)[0], 0)
        for _ in range(2):
            self.assertEqual(self.runs([B], "--name", "x", B)[0], 79)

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
            "import 'a.dart' if (dart.library.js_interop) 'no.dart' if (x.y == 'z') \"c.dart\" as q show R;\n"
            "export 'no.dart' if (dart.library.io) 'd.dart';\npart 'e.g.dart';\n"
            "void main() { print('''\nimport 'no.dart';\n'''); }\n"
        )
        self.assertEqual(source.imports, ["c.dart", "a.dart", "d.dart", "e.g.dart"])

    def test_only_a_whole_string_is_a_path(self):
        source = dart_inputs.parse(
            "final a = File('x/' 'y.json'), b = File(r'raw/$n',), c = File('x/$n'), d = File('x/${y(1)}');\n"
            "final e = File('a' + b), g = File(at(1)), h = Directory(x ?? 'y'), i = File.fromUri(u), j = matchesGoldenFile('k');\n"
        )
        self.assertEqual(source.files, [["package", ""]] * 6 + [["package", "raw/$n"], ["package", "x/y.json"], ["test", "k"]])

    def test_a_late_or_broken_source_has_no_answer(self):
        for text_ in ("void f() {}\nimport 'a.dart';\n", "final a = '", "/* open", "import '$x.dart';"):
            self.assertIsNone(dart_inputs.parse(text_), text_)


if __name__ == "__main__":
    unittest.main()
