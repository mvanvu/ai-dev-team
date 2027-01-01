"""Closing a board: which documents and rows stay, and what a concurrent or cut run keeps."""
import json
import os
import unittest

from guard_support import (
    BOARD, FIX, RUN, Refused, GuardCase, archived, batch_run, clock, close, close_cmd, close_with,
    given_command, guard, hook_reason, jdump, read, real_ws, review_spawn, row_counts, row_states, rule_checks,
    second_boards, sh, skill_load, stays, tool_line, tree, with_, write,
)


def append(path, text):
    with open(path, "a", encoding="utf-8", newline="") as file:
        file.write(text)


def once_at(target, act):
    """A `before` for close_with that runs `act` once, ahead of the change to `target`; `ran` says it did."""
    ran = []

    def before(path):
        if path == target and not ran:
            ran.append(True)
            act()
        return True

    before.ran = ran
    return before


def cut_after(target):
    """A `before` that lets the change to `target` happen and stops at the next one."""
    turned = [False]

    def before(path):
        go = not turned[0]
        turned[0] = turned[0] or path == target
        return go

    return before


def archive_of(state):
    return next(os.path.join(state, n) for n in os.listdir(state) if "workspace_" in n)


class CloseRowTests(GuardCase):
    def check_rows(self, board, rows, label):
        for row in rows:
            self.assertEqual(board.count(row), 1, "%s %s: %s" % (label, row, board))

    def check_stays(self, state, expected, out):
        for id_, here in expected:
            self.assertEqual(stays(state, id_), here, "%s: %s" % (id_, out))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_the_documents_of_the_running_batch_stay_whatever_their_names(self):
        web = RUN.replace("R1", "W1")
        for n, (old, running, documents) in enumerate([
            ("02_tasks-fix.md", "02_tasks-web-fix.md",
             ["01_spec-web-fix.md", "02_plan-web-fix.md", "02_ui-spec-web-fix.md"]),
            ("02_tasks2.md", "02_tasks.md", ["01_spec_v2.md", "02_plan2.md", "00_research2.md"]),
        ]):
            with self.subTest(old=old):
                boards = [(old, FIX, 600), (running, web, 2)]
                state, ws, _ = real_ws("test-doc-%d" % n, boards, ["W1", "F1"], documents)
                code, out = close_cmd(state, running)
                self.assertEqual(code, 0, "%s: %s" % (old, out))
                for file in documents:
                    self.assertTrue(os.path.exists(os.path.join(ws, file)),
                                    "%s is the running batch's, %s closed: %s" % (file, old, out))
                self.assertTrue(stays(state, "W1") and not stays(state, "F1"), "%s: %s" % (old, out))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_the_running_board_is_named_by_the_leader_never_guessed(self):
        stale = "# Board\n\n| ID | Task | Status |\n|---|---|---|\n| A1 | import | done |\n| A2 | export | in progress |\n"
        live = "# Board\n\n| ID | Task | Status |\n|---|---|---|\n| B1 | search | done |\n| B2 | filters | todo |\n"
        boards = [("02_tasks.md", stale, 14400), ("02_tasks-search.md", live, 1)]
        state, ws, lead = real_ws("test-named", boards, ["A1", "B1"], ["01_spec.md"])
        before = tree(state)
        code, out = close_cmd(state, "")
        self.assertTrue(code == 64 and "02_tasks-search.md" in out and "last argument" in out, "%d: %s" % (code, out))
        self.assertEqual(tree(state), before, out)
        reason = hook_reason(review_spawn(lead))
        self.assertTrue("02_tasks-search.md, 02_tasks.md" in reason and "last argument" in reason, reason)
        code, out = close_cmd(state, "02_tasks-search.md")
        self.assertEqual(code, 0, out)
        self.assertTrue(stays(state, "B1") and not stays(state, "A1"), out)
        board = read(os.path.join(ws, "02_tasks.md"))
        self.assertTrue("| B2 | filters | todo |" in board and "| A2 | export | in progress |" in board, board)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_board_closes_only_when_every_row_of_it_is_read(self):
        hand = (
            "# Sprint 3\n\n"
            "| # | Id | Title | **status** | Remarks |\n|--:|:--|---|---|---|\n"
            "| 1 | [T1](#t1) | login | Done ✅ | shipped |\n"
            "| 2 | T2 (retry) | export | **in review** | |\n"
            "| 3 | `T3` | import | done, push held for user | |\n"
            "| 4 | ~~T4~~ | old idea | cancelled | |\n"
            "\nSecond wave:\n\n"
            "| Id | Title | Status |\n|---|---|---|\n| T5 | mail | todo |\n| T6 | print | merged |\n"
            "\n| ID | Minutes |\n|---|---|\n| T1 | 40 |\n| T6 | 15 |\n"
            "\n## Notes\n- 09:00 T2 in review\n- [ ] ask about T5\n| a | b |\n"
        )
        ids = ["R1", "T1", "T2", "T3", "T4", "T5", "T6"]
        state, ws, _ = real_ws("test-read", [("02_tasks.md", RUN, 5), ("02_tasks-s3.md", hand, 900)], ids, [])
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        board = read(os.path.join(ws, "02_tasks.md"))
        self.check_rows(board, ["| 2 | T2 (retry) | export |", "| 3 | `T3` | import | done, push held for user |",
                                "| T5 | mail | todo |", "- [ ] ask about T5"], "")
        self.check_stays(state, [("T1", False), ("T2", True), ("T3", True), ("T4", False), ("T5", True),
                                 ("T6", False), ("R1", True)], out)
        self.assertTrue("T3" in out and "done, push held for user" in out, "a status that says more is printed: " + out)
        self.assertEqual(row_counts(board), (0, 4), board)

        over = (hand.replace("**in review**", "done").replace("done, push held for user", "done")
                .replace("| todo |", "| dropped |"))
        state, ws, _ = real_ws("test-read-all", [("02_tasks.md", over, 900)], ["T1", "T5"], ["01_spec.md"])
        code, out = close_cmd(state, "all")
        self.assertTrue(code == 0 and " 0 open rows" in out, "the side table opens no row: " + out)
        self.assertTrue(not stays(state, "T1") and not stays(state, "T5")
                        and not os.path.exists(os.path.join(ws, "01_spec.md")), out)

        for n, (label, text, part) in enumerate([
            ("a checklist", "# Todo\n\n- [x] B1 login\n- [ ] B2 export\n", "B2 export"),
            ("no ID column", "| Task | State |\n|---|---|\n| B1 | open |\n", "| Task | State |"),
            ("two IDs in a cell", "| ID | Task | Status |\n|---|---|---|\n| B1, B2 | pair | done |\n", "B1, B2"),
            ("no ID in a row", "| ID | Task | Status |\n|---|---|---|\n| B1 | a | done |\n| | pair | todo |\n", "pair"),
            ("a side table of a task with no row",
             "| ID | Task | Status |\n|---|---|---|\n| B1 | a | done |\n\n| ID | Minutes |\n|---|---|\n| B7 | 5 |\n",
             "B7"),
            ("rows under no header", "Rows:\n\n| B1 | a | todo |\n| B2 | b | done |\n", "| B1 | a | todo |"),
        ]):
            with self.subTest(label=label):
                boards = [("02_tasks.md", RUN, 5), ("02_tasks-b.md", text, 900)]
                state, _, _ = real_ws("test-unread-%d" % n, boards, ["B1", "B2", "R1"], [])
                before = tree(state)
                code, out = close_cmd(state, "02_tasks.md")
                self.assertTrue(code == 1 and "nothing moved" in out and "02_tasks-b.md" in out and part in out,
                                "%s: %d: %s" % (label, code, out))
                self.assertEqual(tree(state), before, "%s: %s" % (label, out))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_an_open_row_already_on_the_running_board_is_named_and_keeps_its_notes(self):
        held = "| T7 | mail digest | blocked: needs user | 1 |\n"
        old = (BOARD + held + "| T8 | icons | done | 0 |\n\n## Notes\n- 09:10 T7 waits for the sender address\n"
               "  the user knows it\n- 09:20 T8 done\n")
        run = BOARD + held + "| N1 | search | in progress | 0 |\n\n## Notes\n- 11:00 N1 started\n"
        boards = [("02_tasks-old.md", old, 600), ("02_tasks.md", run, 3)]
        state, ws, _ = real_ws("test-same", boards, ["T7", "T8", "N1"], [])
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        self.assertTrue(any("T7" in x and "02_tasks-old.md" in x and "already" in x for x in out.split("\n")), out)
        board = read(os.path.join(ws, "02_tasks.md"))
        self.assertEqual(board.count(held), 1, board)
        self.assertTrue("- 09:10 T7 waits for the sender address\n  the user knows it\n" in board
                        and "09:20" not in board, board)
        self.assertTrue(stays(state, "T7") and stays(state, "N1") and not stays(state, "T8"), out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_an_entry_that_cannot_move_stays_and_the_close_ends(self):
        boards = [("02_tasks.md", RUN, 5), ("02_tasks-fix.md", FIX, 600)]
        state, ws, lead = real_ws("test-stuck", boards, ["F1", "R1"], [])
        stuck = os.path.join(ws, "qa-artifacts/F1")
        os.chmod(stuck, 0o555)
        self.addCleanup(lambda: os.path.isdir(stuck) and os.chmod(stuck, 0o755))
        try:
            os.rename(stuck, os.path.join(ws, "probe"))
            self.skipTest("a user that no permission stops")
        except OSError:
            pass
        code, out = close_cmd(state, "02_tasks.md")
        os.chmod(stuck, 0o755)
        self.assertEqual(code, 0, out)
        self.assertTrue(any("qa-artifacts/F1" in x and "left" in x for x in out.split("\n"))
                        and os.path.exists(os.path.join(stuck, "test.log")), out)
        for gone in [os.path.join(ws, "04_dev_F1.md"), os.path.join(ws, "02_tasks-fix.md"),
                     os.path.join(state, "closing")]:
            self.assertFalse(os.path.exists(gone), "%s: %s" % (gone, out))
        self.assertNotIn("--close", hook_reason(review_spawn(lead)), "nothing is left to close")

        state, ws, lead = real_ws("test-stuck-use", boards, ["F1", "R1"], [])
        with self.assertRaises(Refused):
            close(state, "02_tasks.md", 2)
        self.assertTrue(os.path.exists(os.path.join(state, "closing")))
        write(os.path.join(ws, "02_tasks-fix.md"), "%s- in use: session b, %s\n" % (FIX, clock(0)))
        reason = hook_reason(review_spawn(lead))
        self.assertIn("closing", reason)
        code, out = sh(given_command(reason))
        self.assertTrue(code == 1 and "in use" in out and not os.path.exists(os.path.join(state, "closing")),
                        "%d: %s" % (code, out))
        self.assertEqual(hook_reason(review_spawn(lead)), "", "the other session's note lets the spawn go on")

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_row_written_while_the_close_works_is_not_lost(self):
        still_open = FIX.replace("| cancelled |", "| todo |")
        boards = [("02_tasks.md", RUN, 5), ("02_tasks-fix.md", still_open, 600)]
        state, ws, _ = real_ws("test-late", boards, ["F1", "R1"], [])
        board = os.path.join(ws, "02_tasks.md")
        late = RUN.replace("\n\n## Notes", "\n| R2 | added by an agent | todo |\n\n## Notes")
        before = once_at(board, lambda: write(board, late))
        close_with(state, "02_tasks.md", before)
        kept = second_boards(ws)
        self.assertTrue(before.ran and len(kept) == 1 and not os.path.exists(os.path.join(state, "closing")), kept)
        self.assertEqual(read(os.path.join(ws, kept[0])), late, "the board as it was written stays a board")
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        text = read(board)
        self.assertTrue("| R2 | added by an agent | todo |" in text and "| F2 | typo | fe | todo | 0 |" in text, text)
        self.assertFalse(stays(state, "F1"), out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_row_is_read_wherever_it_stands(self):
        old = (
            "# Old batch\n\n| ID | Task | Owner | Status | Rounds |\n|---|---|---|---|---|\n"
            "| N1 | parser | be | done | 0 |\n"
            "\nAdded after the gate:\n\n| N2 | gate fix | be | review | 1 |\n| N3 | lint | be | done | 0 |\n"
            "\n## Notes\n- 10:00 N1 done\n- 10:30 two more rows\n| N4 | flaky test | be | todo | 0 |\n"
            "| N5 | docs | be | done | 0 |\n"
            "- 10:40 the call returns\n             | Error::BadPath\n| a | b |\n"
        )
        self.assertEqual(row_counts(old), (3, 2))
        ids = ["R1", "N1", "N2", "N3", "N4", "N5"]
        state, ws, _ = real_ws("test-anywhere", [("02_tasks.md", RUN, 5), ("02_tasks-old.md", old, 900)], ids, [])
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        board = read(os.path.join(ws, "02_tasks.md"))
        self.check_rows(board, ["| N2 | gate fix | be | review | 1 |", "| N4 | flaky test | be | todo | 0 |"], "")
        self.assertEqual(row_counts(board), (0, 3), board)
        self.check_stays(state, [("N1", False), ("N2", True), ("N3", False), ("N4", True), ("N5", False),
                                 ("R1", True)], out)

        head = "| ID | Task | Status |\n|---|---|---|\n| B1 | a | done |\n"
        for n, (label, text, parts) in enumerate([
            ("a cut-off row with a cell missing", head + "\nLater:\n\n| B2 | todo |\n", ["| B2 | todo |", "repeat"]),
            ("a cut-off line with no ID", head + "\nLater:\n\n| see B2 | b | todo |\n",
             ["| see B2 | b | todo |", "repeat"]),
            ("no outer pipes", "# Batch\n\nID | Task | Status\n---|---|---\nB1 | a | done\nB2 | b | todo\n",
             ["open with `|`", "B2 | b | todo"]),
            ("prose only", "# Batch\n\nB1 login: done\nB2 export: still open\n", ["no task row", "B2 export"]),
        ]):
            with self.subTest(label=label):
                boards = [("02_tasks.md", RUN, 5), ("02_tasks-b.md", text, 900)]
                state, _, _ = real_ws("test-cut-%d" % n, boards, ["B1", "B2", "R1"], [])
                before = tree(state)
                code, out = close_cmd(state, "02_tasks.md")
                self.assertTrue(code == 1 and "nothing moved" in out and all(p in out for p in parts),
                                "%s: %d: %s" % (label, code, out))
                self.assertTrue("under `## Notes`" not in out and "without an ID column" not in out,
                                "%s: %s" % (label, out))
                self.assertEqual(tree(state), before, "%s: %s" % (label, out))
                state, _, _ = real_ws("test-cut-all-%d" % n, [("02_tasks.md", text, 900)], ["B1", "B2"], [])
                before = tree(state)
                code, out = close_cmd(state, "all")
                self.assertTrue(code == 1 and "nothing moved" in out and tree(state) == before,
                                "%s, alone: %d: %s" % (label, code, out))

        over = head + "\n## Notes\n- Needs your decision: the colour of B1\n"
        state, ws, _ = real_ws("test-emptied", [("02_tasks.md", over, 900)], ["B1"], [])
        code, out = close_cmd(state, "all")
        self.assertTrue(code == 0 and not stays(state, "B1"), out)
        board = read(os.path.join(ws, "02_tasks.md"))
        self.assertTrue("Needs your decision" in board and row_counts(board) == (0, 0), board)
        code, out = close_cmd(state, "all")
        self.assertTrue(code == 0 and "nothing to close" in out,
                        "a board the close left is no refusal: %d: %s" % (code, out))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_commit_after_done_ends_a_row_and_a_doubtful_status_is_named(self):
        head = "| ID | Task | Status |\n|---|---|---|\n"
        for status, finished in [
            ("done (3ba68cbe)", True),
            ("Done (master 7155676)", True),
            ("merged (team/fix-5 0a1b2c3d4e5f)", True),
            ("done (main 3ba68cbe)", True),
            ("done (develop 3ba68cbe)", True),
            ("done (trunk 3ba68cbe)", True),
            ("done (c2e75506, 7e27a318)", True),
            ("done (c2e75506, unpushed 7e27a318)", False),
            ("done (c2e75506, tests)", False),
            ("done (unpushed 3ba68cbe)", False),
            ("done (unmerged 3ba68cbe)", False),
            ("done (untested 3ba68cbe)", False),
            ("done (review 3ba68cbe)", False),
            ("done (local 3ba68cbe)", False),
            ("done (unverified 3ba68cbe)", False),
            ("done · review approved", False),
            ("cancelled (user)", False),
            ("done (gate)", False),
            ("done (master green 3ba68cbe)", False),
            ("done (pending 3ba68cbe)", False),
            ("merged unfinished: tests", False),
            ("done, push held for user", False),
            ("gate pending", False),
            ("split → T5a + T5b", False),
        ]:
            with self.subTest(status=status):
                counts = row_counts("%s| T1 | a | %s |\n" % (head, status))
                self.assertEqual(counts, (1, 0) if finished else (0, 1), status)
        _, open_rows, doubts = row_states(head + "| T1 | a | done (unpushed 3ba68cbe) |\n| T2 | b | todo |\n")
        self.assertTrue(open_rows == 1 and len(doubts) == 1 and "T1" in doubts[0] and "unpushed" in doubts[0], doubts)
        wordless = head + "| T1 | a | ✅ |\n| T2 | b | |\n| T3 | c | todo |\n| T4 | d | — |\n"
        finished, open_rows, doubts = row_states(wordless)
        self.assertEqual((finished, open_rows, len(doubts)), (0, 1, 3),
                         "a status without a word is open and named: %s" % doubts)
        self.assertTrue(doubts[0].startswith("T1 (") and "✅" in doubts[0] and doubts[1].startswith("T2 (")
                        and "empty" in doubts[1], doubts)

        hashed = head + "| T1 | a | done (3ba68cbe) |\n| T2 | b | cancelled |\n"
        state, _, _ = real_ws("test-hash", [("02_tasks.md", hashed, 900)], ["T1"], [])
        code, out = close_cmd(state, "all")
        self.assertTrue(code == 0 and "2 finished tasks" in out and not stays(state, "T1"), "%d: %s" % (code, out))
        _, entry = sh('"$AI_DEV_TEAM_TOOL" snippet archive-entry "%s"' % archive_of(state))
        self.assertIn("2 of 2 rows finished", entry)

        doubtful = ("| T1 | a | done · review approved |\n| T2 | b | cancelled (user) |\n"
                    "| T3 | c | split → T5a + T5b |\n| T4 | d | gate pending |\n")
        state, _, _ = real_ws("test-doubt", [("02_tasks.md", head + doubtful, 900)], ["T1"], [])
        before = tree(state)
        code, out = close_cmd(state, "all")
        self.assertTrue(code == 0 and tree(state) == before, "%d: %s" % (code, out))
        for part in ["T1", "done · review approved", "T2", "cancelled (user)", "T3", "split → t5a + t5b", "T4",
                     "gate pending", "`done`"]:
            self.assertIn(part, out, "each doubtful row is named with what to set, %s: %s" % (part, out))

        clean = tool_line("Bash", {"command": "$TEAM_BIN/rule-checks.sh end-clean /r --fix"})

        def report(sid, rows):
            _, tr, lead = batch_run(sid, rows)
            write(tr, skill_load() + clean)
            stop = with_(lead, {"hook_event_name": "Stop", "last_assistant_message": "\U0001F3C1 Done"})
            printed = guard.Out()
            guard.handle_bytes(jdump(stop).encode("utf-8"), printed)
            out = printed.text()
            return (json.loads(out).get("reason") or "") if out else ""

        asked = report("test-doubt-1",
                       "| T1 | a | done (3ba68cbe) | 0 |\n| T2 | b | done (master 7155676) | 1 |\n")
        self.assertIn("digest", asked)
        named = report("test-doubt-2", "| T1 | a | done · review approved | 0 |\n| T2 | b | cancelled (user) | 0 |\n"
                                       "| T3 | c | done | 0 |\n")
        for part in ["COST-22", "T1", "done · review approved", "T2", "cancelled (user)", "`done`"]:
            self.assertIn(part, named, "%s: %s" % (part, named))
        self.assertNotIn("T3", named)
        still = report("test-doubt-3", "| T1 | a | done · review approved | 0 |\n| T2 | b | in progress | 0 |\n")
        self.assertEqual(still, "", "an open row asks for nothing")

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_carried_note_keeps_no_finished_task_in_the_workspace(self):
        old = (BOARD + "| T7 | mail digest | blocked: needs user | 1 |\n| T8 | icons | done | 0 |\n"
               "| T9 | fonts | done | 0 |\n" + "| T10 | sizes, after T9 | todo | 0 |\n| T11 | index | done | 0 |\n"
               + "\n## Notes\n- 09:10 T7 waits: T8 moved the sender form\n")
        run = BOARD + "| N1 | search | in progress | 0 |\n\n## Notes\n- 11:00 N1 reuses the index of T11\n"
        boards = [("02_tasks-old.md", old, 600), ("02_tasks.md", run, 3)]
        state, ws, _ = real_ws("test-carried-note", boards, ["T7", "T8", "T9", "T10", "T11", "N1"], [])
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        board = read(os.path.join(ws, "02_tasks.md"))
        self.assertIn("- 09:10 T7 waits: T8 moved the sender form", board)
        self.assertFalse(stays(state, "T8"),
                         "a note carried over names it, no row and no line of the running board does: " + out)
        self.assertTrue(stays(state, "T9"), "a carried row names it: " + out)
        self.assertTrue(stays(state, "T11"), "the running board's own note names it: " + out)
        self.assertTrue(stays(state, "T7") and stays(state, "T10") and stays(state, "N1"), out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_row_written_right_before_the_turn_is_not_lost(self):
        still_open = FIX.replace("| cancelled |", "| todo |")
        boards = [("02_tasks.md", RUN, 5), ("02_tasks-fix.md", still_open, 600)]
        state, ws, _ = real_ws("test-turn", boards, ["F1", "R1"], [])
        board = os.path.join(ws, "02_tasks.md")
        row = "| R2 | added by an agent | todo |\n"
        # the step after the boards were read again and before the new board takes the place of the old one
        before = once_at(board, lambda: append(board, row))
        close_with(state, "02_tasks.md", before)
        kept = second_boards(ws)
        self.assertTrue(before.ran and len(kept) == 1, kept)
        self.assertTrue(read(os.path.join(ws, kept[0])).endswith(row), kept)
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        text = read(board)
        self.assertTrue(row in text and "| F2 | typo | fe | todo | 0 |" in text and not second_boards(ws), text)
        self.assertFalse(stays(state, "F1"), out)

        state, ws, _ = real_ws("test-turn-late", boards, ["F1", "R1"], [])
        old = os.path.join(ws, "02_tasks-fix.md")

        # a writer that opened the board before the turn and writes after it
        def late_writer(path):
            if path == old:
                append(os.path.join(state, "closing/before"), row)
            return True

        said = "\n".join(close_with(state, "02_tasks.md", late_writer))
        kept = second_boards(ws)
        self.assertTrue(len(kept) == 1 and kept[0].startswith("02_tasks-before-close_") and kept[0] in said,
                        "%s: %s" % (said, kept))
        self.assertIn(row, read(os.path.join(ws, kept[0])), said)
        self.assertFalse(any(row in text for text in archived(state).values()), "the late row is in no archive")
        code, out = close_cmd(state, "02_tasks.md")
        text = read(os.path.join(ws, "02_tasks.md"))
        self.assertTrue(code == 0 and row in text and not second_boards(ws),
                        "the same command puts the row on the board: " + out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_all_after_a_cut_close_of_an_old_board_closes_every_board(self):
        over = RUN.replace("in progress", "done")
        boards = [("02_tasks.md", over, 5), ("02_tasks-fix.md", FIX, 600)]
        state, ws, _ = real_ws("test-then-all", boards, ["F1", "R1"], ["01_spec.md"])
        board = os.path.join(ws, "02_tasks.md")
        with self.assertRaises(Refused):
            close_with(state, "02_tasks.md", cut_after(board))
        self.assertTrue(os.path.exists(os.path.join(state, "closing")))
        code, out = close_cmd(state, "all")
        self.assertEqual(code, 0, out)
        self.assertTrue(not stays(state, "F1") and not stays(state, "R1")
                        and not os.path.exists(os.path.join(ws, "01_spec.md")), out)
        self.assertEqual(row_counts(read(board)), (0, 0), out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_lone_board_under_another_name_becomes_the_board(self):
        state, ws, _ = real_ws("test-lone", [("02_tasks-web.md", RUN, 45)], ["R1"], ["01_spec.md"])
        stray = 'cd "%s" && %s' % (os.path.dirname(state), rule_checks("stray-team-files"))
        code, out = sh(stray)
        self.assertTrue(code == 1 and "02_tasks-web.md" in out and "--close" in out, out)
        before = len(tree(ws))
        code, out = close_cmd(state, "")
        self.assertEqual(code, 0, out)
        self.assertEqual(read(os.path.join(ws, "02_tasks.md")), RUN, out)
        self.assertTrue(not os.path.exists(os.path.join(ws, "02_tasks-web.md")) and len(tree(ws)) == before
                        and not os.path.exists(os.path.join(state, "closing")), out)
        self.assertNotIn("02_tasks", sh(stray)[1], "nothing is left to close")

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_row_that_takes_a_new_id_changes_nothing_else(self):
        old = (BOARD + "| 3 | fix 3 of the 12 warnings | todo | 0 |\n| 3 | the same number again | blocked | 3 |\n"
               "| 4 | x | done | 0 |\n\n## Notes\n- 09:00 3 of 5 checks pass for task 3\n")
        run = BOARD + "| 3 | search | in progress | 0 |\n"
        boards = [("02_tasks-old.md", old, 600), ("02_tasks.md", run, 3)]
        state, ws, _ = real_ws("test-new-id", boards, [], [])
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        board = read(os.path.join(ws, "02_tasks.md"))

        def id_of(rest):
            found = next((x for x in board.split("\n") if x.endswith(rest)), None)
            self.assertIsNotNone(found, "%s: %s" % (rest, board))
            while found.startswith("| "):
                found = found[2:]
            return found[:-len(rest)]

        first = id_of(" | fix 3 of the 12 warnings | todo | 0 |")
        second = id_of(" | the same number again | blocked | 3 |")
        self.assertTrue(first != "3" and second != "3" and first != second, "%s, %s: %s" % (first, second, board))
        self.assertTrue("- 09:00 3 of 5 checks pass for task 3\n" in board
                        and "| 3 | search | in progress | 0 |" in board, board)
        self.assertTrue("is now " + first in out and "is now " + second in out, out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_row_that_fits_no_table_is_printed_never_dropped(self):
        head = "| ID | Task | Status |\n|---|---|---|\n"
        wide = "| ID | Task | Owner | Status | Rounds |\n|---|---|---|---|---|\n| W1 | parser | be | done | 0 |\n"
        old = ("# Old\n\n" + wide + "\nSecond wave:\n\n" + head
               + "| A1 | a | done |\nA2 | lost its pipe | todo |\n| A3 | c | done |\nNote | see above\n"
               "\n## Notes\n- 10:00 one more of the first wave\n| W2 | lexer | be | todo | 0 |\n"
               "- 10:40 the call returns\n             | Error::BadPath\n| a | b |\n"
               "| name | value | more | cells |\n")
        self.assertEqual(row_counts(old), (3, 2), "a row of an earlier table and one without its first pipe")
        ids = ["R1", "W1", "W2", "A1", "A2", "A3"]
        state, ws, _ = real_ws("test-misfit", [("02_tasks.md", RUN, 5), ("02_tasks-old.md", old, 900)], ids, [])
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        board = read(os.path.join(ws, "02_tasks.md"))
        self.check_rows(board, ["\nA2 | lost its pipe | todo |\n", "\n| W2 | lexer | be | todo | 0 |\n"], "")
        self.assertEqual(row_counts(board), (0, 3), board)
        self.check_stays(state, [("W1", False), ("W2", True), ("A1", False), ("A2", True), ("A3", False),
                                 ("R1", True)], out)

        for n, (label, notes, part) in enumerate([
            ("an unescaped pipe", "| A2 | fix a|b switch | todo |\n", "| A2 | fix a|b switch | todo |"),
            ("an ID without a digit", "| FU-PIPE | fix a|b switch | todo |\n", "FU-PIPE"),
            ("a row without its first pipe", "| A9 | x | done |\nA2 | fix a|b | todo\n", "A2 | fix a|b | todo"),
            ("two IDs in a table of tasks", "| ID | Task | Status |\n|---|---|---|\n| A2, A3 | pair | todo |\n",
             "A2, A3"),
        ]):
            with self.subTest(label=label):
                text = "%s| A1 | a | done |\n\n## Notes\n- 10:00 added\n%s" % (head, notes)
                boards = [("02_tasks.md", RUN, 5), ("02_tasks-b.md", text, 900)]
                state, _, _ = real_ws("test-misfit-%d" % n, boards, ["A1", "A2", "R1"], [])
                before = tree(state)
                code, out = close_cmd(state, "02_tasks.md")
                self.assertTrue(code == 1 and "nothing moved" in out and part in out,
                                "%s: %d: %s" % (label, code, out))
                self.assertEqual(tree(state), before, "%s: %s" % (label, out))
        fixed = head + "| A1 | a | done |\n\n## Notes\n- 10:00 added\n| A2 | fix a\\|b switch | todo |\n"
        boards = [("02_tasks.md", RUN, 5), ("02_tasks-b.md", fixed, 900)]
        state, ws, _ = real_ws("test-misfit-fixed", boards, ["A1", "A2", "R1"], [])
        code, out = close_cmd(state, "02_tasks.md")
        board = read(os.path.join(ws, "02_tasks.md"))
        self.assertTrue(code == 0 and "| A2 | fix a\\|b switch | todo |" in board and stays(state, "A2"),
                        "%s: %s" % (out, board))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_the_last_resume_and_hand_off_of_a_closed_board_go_on_with_its_open_rows(self):
        old = (BOARD + "| T7 | mail digest | blocked: needs user | 1 |\n| T8 | icons | done | 0 |\n\n## Notes\n"
               "- resume: first plan, T7 after T8\n- eta: ~10:00\n- presence: lead at 09:00\n"
               "- 09:30 hand-off: the tag is held for the user\n  the user pushes it\n"
               "- resume: next is T7, it waits for the sender address\n  ask again on Monday\n- 09:40 T8 done\n")
        quiet = (BOARD + "| Q1 | fonts | done | 0 |\n\n## Notes\n- resume: all of it is done\n"
                 "- hand-off: nothing is left\n")
        boards = [("02_tasks-old.md", old, 600), ("02_tasks-quiet.md", quiet, 700), ("02_tasks.md", RUN, 3)]
        state, ws, _ = real_ws("test-resume", boards, ["T7", "T8", "R1"], [])
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        board = read(os.path.join(ws, "02_tasks.md"))
        self.check_rows(board, [
            "- from 02_tasks-old.md, resume: next is T7, it waits for the sender address\n  ask again on Monday\n",
            "- from 02_tasks-old.md, 09:30 hand-off: the tag is held for the user\n  the user pushes it\n",
        ], "")
        for gone in ["first plan", "eta:", "presence:", "all of it is done", "nothing is left", "09:40"]:
            self.assertNotIn(gone, board)
        for note in ["resume: all of it is done", "hand-off: nothing is left"]:
            self.assertTrue(any("02_tasks-quiet.md" in x and note in x for x in out.split("\n")),
                            "a dropped one is printed, %s: %s" % (note, out))
        self.assertEqual(row_counts(board), (0, 2), board)
        code, out = sh(rule_checks('compact-board "%s"' % ws))
        after = read(os.path.join(ws, "02_tasks.md"))
        self.assertTrue(code == 0 and "- from 02_tasks-old.md, resume:" in after
                        and "hand-off: the tag is held" in after, "%s: %s" % (out, after))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_review_file_without_a_number_goes_with_its_task(self):
        boards = [("02_tasks.md", RUN, 5), ("02_tasks-fix.md", FIX, 600)]
        files = ["review_F1.md", "review_F1-r2.md", "qc_F2.md", "review_R1.md", "review_F10.md", "review_final.md",
                 "notes_F1.md"]
        state, ws, _ = real_ws("test-review-name", boards, ["F1", "R1"], files)
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        left, old = tree(ws), archived(state)
        for file, closes in zip(files, [True, True, True, False, False, False, False]):
            with self.subTest(file=file):
                self.assertEqual((file in old, file in left), (closes, not closes), "%s: %s" % (file, out))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_the_file_of_a_verifier_group_goes_with_its_task(self):
        boards = [("02_tasks.md", RUN.replace("\n\n##", "\n| F1-web | x | todo |\n\n##"), 5), ("02_tasks-fix.md", FIX, 600)]
        files = ["05_verify_F1-api.md", "05_verify_F1-web.md", "05_verify_F10-api.md", "05_verify_R1-api.md",
                 "05_sign-off.md", "05_review_F1-api.md"]
        state, ws, _ = real_ws("test-verify-name", boards, ["F1", "R1"], files)
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        left, old = tree(ws), archived(state)
        for file, closes in zip(files, [True, False, False, False, False, False]):
            with self.subTest(file=file):
                self.assertEqual((file in old, file in left), (closes, not closes), "%s: %s" % (file, out))


if __name__ == "__main__":
    unittest.main()
