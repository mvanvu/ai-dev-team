"""golden-diff through the team scripts, the added-lines lints and the shared history pattern."""
import re
import sys
import unittest

from scripts_support import TESTS, Tmp, cmd, git, png, refs, rgba, script, text, err, write


class GoldenTests(unittest.TestCase):
    def test_golden_diff_from_a_subfolder_reads_odd_names_and_flags_unreadable_images(self):
        t = Tmp()
        goldens = t.path() / "app/goldens"
        goldens.mkdir(parents=True)
        plain = rgba([10, 20, 30, 255], 4, 4)
        write(goldens / "home é shot.png", png(plain, 4, 8, 6))
        write(goldens / "icon.png", png([[0x12]] * 4, 2, 4, 3))
        write(goldens / "broken.png", b"\x89PNG\r\n\x1a\nbroken")
        git(t.path(), ["init", "-q"])
        git(t.path(), ["add", "-A"])
        git(t.path(), ["commit", "-qm", "base"])
        changed = list(plain)
        changed[0] = bytes([10, 20, 31, 255]) * 4
        write(goldens / "home é shot.png", png(changed, 4, 8, 6))
        write(goldens / "icon.png", png([[0x21]] * 4, 2, 4, 3))
        write(goldens / "broken.png", b"\x89PNG\r\n\x1a\nbroken too")
        out = t.path() / "out"
        got = (
            cmd(refs() / "tool")
            .args(["golden-diff", "--base", "HEAD", "--out"])
            .arg(out)
            .current_dir(t.path() / "app")
            .output()
        )
        so = text(got)
        self.assertEqual(got.returncode, 1, so)
        self.assertIn(" 25.00%  -                  goldens/home é shot.png  box=(0, 0, 3, 0)", so)
        for name in ("icon", "broken"):
            self.assertTrue(
                any(l.startswith("SKIP goldens/%s.png:" % name) and "flagged" in l for l in so.splitlines()), so
            )
        self.assertTrue("2 flagged" in so and "GONE" not in so, so)
        self.assertTrue((out / "goldens_home_é_shot.png").is_file())

    def test_golden_diff_flags_new_gone_size_unexpected_and_outliers(self):
        t = Tmp()
        g = t.path() / "g"
        g.mkdir()

        def solid(v, w, h):
            return png(rgba([v, v, v, 255], w, h), w, 8, 6)

        for name, img in [("a_1x.png", solid(1, 8, 8)), ("a_2x.png", solid(2, 8, 8)), ("a_3x.png", solid(3, 8, 8))]:
            write(g / name, img)
        write(g / "print.png", solid(9, 4, 4))
        write(g / "gone.png", solid(9, 4, 4))
        git(t.path(), ["init", "-q"])
        git(t.path(), ["add", "-A"])
        git(t.path(), ["commit", "-qm", "base"])

        def one_changed(v):
            rows = rgba([v, v, v, 255], 8, 8)
            rows[0][:4] = bytes([0, 0, 0, 255])
            return png(rows, 8, 8, 6)

        write(g / "a_1x.png", one_changed(1))
        write(g / "a_2x.png", one_changed(2))
        write(g / "a_3x.png", solid(7, 8, 8))
        write(g / "print.png", solid(9, 5, 4))
        (g / "gone.png").unlink()
        write(g / "new.png", solid(5, 2, 2))
        got = (
            cmd(refs() / "tool")
            .args(["golden-diff", "--base", "HEAD", "--expect-unchanged", "*print*", "--out", "o"])
            .current_dir(t.path())
            .output()
        )
        so = text(got)
        self.assertEqual(got.returncode, 1, so)
        for want in [
            "100.00%  OUTLIER            g/a_3x.png  box=(0, 0, 7, 7)",
            "  1.56%  -                  g/a_1x.png  box=(0, 0, 0, 0)",
            "100.00%  GONE               g/gone.png",
            "100.00%  NEW                g/new.png",
            " 20.00%  UNEXPECTED SIZE    g/print.png  box=(4, 0, 4, 3)",
            "sheet o/g_a.png (3 images, median 1.56%)",
            "summary: 6 images, 4 sheets, 4 flagged",
        ]:
            with self.subTest(want=want):
                self.assertIn(want, so)
        usage = cmd(refs() / "tool").args(["golden-diff"]).current_dir(t.path()).output()
        self.assertEqual(usage.returncode, 64)
        bad = cmd(refs() / "tool").args(["golden-diff", "--pa", "x"]).current_dir(t.path()).output()
        self.assertEqual(bad.returncode, 2)
        self.assertIn("ambiguous option: --pa could match --pair, --pair-map", err(bad))

    def test_golden_diff_pair_mode_matches_by_stem_and_map(self):
        t = Tmp()
        r, b = t.path() / "ref", t.path() / "build"
        r.mkdir()
        b.mkdir()
        write(r / "home_dark.png", png(rgba([0, 0, 0, 255], 4, 8), 4, 8, 6))
        write(b / "home_dark.png", png(rgba([255, 255, 255, 255], 4, 8), 4, 8, 6))
        write(r / "design-login.png", png(rgba([9, 9, 9, 255], 8, 4), 8, 8, 6))
        write(b / "login.png", png(rgba([9, 9, 9, 255], 8, 4), 8, 8, 6))
        write(b / "extra.png", png(rgba([9, 9, 9, 255], 2, 2), 2, 8, 6))
        write(b / "shot.jpg", b"x")
        write(t.path() / "map", "# build reference\nlogin design-login  # renamed\n")
        got = (
            cmd(refs() / "tool")
            .args(["golden-diff", "--pair"])
            .arg(r)
            .arg("--pair-map")
            .arg(t.path() / "map")
            .args(["--out", "o"])
            .arg(b)
            .current_dir(t.path())
            .output()
        )
        so = text(got)
        self.assertEqual(got.returncode, 0, so)
        self.assertIn("100.00  ref %s/home_dark.png 4x8  build %s/home_dark.png 4x8" % (r, b), so)
        self.assertTrue("  0.00  ref " in so and "not a PNG" in so, so)
        self.assertTrue("unmatched build " in so and "extra.png" in so, so)
        self.assertIn("summary: 2 pairs, 2 sheets, 1 unmatched build, 0 unmatched reference", so)
        self.assertTrue((t.path() / "o/home-pair.png").is_file() and (t.path() / "o/login-pair.png").is_file())
        missing = cmd(refs() / "tool").args(["golden-diff", "--pair"]).arg(r).current_dir(t.path()).output()
        self.assertEqual(missing.returncode, 64)


