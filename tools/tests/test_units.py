"""Small checks of single functions of the tool."""
import fnmatch
import math
import os
import posixpath
import signal
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "check_plugin"))

import docs  # noqa: E402
import presets  # noqa: E402
import statics  # noqa: E402
from common import Checker  # noqa: E402

from team_tool import accounts, golden  # noqa: E402
from team_tool.accounts import clock, live, rt, sys_, watch  # noqa: E402
from team_tool.snippets import board, lint, sessions, swap  # noqa: E402


def temp_folder(case):
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    return folder.name


def write(path, content):
    with open(path, "w", encoding="utf-8", newline="") as file:
        file.write(content)


def read(path):
    try:
        with open(path, encoding="utf-8", newline="") as file:
            return file.read()
    except OSError:
        return ""


class SplitPackTest(unittest.TestCase):
    def problems(self, agent, leader, named):
        root = Path(temp_folder(self))
        folder = root / "skills" / "dev-team" / "references"
        folder.mkdir(parents=True)
        items = {"a.md": "## 6. Rest\n%s\n\n## 7. Checks\n" % named, "b.md": "## 2. Checks\n"}
        for name, numbers in (("a.md", agent), ("b.md", leader)):
            write(folder / name, items[name] + "".join("%d. x\n" % n for n in numbers))
        registry = folder / "rule-packs.md"
        write(registry, "| `COST` | always | `dev-team/references/a.md` | `a.md` §7, `b.md` §2 | qc |\n")
        checker = Checker(root)
        packs = docs.check_packs(checker, registry, {name: [folder / name] for name in items})
        return packs["COST"], checker.problems

    def test_a_split_pack_holds_each_number_once(self):
        named = "an agent's `COST` range is `COST-1..2`, `COST-4`."
        self.assertEqual(self.problems([1, 2, 4], [3, 5], named), (5, []))
        _, gap = self.problems([1, 2, 4], [5], named)
        self.assertTrue(len(gap) == 1 and "each of 1..5 once" in gap[0], gap)
        _, double = self.problems([1, 2, 4], [3, 4, 5], named)
        self.assertTrue(len(double) == 1 and "each of 1..5 once" in double[0], double)

    def test_the_named_agent_range_is_what_the_file_holds(self):
        for named in ("an agent's `COST` range is `COST-1..3`.", "an agent's `COST` range is `COST-1..2`.", "none"):
            with self.subTest(named=named):
                _, found = self.problems([1, 2, 4], [3, 5], named)
                self.assertTrue(len(found) == 1 and "agent range" in found[0], found)


class GoldenTest(unittest.TestCase):
    def test_groups_strip_size_theme_and_scale_suffixes(self):
        self.assertEqual(golden.group_of("goldens/home_dark_390x844.png"), "goldens/home")
        self.assertEqual(golden.group_of("goldens/home.Light-2x.png"), "goldens/home")
        self.assertEqual(golden.group_of("card_tablet"), "card")
        self.assertEqual(golden.sheet_path("", "/a b/c", ""), "a_b_c")

    def test_written_png_reads_back(self):
        path = os.path.join(temp_folder(self), "x.png")
        rows = [bytes([1, 2, 3, 4, 5, 6]), bytes([7, 8, 9, 10, 11, 12])]
        golden.write_png(path, 2, rows)
        with open(path, "rb") as file:
            image = golden.read_png(file.read())
        self.assertEqual((image.width, image.height), (2, 2))
        self.assertEqual(bytes(image.rows[1][4:8]), bytes([10, 11, 12, 255]))

    def test_rounding_and_pair_sizes(self):
        def size(width, height):
            return golden.Image(width, height, [])

        self.assertEqual(golden.pair_size(size(100, 200), size(300, 200)), (200, [100, 300]))
        self.assertEqual(golden.pair_size(size(2000, 100), size(10, 100))[0], 45)


