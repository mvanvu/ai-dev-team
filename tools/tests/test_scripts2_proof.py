"""rule-checks.sh proof-hash, proof-table and fan-out (COST-23)."""
import os
import unittest

from test_scripts2_common import Case, err_of, out_of, put

HEAD = "# T1\n\n## Proof results\n| Result | Command | Files | Hash |\n|---|---|---|---|\n"


class Proof(Case):
    def check(self, *args, env=None):
        return self.script("rule-checks.sh", list(args), cwd=self.t, env=env)

    def hash(self, *files):
        got = self.check("proof-hash", *files)
        self.assertEqual(got.returncode, 0, err_of(got))
        return out_of(got).strip()

    def table(self, text):
        put(os.path.join(self.t, "notes.md"), text)
        got = self.check("proof-table", "notes.md")
        return got.returncode, out_of(got).splitlines()

    def setUp(self):
        super().setUp()
        for name, body in (("run.sh", "a"), ("src/b.py", "b"), ("my file", "c")):
            put(os.path.join(self.t, name), body)

    def test_the_hash_follows_names_and_content_in_any_order(self):
        both = self.hash("run.sh", "src/b.py")
        self.assertRegex(both, r"^[0-9a-f]{12}$")
        self.assertEqual(self.hash("src/b.py", "./run.sh", "run.sh"), both)
        self.assertNotEqual(self.hash("run.sh"), both)
        self.assertNotEqual(self.hash("my file"), self.hash("run.sh"))
        put(os.path.join(self.t, "run.sh"), "b")
        put(os.path.join(self.t, "src/b.py"), "a")
        self.assertNotEqual(self.hash("run.sh", "src/b.py"), both, "contents swapped")

    def test_the_hash_refuses_what_is_no_file(self):
        for args, named in ((["run.sh", "gone.sh"], "gone.sh"), (["src", "run.sh"], "src"), ([], "usage")):
            with self.subTest(args=args):
                got = self.check("proof-hash", *args)
                self.assertEqual(got.returncode, 64)
                self.assertEqual(got.stdout, b"")
                self.assertIn(named, err_of(got))

    def test_current_rows_pass(self):
        both, one = self.hash("run.sh", "src/b.py"), self.hash("run.sh")
        rows = [
            "| 40 ok | `run-heavy.sh ./run.sh all` | `run.sh`, `src/b.py` | `%s` |" % both,
            "| ok | ./run.sh a \\| tail -n 3 | src/b.py run.sh | %s |" % both,
            "|ok|./run.sh *|run.sh|%s|" % one,
            "ok | ./run.sh b | run.sh | %s" % one,
        ]
        text = HEAD + "\n".join(rows) + "\n\nA line.\n\n## Self-review\n| a | | | |\n"
        self.assertEqual(self.table(text), (0, ["COST-23 ok: 4 rows"]))
        self.assertEqual(self.table(text.replace("\n", "\r\n")), (0, ["COST-23 ok: 4 rows"]))

    def test_changed_and_missing_files_make_a_row_stale(self):
        both, one = self.hash("run.sh", "src/b.py"), self.hash("src/b.py")
        text = HEAD + "| ok | ./run.sh all | run.sh src/b.py | %s |\n| ok | ./b | src/b.py | %s |\n" % (both, one)
        put(os.path.join(self.t, "run.sh"), "changed")
        code, lines = self.table(text)
        self.assertEqual((code, len(lines)), (1, 1), lines)
        self.assertTrue(lines[0].startswith("COST-23 stale notes.md:6: ./run.sh all ("), lines)
        os.remove(os.path.join(self.t, "src/b.py"))
        code, lines = self.table(text)
        self.assertEqual((code, len(lines)), (1, 2), lines)
        self.assertIn("COST-23 stale notes.md:7: ./b (missing: src/b.py)", lines)

    def test_a_malformed_row_fails(self):
        one = self.hash("run.sh")
        for row in ("| ok | ./run.sh | run.sh | |", "| | ./run.sh | run.sh | %s |" % one, "| ok | ./run.sh | `` | x |",
                    "| ok | | run.sh | %s |" % one, "| ok | ./run.sh | run.sh |",
                    "| ok | ./run.sh | tail | run.sh | %s |" % one):
            with self.subTest(row=row):
                code, lines = self.table(HEAD + row + "\n")
                self.assertEqual((code, len(lines)), (1, 1), lines)
                self.assertIn("COST-23 malformed notes.md:6: ", lines[0])

    def test_notes_without_a_table(self):
        for text, code, start in (
            ("# T1\n\n## Self-review\n- ok\n", 1, "COST-23 missing notes.md: "),
            (HEAD, 1, "COST-23 missing notes.md: "),
            ("# T1\n\n## Proof results\nn-a: no proof scripts\n\n## Self-review\n- ok\n", 0, "COST-23 n-a: "),
            ("# T1\n\n### PROOF results\nn-a: no proof scripts (a doc change)\r\n", 0, "COST-23 n-a: "),
            ("# T1\n\n- The task has no proof scripts.\n", 1, "COST-23 missing notes.md: "),
            ("# T1\n\n## Proof results\nThere are no proof scripts for the mutants yet.\n", 1,
             "COST-23 missing notes.md: "),
            ("# T1\n\n## Proof results\n\n## Self-review\nn-a: no proof scripts\n", 1, "COST-23 missing notes.md: "),
            ("# T1\n\n## Proof results\nCOST-23 missing notes.md: no row under ## Proof results; a task without its"
             " own proof scripts says `n-a: no proof scripts` there\n", 1, "COST-23 missing notes.md: "),
        ):
            with self.subTest(text=text):
                got, lines = self.table(text)
                self.assertEqual((got, len(lines)), (code, 1), lines)
                self.assertTrue(lines[0].startswith(start), lines)
        self.assertEqual(self.check("proof-table", "gone.md").returncode, 64)

    def test_the_heading_counts_in_any_case_and_level(self):
        good, bad = "| ok | ./run.sh | run.sh | %s |\n" % self.hash("run.sh"), "| ok | ./run.sh | run.sh | x |\n"
        for heading, after in (("## PROOF RESULTS", "## Next"), ("# Proof Results", "## Next"),
                               ("### proof results (round 2)", "### Next"), ("####\tProof results", "## Next")):
            with self.subTest(heading=heading):
                text = HEAD.replace("## Proof results", heading) + "%s\n### Part\n" * (heading[2] != "#") + "%s\n"
                text = text.replace("%s", good) + after + "\n| a | | | |\n"
                code, lines = self.table(text)
                self.assertEqual((code, lines), (0, ["COST-23 ok: %d rows" % text.count(good)]))
                self.assertEqual(self.table(text.replace(good, bad))[0], 1)

    def test_a_table_is_read_from_the_tree_of_the_task(self):
        main, tree, ws = (os.path.join(self.t, name) for name in ("main", "tree", "main/.ai-dev-team/workspace"))
        harness, notes = os.path.join(ws, "qa-artifacts/T1/run.sh"), os.path.join(ws, "04_dev_T1.md")
        for path, body in ((main + "/src/a.py", "old"), (tree + "/src/a.py", "new"), (harness, "run")):
            put(path, body)

        def check(folder, *args):
            got = self.script("rule-checks.sh", list(args), cwd=folder)
            return got.returncode, out_of(got).strip()

        code, value = check(tree, "proof-hash", "src/a.py", harness)
        self.assertEqual(code, 0)
        put(notes, HEAD + "| ok | %s | src/a.py %s | %s |\n" % (harness, harness, value))
        self.assertEqual(check(tree, "proof-table", notes), (0, "COST-23 ok: 1 rows"))
        code, out = check(main, "proof-table", notes)
        self.assertEqual(code, 1)
        self.assertIn("a file changed since the run", out)
        put(harness, "changed")
        self.assertEqual(check(tree, "proof-table", notes)[0], 1)

    def test_fan_out_lists_scripts_that_start_jobs_side_by_side(self):
        ws = os.path.join(self.t, "work space")
        folder = os.path.join(ws, "qa-artifacts/T1")

        def check(*args):
            return self.check("fan-out", *args, env={"TEAM_WS": ws})

        self.assertIn("n-a", out_of(check()))
        put(os.path.join(folder, "clean.sh"), "\n".join((
            "#!/usr/bin/env bash",
            "# a & b",
            "a && b 2>&1 | c |& d &> e; f >&2",
            "x=$((a & 1)); (( a & b ))",
            "git commit -m \"a & b\" 'c & d'",
            "sed 's/x/&y/' f; sed s/x/\\&y/ f",
            "awk '",
            "  { gsub(/x/, \"&\"); print a & b }",
            "' f",
            "case $x in a) y ;& b) y ;;& esac",
            "cat > f <<'EOF'",
            "it's a & b",
            "EOF",
            "ls | xargs -P1 -n1 bash; ls | xargs -n4 x; parallel -j1 ./x",
            "echo in parallel; command -v parallel >/dev/null 2>&1 || exit",
            "sed 's/x/y/' <<'EOF'",
            "x='1 # it is",
            "a & b",
            "EOF",
            "# `a & b` is not used",
            "echo $'it\\'s & x'",
            "x=\"$(a && b)\"; y=\"$((a & 1)) & $(echo \"c & d\")\"",
            "bash -c 'echo \"a & b\"'; bash -c \"echo \\\"a & b\\\"\"",
            "echo $((1 << x)); eval \"a && b\"",
            "x=$(cd a &&",
            "  b)",
            "cat <<-E-1 <<\\F",
            "\ta & b",
            "\tE-1",
            "c & d",
            "F",
            "seq 9 | xargs -P4 -n1 run-heavy.sh ./x",
        )) + "\n")
        put(os.path.join(folder, "notes.txt"), "a & b\n")
        put(os.path.join(folder, "target/x.sh"), "a & b\n")
        put(os.path.join(folder, "node_modules/x.sh"), "a & b\n")
        clean = check()
        self.assertEqual((clean.returncode, out_of(clean).strip()), (0, "COST-23 ok"))
        for name, body, line in [
            ("loop.sh", "for k in 1 2; do\n  ./g.sh $k &\ndone\nwait\n", 2),
            ("inline.sh", "for k in 1 2; do ./g.sh $k & done; wait\n", 1),
            ("group.bash", "(a.sh & wait)\n", 1),
            ("code.sh", "bash -c './a & ./b'\n", 1),
            ("here.sh", "bash <<EOF\n./a & ./b\nEOF\n", 2),
            ("xargs.sh", "ls |\n  xargs -0 -P 4 ./g.sh\n", 2),
            ("long.sh", "ls | xargs \\\n  --max-procs=\"$N\" ./g.sh\n", 1),
            ("parallel.sh", "ls | parallel ./g.sh\n", 1),
            ("named", "#!/bin/bash\n./a & ./b\n", 2),
            ("escaped.sh", "echo $'it\\'s'\nfor k in 1 2; do ./g.sh $k & done\n", 2),
            ("quoted.sh", "ls\nx=\"$(a & b)\"\n", 2),
            ("lines.sh", "x=\"$(\n  echo \"a\"\n  ./a & ./b\n)\"\n", 1),
            ("after.sh", "x=\"$(echo \"it's\")\"\n./a & ./b\n", 2),
            ("eval.sh", "eval \"a & b\"\n", 1),
            ("timeout.sh", "timeout 9 parallel ./x ::: 1\n", 1),
            ("coproc.sh", "coproc a\n", 1),
            ("grep.sh", "ls | xargs -n 1 -P4 grep -P 1 x\n", 1),
            ("shift.sh", "x=$((1 << y))\n./a & ./b\n", 2),
            ("crlf.sh", "ls\r\n./a & ./b\r\n", 2),
        ]:
            with self.subTest(name):
                path = os.path.join(folder, name)
                put(path, body)
                got = check()
                self.assertEqual(got.returncode, 1, out_of(got))
                self.assertEqual(len(out_of(got).splitlines()), 1, out_of(got))
                self.assertTrue(out_of(got).startswith("COST-23 %s:%d: " % (path, line)), out_of(got))
                more = check("gone", folder)
                self.assertEqual((more.returncode, out_of(more)), (1, out_of(got)), "a missing folder given too")
                self.assertIn("gone", err_of(more))
                os.remove(path)

    def test_fan_out_reads_the_files_it_is_given(self):
        jobs, clean = os.path.join(self.t, "jobs.txt"), os.path.join(self.t, "clean.sh")
        put(jobs, "./a & ./b\n")
        put(clean, "./a\n")
        for args, code, out, named in (
            ((jobs,), 1, "COST-23 %s:1: ./a & ./b" % jobs, ""),
            ((clean, jobs), 1, "COST-23 %s:1: ./a & ./b" % jobs, ""),
            ((clean,), 0, "COST-23 ok", ""),
            (("gone.sh",), 64, "", "gone.sh"),
            ((clean, "gone"), 64, "", "gone"),
        ):
            with self.subTest(args=args):
                got = self.check("fan-out", *args)
                self.assertEqual((got.returncode, out_of(got).strip()), (code, out))
                self.assertIn(named, err_of(got))
                self.assertEqual(bool(err_of(got)), bool(named), err_of(got))


if __name__ == "__main__":
    unittest.main()
