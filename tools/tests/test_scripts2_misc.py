"""rule-checks.sh modes (close, agent context, review groups) and the final-review workflow."""

import json
import os
import re
import shutil
import unittest

import scripts_support as support
from test_scripts2_common import Case, out_of, err_of, put


class CleanAndCost(Case):
    def test_a_close_and_clean_task_agree_on_the_folders_of_a_task(self):
        state = os.path.join(self.t, ".ai-dev-team")
        ws = os.path.join(state, "workspace")
        names = [
            "T1", "T1-qc", "T1-verify", "T1-verifier", "T1-dev", "T1-developer", "T1-review", "T1-reviewer", "T1-r2", "T1-r12-qc", "T10", "T1-3",
            "T1-r", "T1-rx", "T1-r2-x", "T1-r2-qc-2", "T1-", "T1x", "T1_b", "AT1", "t1",
        ]
        artifacts = os.path.join(ws, "qa-artifacts")
        for name in names:
            put(os.path.join(artifacts, name, "target/x"), "x")
        put(os.path.join(ws, "02_tasks.md"), "| ID | Task | Status |\n|---|---|---|\n| T1 | a | done |\n| T2 | b | todo |\n")
        cleaned = self.script("rule-checks.sh", ["clean-task", ws, "T1"])
        out = out_of(cleaned)
        of_clean_task = [n for n in names if not os.path.exists(os.path.join(artifacts, n, "target"))]
        self.assertEqual(len(of_clean_task), 10, out)
        closed = self.script("rule-checks.sh", ["prune-archives", state, "--close", "all"])
        of_close = [n for n in names if not os.path.exists(os.path.join(artifacts, n))]
        self.assertEqual(of_close, of_clean_task, out_of(closed) + err_of(closed))

    def test_agent_context_and_run_cost_count_workflow_agents(self):
        proj = os.path.join(self.t, "app")
        os.makedirs(proj)
        slug = re.sub(r"[^A-Za-z0-9]", "-", proj)
        session = os.path.join(self.t, "cfg/projects", slug)
        run = os.path.join(session, "s1/subagents/workflows/wf_1")
        put(os.path.join(session, "s1.jsonl"), "{}\n")
        put(os.path.join(run, "journal.jsonl"), '{"type":"launched"}\n')
        put(
            os.path.join(run, "agent-r1.jsonl"),
            '{"message": {"role": "assistant", "usage": {"input_tokens": 1, "cache_read_input_tokens": 330000}}}\n',
        )
        put(os.path.join(run, "agent-r1.meta.json"), '{"description": "review:security", "agentType": "ai-dev-team:reviewer"}')

        def call(check):
            env = {"CLAUDE_CONFIG_DIR": os.path.join(self.t, "cfg")}
            return out_of(self.script("rule-checks.sh", [check, proj], env=env))

        so = call("agent-context")
        self.assertTrue(so.startswith("agent-context r1 330k turns=1 idle=0m workflow review:security HANDOVER\n"), so)
        so = call("run-cost")
        self.assertIn("run-cost agent reviewer - review:security", so)