class PathsAndTimesTest(unittest.TestCase):
    def test_splitext_like_python(self):
        for path, parts in (("a/b.c.png", ("a/b.c", ".png")), (".hidden", (".hidden", "")),
                            ("..x.png", ("..x", ".png")), ("a.d/b", ("a.d/b", ""))):
            with self.subTest(path=path):
                self.assertEqual(posixpath.splitext(path), parts)

    def test_fnmatch_like_python(self):
        for name, pattern, matches in (("app/print/a.png", "*print*", True), ("a/b.png", "a/?.png", True),
                                       ("x1.png", "x[0-9].png", True), ("x1.png", "x[!0-9].png", False),
                                       ("[a", "[a", True)):
            with self.subTest(name=name, pattern=pattern):
                self.assertEqual(fnmatch.fnmatchcase(name, pattern), matches)

    def test_iso_times(self):
        self.assertEqual(sessions.epoch("2026-01-02T03:04:05Z"), 1767323045.0)
        self.assertEqual(sessions.epoch("2026-01-02T03:04:05.5+01:00"), 1767323045.5 - 3600.0)
        self.assertIsNone(sessions.epoch("yesterday"))
        self.assertIsNone(sessions.epoch("2026-02-30"))
        self.assertIsNone(sessions.ISO_TIME.fullmatch("2026-01-02")["zone"])

    def test_paths(self):
        self.assertEqual(posixpath.normpath("/a/./b/../c//"), "/a/c")
        self.assertEqual(posixpath.dirname("a/b"), "a")
        self.assertEqual(posixpath.dirname("b"), "")
        self.assertEqual(posixpath.join("a/", "b"), "a/b")
        self.assertEqual(repr("it's"), "\"it's\"")


class LintTest(unittest.TestCase):
    def test_patterns_compile_and_match(self):
        for pattern, matching, other in (
            (lint.HISTORY_COMMENT, ("// previously returned null", "# fix round 2"),
             ("// returns the newest entry",)),
            (lint.COMMENT, ("  // x", "x = 1  # y"), ("#include <x>",)),
            (lint.BAD, ("await page.waitForTimeout(500);", "await el.click({ force: true });",
                        "page.locator('//div')"), ("await page.getByRole('button').click();",)),
            (lint.SPEC, ("e2e/a.ts", "src/a.spec.ts", "test/a_test.dart"), ("src/a.ts",)),
        ):
            hit = lint.searcher(pattern)
            for line in matching:
                with self.subTest(line=line):
                    self.assertTrue(hit(line))
            for line in other:
                with self.subTest(line=line):
                    self.assertFalse(hit(line))

    def test_restating_signs(self):
        def found(path, text, is_new=lambda _line: True):
            return list(lint.restating(path, text, is_new))

        def tags(path, text):
            return [hit.tag for hit in found(path, text)]

        four = "# one\n# two\n# three\n# four\n"
        slashes = "// one\n// two\n// three\n// four\n"
        head = "#!/bin/bash\n# usage: x\n# more\n# more\n# more\nset -u\n"
        cases = (
            ("the leading block is a header", "a.sh", head, []),
            ("a header after the imports is still the leading block", "a.ts",
             f"import x from 'y'\n\n{slashes}\nconst z = 1\n", []),
            ("named", "a.sh", head + "\n# build_out <dir>: the build output.\nbuild_out() {\n  :\n}\n",
             ["names-next-line"]),
            ("rust doc", "a.rs", "fn a() {}\n\n/// clean_task_out removes things.\npub fn clean_task_out() {}\n",
             ["names-next-line"]),
            ("a plain word that is also the name is prose", "a.rs",
             "fn a() {}\n// key is per user, or two users share a cache entry\nlet key = user_key(user);\n", []),
            ("long", "a.rs", f"fn a() {{}}\n{slashes}fn b() {{}}\n", ["long-block"]),
            ("typed doc tags are not prose", "a.ts",
             "fn a() {}\n/**\n * Sums.\n * @param a first\n * @param b second\n */\nfunction sum(a, b) {}\n", []),
            ("Go wants the name first", "a.go", "package a\n\n// FooBar returns x.\nfunc FooBar() {}\n", []),
            ("yaml", "a.yaml", f"a: 1\n{four}b: 2\n", []),
            ("directives", "a.py",
             "x = 1\n# noqa: E501\n# type: ignore\n# pylint: disable=x\n# fmt: off\ny = 2\n", []),
            ("a call on the next line defines nothing", "a.ts",
             "x();\n// init() must run before render, or the canvas is null\ninit()\n", []),
            ("a doc on the first item is not the file header", "a.rs",
             "use std::io;\n\n/// clean_task_out removes things.\npub fn clean_task_out() {}\n", ["names-next-line"]),
            ("delimiter lines are not counted", "a.ts",
             "x();\n/**\n * Keyed per user.\n * Or two users share it.\n */\nconst a = 1;\n", []),
            ("the name on the first text line", "a.php",
             "<?php\n\nx();\n/**\n * getName returns the name.\n */\npublic function getName() {}\n",
             ["names-next-line"]),
            ("shell function", "a.sh", "set -u\n# prepare <name>: create the folder\nprepare() {\n  :\n}\n",
             ["names-next-line"]),
            ("ticked name", "a.rs", "x();\n/// `clean_task_out` removes things.\nfn clean_task_out() {}\n",
             ["names-next-line"]),
            ("prose that says region is still prose", "a.ts",
             "x();\n// each region keeps its own cache\n// one\n// two\n// three\nlet a = 1;\n", ["long-block"]),
            ("a directive does not split a block", "a.ts",
             "x();\n// one\n// eslint-disable-next-line\n// two\n// three\n// four\nlet a = 1;\n", ["long-block"]),
            ("a directive above the header keeps it the header", "a.sh",
             "#!/bin/bash\n# shellcheck disable=SC2034\n\n# usage: x\n# more\n# more\n# more\n\nset -u\n", []),
            ("use client", "a.tsx", f'"use client"\n{slashes}\nexport const a = 1;\n', []),
            ("heredoc text is data", "a.sh", f"x\ncat > f <<'EOF'\n{four}EOF\n", []),
            ("a triple-quoted string is data", "a.py", f'x = 1\ns = """\n{four}"""\n', []),
            ("flush", "a.py", "x = 1\n# flush() first or the last line is lost\nflush()\n", []),
            ("one-line function", "a.sh", "x\n# run_it: runs it\nrun_it() { :; }\n", ["names-next-line"]),
            ("a shift or here-string opens no heredoc", "a.sh",
             f'x\nmask=$((1 << bits))\ngrep x <<< "w"\n{four}y\n', ["long-block"]),
            ("quotes in a comment", "a.py", f'x = 1\n# a """ in a comment\ny = 2\n{four}z = 3\n', ["long-block"]),
        )
        for name, path, text, expected in cases:
            with self.subTest(name):
                self.assertEqual(tags(path, text), expected)
        with self.subTest("a script without an extension"):
            self.assertEqual(len(tags("my.dir/tool", f"#!/bin/sh\nx\n{four}y\n")), 1)
        with self.subTest("only blocks with a new line count"):
            self.assertEqual(found("a.rs", f"fn a() {{}}\n{slashes}fn b() {{}}\n", lambda _line: False), [])
        with self.subTest("the hit shows text, not a delimiter"):
            shown = found("a.ts", "x();\n/**\n * one\n * two\n * three\n * four\n */\nlet a = 1;\n")
            self.assertEqual(shown[0].text, "* one")


