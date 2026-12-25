"""compact-board and board-open of rule-checks.sh."""
import os
import unittest

from scripts_support import (
    TWO_TASKS, Tmp, assert_shows, board_open, board_open_of, err, read, script, text, write,
)


def compact(*args):
    return script("rule-checks.sh").arg("compact-board").args(args).output()


class CompactBoardTests(unittest.TestCase):
    def test_compact_board_moves_finished_and_superseded_notes_in_order(self):
        t = Tmp()
        ws = t.path()
        board = "\n".join([
            "# Task board",
            "",
            "| ID | Title | Status | Rounds |",
            "|---|---|---|---|",
            "| T1 | one | done | 0 |",
            "| T2 | two | in progress | 1 |",
            "| T10 | ten | done | 0 |",
            "",
            "## Notes",
            "- phase0: paths ok",
            "- eta: ~14:00 (set 10:00)",
            "- 10:01 spawn T1",
            "  detail of T1",
            "- resume: (10:30) old plan",
            "  1. old step",
            "- resume add: 2. old extra",
            "- 10:40 DONE gate T10",
            "- 10:50 spawn T2 (fix round 1)",
            "- eta: ~15:00 (set 11:00)",
            "- resume: (11:05) new plan",
            "- resume add: 3. new extra",
            "- 11:10 commit T1",
            "- held for user: logo",
            "",
            "## Other",
            "kept",
        ]) + "\n"
        write(ws / "02_tasks.md", board)
        out = compact(ws, "1")
        kept = read(ws / "02_tasks.md")
        log = read(ws / "02_tasks-log.md")
        self.assertEqual(out.returncode, 0, err(out))
        for want in [
            "- phase0: paths ok",
            "- 10:50 spawn T2 (fix round 1)",
            "- eta: ~15:00",
            "- resume: (11:05) new plan",
            "- resume add: 3. new extra",
            "- 11:10 commit T1",
            "- held for user: logo",
            "- log: 5 earlier notes",
            "## Other\nkept",
            "| T2 | two | in progress | 1 |",
        ]:
            with self.subTest(want=want):
                self.assertIn(want, kept)
        for moved in [
            "- eta: ~14:00",
            "- 10:01 spawn T1\n  detail of T1",
            "- resume: (10:30) old plan\n  1. old step",
            "- resume add: 2. old extra",
            "- 10:40 DONE gate T10",
        ]:
            with self.subTest(moved=moved):
                self.assertTrue(moved in log and moved not in kept, "%r not moved:\n%s\n---\n%s" % (moved, kept, log))
        self.assertLess(log.find("10:01"), log.find("10:40"))
        for line in board.splitlines():
            self.assertTrue(line in kept.splitlines() or line in log.splitlines(), "lost %r" % line)
        self.assertIn("none to move", text(compact(ws, "1")))
        self.assertEqual(read(ws / "02_tasks.md"), kept)
        none = compact(ws / "none")
        self.assertEqual(none.returncode, 64)

    def test_compact_board_keeps_open_tasks_pinned_notes_and_plain_log_notes(self):
        t = Tmp()
        ws = t.path()
        board = "\n".join([
            "# Task board",
            "",
            "| ID | Title | Verify | Status |",
            "|---|---|---|---|",
            "| T1 | one | go test \\| tee x | in progress |",
            "| **T2** | two | make | review |",
            "| T3 | three | make | done |",
            "",
            "| Fix | Owner |",
            "|---|---|",
            "| F1 | be |",
            "",
            "## Notes",
            "- 09:00 phase0: paths ok",
            "- 09:10 spawn T1",
            "- 09:20 spawn T2",
            "- 09:25 Needs your decision: logo",
            "- log: qa log of T3 at qa-artifacts/T3",
            "  second line",
            "- 09:30 resume: old",
            "- 09:40 done T3",
            "- 09:45 resume: new",
            "- 09:46 resume qc T2 at DONE",
            "- 09:47 running T1 fix round 1",
            "- running: T3 qc",
            "- running: T1 qc",
            "- 09:50 commit T3",
            "",
        ]) + "\n"
        write(ws / "02_tasks.md", board)
        out = compact(ws, "1")
        self.assertEqual(out.returncode, 0)
        kept = read(ws / "02_tasks.md")
        try:
            log = read(ws / "02_tasks-log.md")
        except OSError:
            log = ""
        for stay in [
            "- 09:00 phase0",
            "- 09:10 spawn T1",
            "- 09:20 spawn T2",
            "- 09:25 Needs your decision",
            "- log: qa log of T3",
            "  second line",
            "- 09:45 resume: new",
            "- 09:46 resume qc T2",
            "- 09:47 running T1 fix",
            "- running: T1 qc",
            "- 09:50 commit T3",
        ]:
            with self.subTest(stay=stay):
                self.assertIn(stay, kept)
        for go in ["- 09:30 resume: old", "- 09:40 done T3", "- running: T3 qc"]:
            with self.subTest(go=go):
                self.assertTrue(go not in kept and go in log, "%r not moved:\n%s\n---\n%s" % (go, kept, log))
        write(ws / "02_tasks.md", "## Notes\n- 09:00 a\n- 09:10 b\n- 09:20 c\n")
        out = compact(ws, "1")
        self.assertIn("none to move", text(out))

    def test_compact_board_keeps_the_newest_timeline_entries_when_fewer_than_keep(self):
        t = Tmp()
        ws = t.path()
        board = "| ID | Status |\n|---|---|\n| T1 | done |\n\n## Notes\n- 09:00 done T1\n- 09:10 commit T1\n"
        write(ws / "02_tasks.md", board)
        out = compact(ws, "3")
        self.assertIn("none to move", text(out))

    def test_compact_board_reads_dated_notes_and_keeps_a_note_in_one_piece(self):
        t = Tmp()
        ws = t.path()
        board = (
            "| ID | Status |\n|---|---|\n| T1 | done |\n| T2 | fix |\n\n## Notes\n- 12-22 09:00 resume: old\n"
            "- 12-22 09:10 T1 done\n\n  its detail\n- 12-22 09:11 T2 fix\n- 12-22 09:12 held for user: T1 logo\n"
            "- 12-23 09:00 resume: new\n- 12-23 09:10 T1 closed\n"
        )
        write(ws / "02_tasks.md", board)
        out = compact(ws, "1")
        self.assertIn("moved 2 of 7 notes", text(out))
        kept = read(ws / "02_tasks.md")
        assert_shows(kept, ["T1 logo", "resume: new"], ["resume: old", "T1 done", "its detail"])

    def test_compact_board_keeps_indented_lines_behind_the_log_pointer(self):
        t = Tmp()
        ws = t.path()
        timeline = "".join("- 09:%d step %d\n" % (m, m) for m in range(10, 20))
        for gap in ["", "\n"]:
            with self.subTest(gap=gap):
                pointer = "- log: 3 earlier notes in 02_tasks-log.md"
                board = "| ID | Status |\n|---|---|\n| T1 | fix |\n\n## Notes\n%s\n%s  detail kept\n%s" % (
                    pointer, gap, timeline)
                write(ws / "02_tasks.md", board)
                if (ws / "02_tasks-log.md").exists():
                    (ws / "02_tasks-log.md").unlink()
                compact(ws, "1")
                self.assertIn("detail kept", read(ws / "02_tasks.md") + read(ws / "02_tasks-log.md"))
                self.assertIn("detail kept", board_open(ws))