class ReviewGroups(Case):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.t, "repo")
        os.makedirs(self.repo)
        self.git(self.repo, "init", "-q")

    def put_kb(self, path, kb):
        put(os.path.join(self.repo, path), ("x" * 99 + "\n") * (kb * 10))

    def review_groups(self, *args):
        out = self.script("rule-checks.sh", ["review-groups"] + list(args), cwd=self.repo)
        self.assertEqual(out.returncode, 0, err_of(out))
        return out_of(out)

    def commit(self, message):
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-qm", message)

    def group_line(self, so):
        line = next((x for x in so.split("\n") if x.startswith("[")), None)
        self.assertIsNotNone(line, so)
        return json.loads(line)

    def test_review_groups_split_a_large_diff_by_module(self):
        self.put_kb("README.md", 1)
        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "base")

        def groups(so):
            return [g["paths"] for g in self.group_line(so)]

        self.put_kb("server/orders/api.rs", 90)
        self.put_kb("server/orders/my model.rs", 60)
        self.put_kb("package-lock.json", 900)
        self.put_kb(".ai-dev-team/workspace/05_review_T1.md", 900)
        so = self.review_groups("HEAD")
        self.assertTrue(so.startswith("review-groups: 1 group") and "[" not in so, so)
        self.assertIn("\ncost: an estimate of 0.4M input-equivalent tokens per dimension (1 verifier)", so)

        self.put_kb("server/users/api.rs", 120)
        self.put_kb("web/orders/list.ts", 100)
        self.put_kb("web/users/list.ts", 80)
        so = self.review_groups("HEAD")
        self.assertEqual(groups(so), [["package-lock.json", "server/orders"], ["server/users"], ["web"]], so)
        self.assertIn("scope: git diff -M HEAD ", so)
        self.assertNotIn("WARNING", so)
        for i in range(9):
            self.put_kb("lib/m%d/a.rs" % i, 150)
        so = self.review_groups("HEAD")
        self.assertEqual(len(groups(so)), 12, so)
        self.assertNotIn("WARNING", so)
        self.assertIn("\ncost: an estimate of 5.0M input-equivalent tokens per dimension (12 verifiers)", so)
        for i in range(12):
            self.put_kb("lib/n%d/a.rs" % i, 150)
        so = self.review_groups("HEAD")
        self.assertLessEqual(len(groups(so)), 12, so)
        self.assertIn("WARNING", so)

        self.git(self.repo, "add", ".")
        self.git(self.repo, "commit", "-qm", "work")
        so = self.review_groups("HEAD~1..HEAD")
        self.assertIn("scope: git diff -M HEAD~1..HEAD -- . ':(exclude).ai-dev-team'\n", so)
        self.assertIn("[{", so)
        bad = self.script("rule-checks.sh", ["review-groups", "no-such-ref..HEAD"], cwd=self.repo)
        self.assertEqual(bad.returncode, 2)

    def test_review_groups_fill_a_group_before_the_next_one_starts(self):
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", "base")

        def run(sizes):
            shutil.rmtree(os.path.join(self.repo, "src"), ignore_errors=True)
            for name, kb in sizes:
                self.put_kb("src/%s/a.rs" % name, kb)
            return self.review_groups("HEAD")

        so = run([("m%d" % i, 110) for i in range(1, 10)])
        self.assertTrue(so.startswith("review-groups: 5 groups"), "two modules of 110 KB share a reviewer: " + so)
        for kb, warns in [(202, False), (285, False), (320, True)]:
            with self.subTest(kb=kb):
                so = run([("big", kb)])
                self.assertEqual("WARNING" in so, warns, so)

    def test_review_groups_measure_what_the_reviewers_read(self):
        def put_lines(path, kb):
            width = 90 - len(path)
            put(os.path.join(self.repo, path), "".join("%s %d %s\n" % (path, i, "x".rjust(width)) for i in range(kb * 10)))

        def diff(span, paths):
            done = self.run_cmd(["git", "diff", "-M", span, "--"] + list(paths), cwd=self.repo)
            return done.stdout

        def run():
            return self.review_groups("HEAD~1..HEAD")

        # a user setting must not make the measured diff differ from the one reviewers read
        self.git(self.repo, "config", "diff.renames", "false")
        for i in range(10):
            put_lines("old/m%d/a.rs" % i, 150)
        self.commit("step")
        self.git(self.repo, "mv", "old", "new")
        self.commit("step")
        so = run()
        self.assertTrue(so.startswith("review-groups: 1 group, 1 KB") and "[" not in so, so)

        # a file moved between modules of two groups, and names git quotes
        self.git(self.repo, "mv", "new/m0/a.rs", "zeta.rs")
        put_lines("new/m0/b.rs", 150)
        put_lines('new/we"ird/tab\there.rs', 60)
        put_lines("new/z\\back.rs", 60)
        put_lines("yard/a.rs", 150)
        self.commit("step")
        so = run()
        total = 0
        for group in self.group_line(so):
            for path in group["paths"]:
                self.assertTrue(diff("HEAD~1..HEAD", [path]), "%s: %s" % (path, so))
            own = diff("HEAD~1..HEAD", group["paths"])
            self.assertEqual(group["kb"], len(own) // 1000, so)
            total += len(own)
        self.assertEqual(total, len(diff("HEAD~1..HEAD", ["."])), "every file once, renames whole: " + so)

        put_lines("dump.sql", 900)
        self.commit("step")
        so = run()
        self.assertTrue(so.startswith("review-groups: 1 group") and "WARNING" in so, so)


class VerdictGate(Case):
    HEAD = "## Parts\n| Part | Files | Criteria | State |\n|---|---|---|---|\n"
    TAIL = ("\n## Files read\n| File | Status |\n|---|---|\n| src/a.ts | read |\n## Rule check\n| a | b |\n")

    def gate(self, text, role="verifier", name="05_verify_T1.md"):
        path = os.path.join(self.t, name)
        put(path, text)
        got = self.script("rule-checks.sh", ["verdict-gate", role, path])
        return got.returncode, out_of(got)

    def verdict(self, *states, tail="", final="APPROVED T1"):
        rows = "".join(f"| p{n} | `a\\|b.ts` | AC-{n} | {state} |\n" for n, state in enumerate(states))
        return self.HEAD + rows + self.TAIL + tail + final + "\n"

    def test_an_approval_has_every_part_passed(self):
        self.assertEqual(self.gate(self.verdict("passed", "`passed`"))[0], 0)
        for state in ("review", "testing", "fix"):
            with self.subTest(state):
                code, out = self.gate(self.verdict("passed", state))
                self.assertEqual(code, 1)
                self.assertIn(f"part(s) not passed: p1 ({state})", out)
                for final in ("CHANGES_REQUESTED T1", "BLOCKED T1: disk"):
                    self.assertEqual(self.gate(self.verdict("passed", state, final=final))[0], 0)
        for states in ((), ("done",), ("",)):
            with self.subTest(states):
                self.assertEqual(self.gate(self.verdict(*states))[0], 1)
        self.assertEqual(self.gate(self.verdict("passed").replace("State", "Result"))[0], 1)
        self.assertEqual(self.gate(self.verdict("passed").replace("## Parts", "## Groups"))[0], 1)

    def test_what_the_two_old_forms_check_stays(self):
        good = self.verdict("passed")
        for label, text in (
            ("no rule check", good.replace("## Rule check", "## Rules")),
            ("no files read", good.replace("| src/a.ts | read |\n", "")),
            ("an open major", self.verdict("passed", tail="[major] src/a.ts:3 \u2014 x\n")),
            ("an open major in a table", self.verdict("passed", tail="| major | src/a.ts:3 | not fixed |\n")),
            ("the mark in the text", self.verdict("passed", tail="[major] src/a.ts:3 - the label [fixed] is lost\n")),
            ("a fixed between bars in the text", self.verdict("passed", tail="[major] src/a.ts:3 - a | fixed | b\n")),
            ("the mark in the text of a cell", self.verdict("passed", tail="| major | the label [fixed] is lost |\n")),
            ("the mark before the severity", self.verdict("passed", tail="- [fixed] x\n- [major] src/a.ts:3 - x\n")),
            ("an approval that names the old verdict", self.verdict(
                "passed", "fix", final="APPROVED T1 (round 1 was CHANGES_REQUESTED)")),
            ("the same beside an open major", self.verdict(
                "passed", tail="[major] src/a.ts:3 - x\n", final="**APPROVED T1**, the CHANGES_REQUESTED is settled")),
            ("not run", self.verdict("passed", tail="AC-2 not run: no device\n")),
            ("no verdict", self.verdict("passed", final="")),
            ("an interim list", self.verdict("passed", "fix", final="PARTS T1: 1 fix, 0 testing")),
        ):
            with self.subTest(label):
                self.assertEqual(self.gate(text)[0], 1)
        for tail in ("[minor] src/a.ts:3 \u2014 x\n", "[major] [fixed] src/a.ts:3 \u2014 x\n",
                     "- **[major]** [fixed] src/a.ts:3 - x\n", "**[major] [fixed]** src/a.ts:3 - x\n",
                     "- major [fixed] src/a.ts:3 - x\n", "| major | src/a.ts:3 | `[fixed]` |\n",
                     "| major | src/a.ts:3 | fixed |\n", "CHANGES_REQUESTED T1\n\n- BLOCKED-STEP: none\n"):
            with self.subTest(tail):
                self.assertEqual(self.gate(self.verdict("passed", tail=tail))[0], 0)
        for final in ("CHANGES_REQUESTED T1", "CHANGES_REQUESTED T1, APPROVED only p0", "BLOCKED T1, was APPROVED"):
            with self.subTest(final):
                self.assertEqual(self.gate(self.verdict("fix", tail="APPROVED T1\n", final=final))[0], 0)

    def test_a_finding_counts_in_any_case_and_dress(self):
        at = " src/a.ts:3 \u2014 x"
        for found in ("### [major]" + at, "[Major]" + at, "## [BLOCKER]" + at, "- [Critical]" + at, "1. **[High]**" + at,
                      "**Major**" + at, "### Major:" + at, "- Major" + at, "#### blocker \u2014 the list is lost",
                      "**High:** none of the keys is hidden", "| Major |" + at + " | open |", "| **major** |" + at + " |",
                      "| [Critical] |" + at + " |", "> [major]" + at, "- [Major, D79]" + at, "| F1 | Blocker | x |",
                      "### F1 [major]" + at, "- **F1** [Blocker]" + at, "F-2: **[High]**" + at, "- [x] [major]" + at,
                      "(major)" + at, "### F1 (Major)" + at, "Severity: major", "- **Severity:** High",
                      "Blocker: 0 | Major: 2", "| T1 | major | - |", "### F1 [fixed] x\n\nSeverity: [major]"):
            with self.subTest(found):
                code, out = self.gate(self.verdict("passed", tail=found + "\n"))
                self.assertEqual(code, 1, out)
                self.assertIn("1 blocker/major/critical/high", out)
        for found in ("### [major] [fixed]" + at, "### [Major] [FIXED]" + at, "**Major** [fixed]" + at,
                      "### Major: [fixed]" + at, "| Major |" + at + " | Fixed |", "| **major** | [fixed]" + at + " |",
                      "### F1 [major] [fixed]" + at, "Severity: major [fixed]",
                      "### [major] [fixed]" + at + "\n\nSeverity: major"):
            with self.subTest(found):
                code, out = self.gate(self.verdict("passed", tail=found + "\n"))
                self.assertEqual(code, 0, out)
        self.assertEqual(self.gate("APPROVED\n### [Major]" + at + "\n" + self.TAIL, "reviewer", "05_review_T1.md")[0], 1)

    def test_a_severity_word_that_names_no_finding(self):
        for line in ("### Major findings", "### Major", "**Critical**: none", "### Blocker: 0", "- Major: none left.",
                     "High contrast passes.", "- High contrast passes", "- Higher widths pass", "No [major] is open.",
                     "| Blocker | Major | Minor |\n|---|---|---|\n| 0 | 0 | 2 |", "| Major | 0 |", "### [minor] x",
                     "Major parts were read: src/a.ts",
                     "Blocker: 0 | Major: 0", "**Blocker**: 0 | **Major**: none",
                     "| Critical | 0 | - |", "| **Major** | 0 | 0 | none |",
                     "The row `| Major | 0 | 0 |` counts nothing", "Major: -", "Major: no", "### Major:",
                     "- **High** priority criteria all pass", "**High-risk path** src/a.ts:3 read",
                     "- Critical path src/a.ts:3 was driven", "### F1 [minor] x", "T1 (high contrast) passes",
                     "Severity: minor", "Severity: high contrast is no criterion",
                     "`[major] src/a.ts:3 - x` is how a finding is written"):
            with self.subTest(line):
                code, out = self.gate(self.verdict("passed", tail=line + "\n"))
                self.assertEqual(code, 0, out)

    def test_a_sign_off_has_no_parts_and_the_old_files_keep_their_forms(self):
        report = "## Rule check\n| a | b |\nAPPROVED\n"
        self.assertEqual(self.gate(report, name="05_sign-off.md")[0], 0)
        self.assertEqual(self.gate(report + "flow 3 not driven\n", name="05_sign-off.md")[0], 1)
        self.assertEqual(self.gate(report)[0], 1)
        self.assertEqual(self.gate("## Rule check\n| a | b |\nQC_PASS\n", "qc", "05_qc_report.md")[0], 0)
        self.assertEqual(self.gate("## Rule check\n| a | b |\nQC_PASS\nnot run\n", "qc", "05_qc_T1.md")[0], 1)
        self.assertEqual(self.gate("APPROVED\n" + self.TAIL, "reviewer", "05_review_T1.md")[0], 0)
        self.assertEqual(self.gate("x", "tester")[0], 64)


class FinalReview(unittest.TestCase):
    def test_final_review_never_drops_what_a_reviewer_left(self):
        def labels(got):
            return [c["label"] for c in got["calls"]]

        finding = "{ title: 't', file: 'a.rs', severity: 'major', scenario: 's', fix: 'f' }"

        got = support.final_review(
            '{"dimensions": ["correctness", "ui"], "scope": "git diff a..b"}',
            "return label.startsWith('verify') ? { status: 'confirmed', reason: 'r' } : "
            "{ findings: label === 'review:ui' ? [] : [%s], notReviewed: [] }" % finding,
        )
        if got is None:
            self.skipTest("no Node here")
        self.assertEqual(labels(got), ["review:correctness", "review:ui", "verify:a.rs"])
        self.assertEqual(len(got["result"]["confirmed"]), 1)
        self.assertEqual(got["result"]["notReviewed"], [])
        self.assertEqual(got["result"]["missingDimensions"], 0)
        # a complete review must be able to answer []: each entry costs a further reviewer
        left = got["calls"][0]["schema"]["properties"]["notReviewed"]["description"]
        for part in ["you were asked to review", "matter for your dimension", "did not get to", "lock files", "[]"]:
            self.assertIn(part, left)

        # the further agent covers one file and leaves one
        got = support.final_review(
            '{"dimensions": ["correctness"], "scope": "git diff a..b"}',
            "if (label.startsWith('verify')) return { verdicts: [{ number: 1, status: 'confirmed', reason: 'r' }, "
            "{ number: 2, status: 'confirmed', reason: 's' }] }; "
            "return label.endsWith(':rest') ? { findings: [%s], notReviewed: ['c.rs'] } "
            ": { findings: [%s], notReviewed: ['b.rs', 'c.rs'] }" % (finding, finding),
        )
        self.assertEqual(labels(got)[:2], ["review:correctness", "review:correctness:rest"])
        rest = got["calls"][1]["prompt"]
        self.assertIn("b.rs", rest)
        self.assertIn("c.rs", rest)
        self.assertEqual(len(got["result"]["confirmed"]), 2, "both agents' findings count")
        self.assertEqual(got["result"]["notReviewed"], [{"dimension": "correctness", "files": ["c.rs"]}])

        # majors of one file share a verifier, six at most; a security, critical, high or blocker finding never does
        found = ", ".join("{ title: 't%d', file: '%s', severity: '%s', scenario: 's', fix: 'f' }" % row for row in (
            [(n, "a.rs", "major") for n in range(8)] + [(8, "a.rs", "blocker"), (9, "b.rs", "major"), (10, "a.rs", "minor"),
                                                        (11, "a.rs", "high")]))
        answer = (
            "if (!label.startsWith('verify')) return { findings: [%s], notReviewed: [] }; "
            "if (!prompt.includes('each of these findings')) return { status: 'confirmed', reason: 'alone' }; "
            "const numbers = prompt.includes('6. {') ? [%%s] : [2, 1]; return { verdicts: numbers.map(number => "
            "({ number, status: number === 2 ? 'refuted' : 'confirmed', reason: 'r' + number })) }" % found)
        got = support.final_review('{"dimensions": ["correctness"], "scope": "x"}', answer % "3, 2, 1, 4, 6, 5")
        self.assertEqual(sorted(labels(got)[1:]), ["verify:a.rs"] * 4 + ["verify:b.rs"])
        self.assertEqual([f["title"] for f in got["result"]["confirmed"]],
                         ["t0", "t2", "t3", "t4", "t5", "t6", "t8", "t9", "t11"], "each verdict goes to its number")
        self.assertEqual(got["result"]["uncertain"], [])
        self.assertEqual([f["title"] for f in got["result"]["minor"]], ["t10"])
        for numbers in ("0, 1, 2, 3, 4, 5", "2, 3, 4, 5, 6, 7", "1, 2, 3, 4, 5", "1, 2, 2, 4, 5, 6",
                        "1, 2, 3, 4, 5, 6, 2", ""):
            with self.subTest(numbers=numbers):
                got = support.final_review('{"dimensions": ["correctness"], "scope": "x"}', answer % numbers)
                self.assertEqual([f["title"] for f in got["result"]["uncertain"]],
                                 ["t0", "t1", "t2", "t3", "t4", "t5"], "no verdict of a mixed-up share counts")
                self.assertEqual([f["title"] for f in got["result"]["confirmed"]], ["t6", "t8", "t9", "t11"])
        got = support.final_review('{"dimensions": ["security"], "scope": "x"}', answer % "1")
        self.assertEqual(len(labels(got)), 12, "one verifier per security finding")

        # groups: each agent gets its own paths, the other groups and the contracts; a failed group is reported
        got = support.final_review(
            '{"dimensions": ["correctness", "security"], "scope": "git diff a..b", "maxAgents": 2,\n'
            '"groups": [{"paths": ["server"]}, {"paths": ["web/a", "web/b"]}], '
            '"contracts": ["POST /orders: server/orders, web/a"]}',
            "if (label === 'review:security:2') throw new Error('x'); return { findings: [], notReviewed: [] }",
        )
        self.assertEqual(
            labels(got),
            ["review:correctness:1", "review:correctness:2", "review:security:1", "review:security:2"],
        )
        first = got["calls"][0]["prompt"]
        for part in ['"server"', "web/a, web/b", "POST /orders"]:
            self.assertIn(part, first)
        self.assertEqual(got["peak"], 2)
        self.assertEqual(got["result"]["missingDimensions"], 0)
        self.assertEqual(got["result"]["notReviewed"], [{"dimension": "security", "files": ["web/a", "web/b"]}])

        got = support.final_review('{"dimensions": ["ui"], "scope": "x"}', "return null")
        self.assertEqual(got["result"]["missingDimensions"], 1)
        self.assertEqual(got["result"]["notReviewed"][0]["dimension"], "ui")


if __name__ == "__main__":
    unittest.main()