class BoardTest(unittest.TestCase):
    def test_a_compaction_run_again_after_a_conflict_logs_no_note_twice(self):
        folder = temp_folder(self)
        path, log = os.path.join(folder, "02_tasks.md"), os.path.join(folder, "02_tasks-log.md")
        args = [path, log, "0"]
        text = "| ID | Task | Status |\n|---|---|---|\n| T1 | a | done |\n\n## Notes\n- 10:00 T1 done\n"
        for was in ("", "# log\n- 09:00 earlier\n"):
            with self.subTest(was=was):
                write(path, text)
                if os.path.exists(log):
                    os.remove(log)
                if was:
                    write(log, was)
                written = f"{text}- 10:05 T2 begins\n"
                self.assertEqual(board.compact(args, lambda: write(path, written)), 1)
                logged = read(log)
                self.assertEqual(read(path), written)
                self.assertTrue(logged.startswith(was) and logged.endswith("- 10:00 T1 done\n"), logged)
                write(log, f"{logged}- another writer")
                write(path, written.replace("- 10:05", "- 10:01 T1 done\n  and pushed\n- 10:05"))
                self.assertEqual(board.compact(args, lambda: None), 0)
                self.assertEqual(read(log),
                                 f"{logged}- another writer\n- 10:01 T1 done\n  and pushed\n- 10:05 T2 begins\n")
                self.assertNotIn("T1 done", read(path))