class LintTests(unittest.TestCase):
    def test_e2e_lint_and_history_comments_read_added_lines_only(self):
        t = Tmp()
        git(t.path(), ["init", "-q"])
        (t.path() / "e2e").mkdir()
        (t.path() / "src").mkdir()
        write(t.path() / "e2e/a.spec.ts", "await page.waitForTimeout(1);\n")
        write(t.path() / "src/b.ts", "const a = 1; // previously 0\n")
        git(t.path(), ["add", "-A"])
        git(t.path(), ["commit", "-qm", "base"])
        write(
            t.path() / "e2e/a.spec.ts",
            "await page.waitForTimeout(1);\n// test.only( in a comment\nawait save.click({ force: true });\ntest.only('x', f);\n",
        )
        write(t.path() / "src/b.ts", "const a = 1; // previously 0\nconst b = 2; // fix round 2\n// plain note\n")
        write(t.path() / "src/c.spec.ts", "page.locator('//div').nth(1);\n")
        write(t.path() / "notes.md", "used to be here # previously\n")
        files = ["e2e/a.spec.ts", "src/b.ts", "src/c.spec.ts", "notes.md"]
        lint = script("rule-checks.sh").args(["e2e-lint", "--"]).args(files).current_dir(t.path()).output()
        self.assertEqual(
            text(lint),
            "E2E-7 e2e/a.spec.ts:3: await save.click({ force: true });\nE2E-7 e2e/a.spec.ts:4: test.only('x', f);\n"
            "E2E-7 src/c.spec.ts:1: page.locator('//div').nth(1);\n",
        )
        self.assertEqual(lint.returncode, 1)
        comments = script("rule-checks.sh").args(["comments", "--"]).args(files).current_dir(t.path()).output()
        self.assertEqual(
            text(comments),
            "BASE-6 e2e/a.spec.ts:2: [other] // test.only( in a comment\n"
            "BASE-6 src/b.ts:2: [history] const b = 2; // fix round 2\n"
            "BASE-6 src/b.ts:3: [other] // plain note\n",
        )
        self.assertEqual(comments.returncode, 1)
        clean = script("rule-checks.sh").args(["comments", "--", "e2e/a.spec.ts"]).current_dir(t.path()).output()
        self.assertEqual(
            (clean.returncode, text(clean)), (0, "BASE-6 e2e/a.spec.ts:2: [other] // test.only( in a comment\n")
        )
        write(t.path() / "src/d.ts", "x();\n// one\n// two\n// three\n// four\nlet a = 1;\n")
        long = script("rule-checks.sh").args(["comments", "--", "src/d.ts"]).current_dir(t.path()).output()
        self.assertEqual(
            (long.returncode, text(long)),
            (
                1,
                "BASE-6 src/d.ts:2: [long-block] // one\nBASE-6 src/d.ts:3: [other] // two\n"
                "BASE-6 src/d.ts:4: [other] // three\nBASE-6 src/d.ts:5: [other] // four\n",
            ),
        )

    def test_history_pattern_is_shared(self):
        sys.path.insert(0, str(TESTS.parent))
        from team_tool.snippets import lint

        pattern = re.compile(lint.HISTORY_COMMENT)
        self.assertTrue(pattern.search("no longer needed"))
        self.assertIsNone(pattern.search("reads the newest entry"))


if __name__ == "__main__":
    unittest.main()