class BoardOpenTests(unittest.TestCase):
    def test_board_open_prints_the_open_rows_and_the_notes_a_resume_acts_on(self):
        t = Tmp()
        ws = t.path()
        board = """# Task board
Plan: 02_plan.md, commits approved

| ID | Task | Files | Status | Rounds |
|---|---|---|---|---|
| T1 | one | a | done (3ba68cbe) | 0 |
| T2 | two | done | in progress | 1 |
| T3 | three | b | done (push held) | 0 |
| T4 | four | c | done (unverified: SEC-2) | 0 |
| T5 | five | d | merged | 0 |

T9 | lost row | todo

## Notes
- phase0: paths ok
- TEAM_BIN=/opt/old
- TEAM_BIN=/opt/new
- 10:00 resume: old plan
  old detail
- 10:05 spawn T2
- 10:06 bug candidate: empty export
- 10:07 T2 blocked: needs user
- 10:08 T2 worktree route: ../wt-t2
- 10:09 Held for User: logo
- verdict gate T1: ok
- approvals: local commits yes
- 11:00 resume: new plan
  T2: developer, sonnet
- eta: ~14:40
- 11:20 T5 merged after the note
"""
        write(ws / "02_tasks.md", board)
        out = board_open(ws)
        for want in [
            "Plan: 02_plan.md, commits approved",
            "| ID | Task | Files | Status | Rounds |",
            "| T2 | two |",
            "| T3 | three |",
            "| T4 | four |",
            "T9 | lost row | todo",
            "- phase0: paths ok",
            "- TEAM_BIN=/opt/new",
            "- 10:06 bug candidate: empty export",
            "- 10:07 T2 blocked: needs user",
            "- 10:08 T2 worktree route: ../wt-t2",
            "- 10:09 Held for User: logo",
            "- approvals: local commits yes",
            "- 11:00 resume: new plan\n  T2: developer, sonnet",
            "- eta: ~14:40",
            "- 11:20 T5 merged after the note",
            "3 open rows, 2 finished rows",
        ]:
            with self.subTest(want=want):
                self.assertIn(want, out)
        for gone in ["| T1 |", "| T5 |", "/opt/old", "old plan", "old detail", "10:05", "verdict gate T1"]:
            with self.subTest(gone=gone):
                self.assertNotIn(gone, out)
        self.assertIn("newer than the `resume:` note", out)
        newer = out.find("newer than the `resume:` note")
        self.assertTrue(newer < out.find("- 11:20") and newer > out.find("- eta:"), out)
        self.assertEqual(read(ws / "02_tasks.md"), board)
        self.assertEqual(len(os.listdir(str(ws))), 1)

    def test_board_open_without_a_resume_note_says_so_and_prints_the_newest_timeline(self):
        t = Tmp()
        ws = t.path()
        notes = "".join("- 09:%d step %d\n" % (m, m) for m in range(10, 30))
        write(ws / "02_tasks.md", "| ID | Status |\n|---|---|\n| T1 | fix |\n\n## Notes\n" + notes)
        out = board_open(ws)
        self.assertTrue("no `resume:` note" in out and "- 09:29 step 29" in out and "- 09:20 step 20" in out, out)
        self.assertTrue("- 09:19" not in out and "10 older timeline" in out, out)
        missing = script("rule-checks.sh").arg("board-open").arg(ws / "none").output()
        self.assertEqual(missing.returncode, 64)

    def test_board_open_reads_dated_notes_and_leaves_old_ones_out(self):
        long = "x" * 400
        board = TWO_TASKS + (
            "- 12-22 09:00 resume: older plan\n"
            "  older detail\n"
            "- 12-22 09:05 eta: ~10:00\n"
            "- 2026-12-22 09:06 presence: away\n"
            "- 12-22 09:10 T1 first look\n"
            "- 12-22 09:20 T1 second look {long}\n"
            "- 12-22 09:21 waiting on the review of T2, worktree kept, known-red gone\n"
            "- 12-22 09:22 blocked: needs user, the login {long}\n"
            "- 12-22 09:23 checkpoint\n"
            "- held for user: the push of T2\n"
            "- held for user: the logo\n"
            "- T2 blocked no more\n"
            "resume (10:00, hand-off): undashed plan\n"
            "- 12-23 10:00 eta: ~12:00\n"
            "- 12-23 10:01 presence: here\n"
            "- 12-23 14:49 resume: newest plan {long}\n"
            "\n"
            "  T1: next step {long}\n"
            "- 12-23 14:50 T2 merged {long}\n"
            "\n"
            "## Later section\n"
        ).format(long=long) + "prose of that section\n" * 30
        whole = [
            "needs user, the login " + long,
            "- 12-23 14:49 resume: newest plan %s\n\n  T1: next step %s" % (long, long),
            "- 12-23 14:50 T2 merged " + long,
        ]
        out = board_open_of(board)
        assert_shows(out, whole, [])
        assert_shows(
            out,
            [
                "- 12-22 09:20 T1 second look",
                "… (line 12)",
                "- held for user: the logo",
                "- 12-23 10:00 eta: ~12:00",
                "- 12-23 10:01 presence: here",
                "line 27: ## Later section",
                "22 more: board lines",
                "T1: line 11",
                "4 superseded",
                "3 of finished tasks",
                "holds for the user among them: line 16",
                "grep -n <task> 02_tasks.md",
            ],
            ["older plan", "older detail", "~10:00", "away", "first look", "waiting on", "checkpoint", "the push",
             "T2 blocked", "undashed plan"],
        )

    def test_board_open_prints_the_newest_decisions_and_names_the_lines_of_the_others(self):
        board = TWO_TASKS
        for m in range(10, 30):
            board += "- 09:%d user chose colour %d %s\n" % (m, m, "y" * 300)
        board += "- 10:00 D7 holds for T1\n- 10:01 USER-3 closed with T2\n- 10:02 T1 step\n- 11:00 resume: plan\n"
        out = board_open_of(board)
        assert_shows(
            out,
            ["colour 29", "colour 16", "D7 holds for T1", "… (line 26)", "6 more: board lines 7, 8, 9, 10, 11, 12",
             "1 of finished tasks"],
            ["colour 15", "USER-3", "y" * 201],
        )

    def test_board_open_keeps_the_lines_after_a_blank_one_with_their_note(self):
        out = board_open_of(
            TWO_TASKS + "- 09:00 a\n\n  T1 held detail\n- 10:00 resume: plan\n\n  step one\n\n\n- 10:01 b\n")
        assert_shows(out, ["- 09:00 a\n\n  T1 held detail\n", "- 10:00 resume: plan\n\n  step one\n", "- 10:01 b"], [])

    def test_board_open_names_rows_without_a_status(self):
        side = "| ID | Files |\n|---|---|\n| T1 | a |\n| T8 | b |\n"
        out = board_open_of(side + "\n" + TWO_TASKS)
        assert_shows(out, ["line 4: | T8 | b |", "1 open rows, 1 finished rows"], ["line 3:"])
        out = board_open_of(side)
        assert_shows(out, ["no task table found", "line 3: | T1 | a |", "line 4: | T8 | b |"], ["open rows,"])

    def test_board_open_stays_short_on_a_long_board(self):
        board = "| ID | Task | Status | Rounds |\n|---|---|---|---|\n"
        for n in range(1, 60):
            board += "| T%d | %s | in progress, step %d | 0 |\n" % (n, "z" * 500, n)
        board += "\n## Notes\n- 08:59 held for user: the logo\n"
        for n in range(400):
            board += "- 09:%02d opened worktree ../w%d %s\n" % (n % 60, n, "w" * 300)
        for n in range(200):
            board += "- standing %d %s\n" % (n, "s" * 300)
        board += "- 11:00 resume: plan\n"
        for n in range(200):
            board += "- 11:%02d later %d %s\n" % (n % 60, n, "v" * 300)
        out = board_open_of(board)
        self.assertLess(len(out.encode("utf-8")), 32000)
        assert_shows(
            out,
            ["| T59 | ", "| in progress, step 59 |", "held for user: the logo", "- 11:00 resume: plan", "later 199",
             "standing 199", "400 older timeline"],
            ["later 0 ", "standing 0 ", "../w399"],
        )

    def test_board_open_says_what_is_wrong_with_a_row_or_the_file(self):
        board = (TWO_TASKS + "- 10:00 resume: plan\n  T3 first\n").replace(
            "| T2 | two | done |", "| T2 | two | done (push held) |")
        out = board_open_of(board.replace("\n", "\r\n"))
        assert_shows(
            out,
            ["done (push held)", "(status unclear, read as open)", "- 10:00 resume: plan\n  T3 first\n", "2 open rows"],
            ["\r"],
        )
        t = Tmp()

        def run():
            got = script("rule-checks.sh").arg("board-open").arg(t.path()).output()
            return got.returncode, err(got)

        code, said = run()
        self.assertTrue(code == 64 and str(t.path() / "02_tasks.md") in said, said)
        (t.path() / "02_tasks.md").mkdir()
        code, said = run()
        self.assertTrue(code == 1 and "board-open:" in said and "02_tasks.md" in said, said)

    def test_board_open_finds_notes_in_any_section(self):
        table = "| ID | Task | Status |\n|---|---|---|\n| T1 | one | todo |\n"
        notes = ("- 09:00 T1 older\n- 09:30 T1 old\n- resume (10:00 (leader), hand-off): the plan\n  step one\n"
                 "- 10:05 after it\n")
        for board in [
            "# Board\nintro prose\n%s\n%s" % (table, notes),
            "# Board\nintro prose\n%s\n## Notes\n- 08:00 begun\n\n## Added during the run\n%s" % (table, notes),
        ]:
            with self.subTest(board=board):
                out = board_open_of(board)
                assert_shows(
                    out,
                    ["the `resume:` note:\n- resume (10:00 (leader), hand-off): the plan\n  step one\n",
                     "- 10:05 after it", "intro prose", "T1 old", "T1: line"],
                    ["T1 older", "no `resume:` note"],
                )
                self.assertEqual(out.count("- 10:05 after it"), 1, out)
        out = board_open_of(
            table + "\n## Resume 12-02\nstep\n\n## Notes\n- 09:00 resume (new session). phase0: ok (all): yes\n")
        assert_shows(out, ["line 5: ## Resume 12-02", "no `resume:` note"], [])

    def test_board_open_leaves_columns_out_of_many_rows(self):
        board = "| ID | Task | Rules | Files | Depends on | Status |\n|---|---|---|---|---|---|\n"
        for n in range(1, 40):
            board += "| T%d | %s | COST | src/%s | T0 | fix |\n" % (n, "z" * 80, "f" * 80)
        out = board_open_of(board)
        assert_shows(out, ["| ID | Task | Depends on | Status |", "| T0 | fix |", "columns left out: rules, files"],
                     ["src/", "COST"])

    def test_board_open_names_an_addition_without_its_resume_note_and_what_the_user_said(self):
        out = board_open_of(
            "| ID | Status |\n|---|---|\n| T1 | done |\n| T2 | fix |\n\n## Notes\n- resume add: next do Z\n"
            "- 09:00 the user said no push before Friday\n- 09:01 a\n- 09:02 resume: go\n")
        self.assertIn("no push before Friday", out)
        out = board_open_of("| ID | Status |\n|---|---|\n| T2 | fix |\n\n## Notes\n- resume add: next do Z\n")
        self.assertIn("next do Z", out)


if __name__ == "__main__":
    unittest.main()