class SwapFilesTest(unittest.TestCase):
    def test_a_board_written_since_it_was_read_is_never_replaced(self):
        folder = temp_folder(self)
        new, target = os.path.join(folder, "new"), os.path.join(folder, "board")
        write(target, "read")
        write(new, "compacted")
        self.assertTrue(swap.put_if(new, target, b"read"))
        self.assertEqual((read(target), read(new)), ("compacted", "read"))
        write(target, "written since")
        write(new, "compacted")
        self.assertFalse(swap.put_if(new, target, b"read"))
        self.assertEqual((read(target), read(new)), ("written since", "compacted"))

    def test_what_the_board_was_comes_out_whole_and_nothing_is_placed_over_a_file(self):
        folder = temp_folder(self)
        new, target, spare = (os.path.join(folder, name) for name in ("new", "board", "spare"))
        write(target, "old")
        write(new, "merged")
        swap.put(new, target, spare)
        self.assertEqual(read(target), "merged")
        self.assertEqual(read(new if os.path.exists(new) else spare), "old")
        write(new, "other")
        with self.assertRaises(FileExistsError):
            swap.place(new, target)
        self.assertEqual(read(target), "merged")
        swap.place(new, os.path.join(folder, "free"))
        self.assertEqual(read(os.path.join(folder, "free")), "other")


class WatchTest(unittest.TestCase):
    @unittest.skipUnless(hasattr(signal, "alarm"), "needs an alarm signal")
    def test_a_trial_of_new_code_that_never_ends_stops_without_its_watcher(self):
        folder = temp_folder(self)
        os.mkdir(os.path.join(folder, "team_tool"))
        write(os.path.join(folder, "team_tool", "__init__.py"), "")
        write(os.path.join(folder, "team_tool", "accounts.py"), "import time\ntime.sleep(60)\n")
        write(os.path.join(folder, "tool.py"), "")
        trial = watch.LOADS.replace("alarm(30)", "alarm(1)")
        command = [sys.executable, "-I", "-S", "-c", trial, folder, os.path.join(folder, "tool.py")]
        self.assertEqual(subprocess.run(command, timeout=20).returncode, -signal.SIGALRM)


class LoadCheckTest(unittest.TestCase):
    def test_a_module_that_writes_half_a_line_hides_no_broken_one(self):
        folder, problems = temp_folder(self), []
        os.makedirs(os.path.join(folder, "tools", "team_tool"))
        half = "import sys\nsys.stdout.write('half')\n"
        for name, body in (("__init__", ""), ("a", half), ("b", "raise ValueError('x')\n")):
            write(os.path.join(folder, "tools", "team_tool", name + ".py"), body)
        statics.check_loads(types.SimpleNamespace(root=Path(folder), problem=lambda _path, text: problems.append(text)))
        self.assertEqual(problems, ["module team_tool.b does not load: ValueError: x"])


class LiveTest(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "Unix processes")
    def test_only_a_process_that_runs_is_a_session(self):
        world = accounts.Accounts("/nonexistent/state", "/nonexistent/.claude.json", "/nonexistent/.claude")

        # the list was read while the process ran, whatever became of it since
        def users(pid):
            return world.among([live.Proc(pid, 1, "claude")])

        child = subprocess.Popen(["/bin/cat"], env={}, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(child.wait)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.kill)
        # `Popen` may return before the kernel has set up what /proc shows of the new program
        child.stdin.write(b"x")
        child.stdin.flush()
        self.assertEqual(child.stdout.read(1), b"x")
        found = users(child.pid)
        self.assertTrue(len(found) == 1 and found[0].account is None)
        child.stdin.close()
        if hasattr(os, "waitid"):
            # waits for the child and leaves it unreaped
            os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
            self.assertTrue(sys_.alive(child.pid), "not reaped yet")
            self.assertEqual(users(child.pid), [], "ended, not reaped")
        child.wait()
        self.assertEqual(users(child.pid), [], "gone")
        if not hasattr(os, "waitid"):
            self.skipTest("os.waitid is missing: the two checks of a child not reaped yet did not run")

    def test_process_lines_and_variables_are_read(self):
        listed = live.rows('  12     1 /sbin/init\n 340 12 claude -p "a b"\n77 1\nnot a line\n')
        self.assertEqual([(p.pid, p.parent, p.args) for p in listed],
                         [(12, 1, "/sbin/init"), (340, 12, 'claude -p "a b"'), (77, 1, "")])
        shown = "claude -p HOME=x PATH=/bin CLAUDE_CONFIG_DIR=/Users/a b/state/work HOME=/Users/a b\n"
        self.assertEqual(live.shown_variable(shown, "CLAUDE_CONFIG_DIR="), "/Users/a b/state/work")
        self.assertEqual(live.shown_variable(shown, "HOME="), "/Users/a b")
        self.assertIsNone(live.shown_variable("claude -p hi", "HOME="))


class PlainPathTest(unittest.TestCase):
    @unittest.skip("no function of the tool drops the verbatim prefix: pathlib's resolve does it on Windows")
    def test_plain_path_drops_the_verbatim_prefix(self):
        pass


class ClockTest(unittest.TestCase):
    def test_stamps_parse_as_python(self):
        for stamp, expected in (("1970-01-01T00:00:00Z", 0.0), ("2999-01-01T00:00:00Z", 32_472_144_000_000.0),
                                ("2025-12-17T09:00:00.5+01:00", 1_765_958_400_500.0), ("None", None),
                                ("2025-02-30T00:00:00Z", None), ("20251217T090000Z", 1_765_962_000_000.0)):
            with self.subTest(stamp=stamp):
                self.assertEqual(clock.parse_ms(stamp), expected)


class NumbersAndJsonTest(unittest.TestCase):
    def test_floats_print_as_python(self):
        for value, expected in ((1.0, "1.0"), (1765912345678.1235, "1765912345678.1235"), (1e16, "1e+16"),
                                (1e15, "1000000000000000.0"), (0.0001, "0.0001"), (0.00001, "1e-05"), (-2.5, "-2.5"),
                                (123456789012345680000.0, "1.2345678901234568e+20")):
            with self.subTest(value=value):
                self.assertEqual(rt.dumps(value, None, True), expected)

    def test_dumps_matches_python(self):
        value = {"a": [1, 2.0, {}], "b": "\u00e9\u2192\n", "c": {"d": []}}
        self.assertEqual(rt.dumps(value, None, True),
                         '{"a": [1, 2.0, {}], "b": "\\u00e9\\u2192\\n", "c": {"d": []}}')
        self.assertEqual(rt.dumps(value, 2, False),
                         '{\n  "a": [\n    1,\n    2.0,\n    {}\n  ],\n  "b": "\u00e9\u2192\\n",\n'
                         '  "c": {\n    "d": []\n  }\n}')

    def test_float_strings_parse_as_python(self):
        self.assertEqual(rt.parse_float(" 4_2 "), 42.0)
        self.assertEqual(rt.parse_float("1e3"), 1000.0)
        self.assertIsNone(rt.parse_float("_1"))
        self.assertIsNone(rt.parse_float("abc"))
        self.assertTrue(math.isinf(rt.parse_float("-inf")))


class PresetsTest(unittest.TestCase):
    def full(self):
        return "".join(f"--{token}: #000000;" for token in presets.TOKENS)

    def test_contrast_matches_wcag(self):
        self.assertLess(abs(presets.contrast("#000000", "#FFFFFF") - 21.0), 1e-6)
        self.assertLess(abs(presets.contrast("#767676", "#FFFFFF") - 4.54), 0.01)

    def test_flags_a_weak_pair_and_a_missing_token(self):
        light = self.full().replace("--bg-canvas: #000000", "--bg-canvas: #FFFFFF").replace(
            "--bg-surface: #000000", "--bg-surface: #FFFFFF")
        css = f':root {{\n{light}\n}}\n[data-theme="dark"] {{\n--bg-canvas: #0B0D10;\n}}'
        found = presets.problems(css)
        self.assertTrue(any(p.startswith("light: --on-primary on --color-primary is 1.00:1") for p in found), found)
        self.assertTrue(any(p.startswith("dark: missing --bg-surface") for p in found), found)

    def test_reads_each_theme_by_its_own_selector_line(self):
        css = f'[data-theme="dark"] {{\n{self.full()}\n}}\n:root {{\n--bg-canvas: #FFFFFF;\n}}'
        found = presets.problems(css)
        self.assertTrue(any(p.startswith("light: missing --bg-surface") for p in found), found)

    def test_rejects_a_malformed_hex_without_panicking(self):
        self.assertIsNone(presets.luminance("#a\u00e9bcd"))
        self.assertIsNone(presets.luminance("#+F0000"))


if __name__ == "__main__":
    unittest.main()
