"""Closing a board: lines no table holds, rows a later writer takes away, and what a close prints."""
import json
import os
import unittest

from guard_support import (
    BOARD, CARRIED, FIX, LATE, RUN, Refused, GuardCase, archived, batch_run, close_cmd, close_with, guard,
    hook_reason, jdump, noted_board, paste_sections, read, real_ws, rename_over, review_spawn, row_states,
    rule_checks, scratch, second_boards, sh, skill_load, stays, tool_line, tree, with_, write,
)

LANDED = "\n\n## Notes"


def prune_now(state):
    return "AI_DEV_TEAM_ARCHIVE_SETTLE_MIN=0 " + rule_checks('prune-archives "%s"' % state)


def archive_of(state):
    return next(os.path.join(state, n) for n in os.listdir(state) if "workspace_" in n)


def renaming_past(board, stale, after):
    """A `before` for close_with that renames `stale` over the board ahead of the change after the one to `after`."""
    seen = {"passed": False, "wrote": False}

    def before(path):
        if seen["passed"] and not seen["wrote"]:
            seen["wrote"] = True
            rename_over(board, stale)
        seen["passed"] = seen["passed"] or path == after
        return True

    before.seen = seen
    return before


def stop_at(target):
    """A `before` for close_with that stops the run at the change to `target` and every one after it."""
    stopped = [False]

    def before(path):
        stopped[0] = stopped[0] or path == target
        return not stopped[0]

    return before


class CloseLineTests(GuardCase):
    def test_the_digest_line_of_an_archive_names_its_open_rows(self):
        folder = os.path.join(scratch(), "workspace_20240102-0304")
        rows = "".join("| T%d | x | %s | 0 |\n" % (n, "done" if n % 4 == 0 else "todo") for n in range(1, 17))
        write(os.path.join(folder, "02_tasks.md"),
              BOARD + "| T0 | a | done | 0 |\n| H1 | b | blocked: needs user | 0 |\n")
        write(os.path.join(folder, "02_tasks-more.md"), BOARD + rows)
        code, entry = sh('"$AI_DEV_TEAM_TOOL" snippet archive-entry "%s"' % folder)
        self.assertEqual(code, 0, entry)
        self.assertEqual(len(entry.rstrip("\n").split("\n")), 1, entry)
        self.assertIn("5 of 18 rows finished, open: T1, T2, T3, T5, T6, T7, T9, T10, T11, T13, T14, T15 and 1 more",
                      entry)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_board_renamed_into_place_at_the_turn_stays_as_a_board(self):
        still_open = FIX.replace("| cancelled |", "| todo |")
        boards = [("02_tasks.md", RUN, 5), ("02_tasks-fix.md", still_open, 600)]
        late = RUN.replace(LANDED, "\n%s\n\n## Notes" % LATE).replace("in progress", "done")
        state, ws, lead = real_ws("test-swap", boards, ["F1", "R1"], [])
        board = os.path.join(ws, "02_tasks.md")
        wrote = []

        def before(path):
            if path == board and not wrote:
                wrote.append(True)
                rename_over(board, late)
            return True

        said = close_with(state, "02_tasks.md", before)
        kept = second_boards(ws)
        self.assertTrue(wrote and len(kept) == 1 and kept[0].startswith("02_tasks-before-close_"),
                        "%s: %s" % (said, kept))
        self.assertEqual(read(os.path.join(ws, kept[0])), late, "the board as the writer left it")
        self.assertTrue(any(kept[0] in x and "last argument" in x for x in said), said)
        self.assertTrue(CARRIED in read(board) and not os.path.exists(os.path.join(state, "closing")))
        reason = hook_reason(review_spawn(lead))
        self.assertTrue(kept[0] in reason and "--close" in reason, reason)
        code, out = close_cmd(state, "02_tasks.md")
        self.assertEqual(code, 0, out)
        text = read(board)
        self.assertTrue(LATE in text and CARRIED in text and not second_boards(ws), "%s: %s" % (out, text))
        self.assertTrue(any("R1" in x and "| R1 | sync | done |" in x for x in out.split("\n")),
                        "a row written otherwise is printed: " + out)
        self.assertNotIn("already on", out)
        self.assertTrue(stays(state, "R1") and not stays(state, "F1"), out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_an_older_board_written_back_after_the_turn_stops_the_close_and_the_prune(self):
        still_open = FIX.replace("| cancelled |", "| todo |")
        boards = [("02_tasks.md", RUN, 5), ("02_tasks-fix.md", still_open, 600)]
        stale = RUN.replace(LANDED, "\n%s\n\n## Notes" % LATE)
        for n, after in enumerate(["02_tasks.md", "02_tasks-fix.md"]):
            with self.subTest(after=after):
                state, ws, lead = real_ws("test-stale-%d" % n, boards, ["F1", "R1"], [])
                board = os.path.join(ws, "02_tasks.md")
                before = renaming_past(board, stale, os.path.join(ws, after))
                with self.assertRaises(Refused, msg="the close goes no further") as got:
                    close_with(state, "02_tasks.md", before)
                why = got.exception.why
                self.assertTrue(before.seen["wrote"] and CARRIED in why
                                and os.path.exists(os.path.join(state, "closing")), "after %s: %s" % (after, why))
                self.assertFalse(archived(state), "after %s: no archive holds the only copy of a row" % after)
                self.assertIn("closing", hook_reason(review_spawn(lead)), "after " + after)
                code, out = close_cmd(state, "")
                self.assertTrue(code == 1 and CARRIED in out and "prune-archives: " not in out,
                                "after %s: %d: %s" % (after, code, out))
                paste_sections(board, out)
                code, out = close_cmd(state, "")
                self.assertEqual(code, 0, "after %s: %s" % (after, out))
                text = read(board)
                self.assertTrue(LATE in text and CARRIED in text
                                and not os.path.exists(os.path.join(state, "closing")), "after %s: %s" % (after, text))
                self.assertTrue(not stays(state, "F1") and stays(state, "R1") and not second_boards(ws),
                                "after %s: %s" % (after, out))

        state, ws, _ = real_ws("test-stale-closed", boards, ["F1", "R1"], [])
        board = os.path.join(ws, "02_tasks.md")
        self.assertEqual(close_cmd(state, "02_tasks.md")[0], 0)
        rename_over(board, stale)
        prune = prune_now(state)
        code, out = sh(prune)
        self.assertTrue(code == 1 and "COST-22 kept" in out and CARRIED in out, "%d: %s" % (code, out))
        self.assertTrue("02_tasks-fix.md" in archived(state) and "1 archives, 1 left" in out, out)
        paste_sections(board, out)
        code, out = sh(prune)
        self.assertTrue(code == 0 and not archived(state) and "1 archives, 0 left" in out, "%d: %s" % (code, out))
        text = read(board)
        self.assertTrue(LATE in text and CARRIED in text, text)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_line_that_reads_as_a_task_is_never_dropped_in_silence(self):
        table = "| ID | Task | Owner | Status | Rounds |\n|---|---|---|---|---|\n| T1 | parser | be | done | 0 |\n"

        def below(notes):
            return "# Old\n\n%s\n## Notes\n- 10:00 T1 done\n%s" % (table, notes)

        for n, (label, text, part) in enumerate([
            ("no first pipe, after a note", below("T5 | fix it | be | todo | 0 |\n"), "T5 | fix it"),
            ("no first pipe, after a blank line", below("\nT5 | fix it | be | todo | 0 |\n"), "T5 | fix it"),
            ("no first pipe, outside the notes", "# Old\n\n%s\nT5 | fix it | be | todo | 0 |\n" % table,
             "T5 | fix it"),
            ("the task in the ID cell", below("| T5: fix it | be | todo | 0 |\n"), "T5: fix it"),
            ("the task in the ID cell, in bold", below("| **T5** fix it | be | todo |\n"), "**T5** fix it"),
            ("notes above the table",
             "# Old\n\n## Notes\n- 10:00 T1 done\n| T5 | fix it | be | todo | 0 |\n\n## Tasks\n" + table,
             "T5 | fix it"),
            ("quoted", below("> | T5 | fix it | be | todo | 0 |\n"), "> | T5"),
            ("an empty first cell", below("| | T5 | fix it | be | todo | 0 |\n"), "| | T5"),
            ("no digit, split", below("| FU-PIPE | fix a|b switch | be | split → T9 | 0 |\n"), "FU-PIPE"),
            ("no digit, no status", below("| docs | fix a|b switch | be | | 0 |\n"), "| docs |"),
            ("capitals, no first pipe", below("CI-COMMIT | fix | be | todo |\n"), "CI-COMMIT | fix"),
            ("capitals, quoted", below("> | CI-COMMIT | fix | be | todo |\n"), "> | CI-COMMIT"),
            ("capitals, a list item", below("- CI-COMMIT | fix | be | todo |\n"), "- CI-COMMIT"),
            ("capitals, the task in the ID cell", below("| CI-COMMIT: fix | be | todo |\n"), "CI-COMMIT: fix"),
            ("capitals in bold, the task in the ID cell", below("| **CI-COMMIT** fix | be | todo |\n"),
             "**CI-COMMIT** fix"),
            ("over under one table and open under another",
             "# Old\n\n| ID | Task | Owner | Status | Review |\n|---|---|---|---|---|\n| T1 | a | be | done | done |\n"
             "\n| ID | Task | Owner | Review | Status |\n|---|---|---|---|---|\n| T2 | b | be | done | done |\n"
             "\n## Notes\n- 10:00 one more\n| T3 | c | be | todo | done |\n",
             "| T3 | c | be | todo | done |"),
            ("a table of its own without an ID column",
             below("| Task | Owner | State |\n|---|---|---|\n| T5 fix it | be | todo |\n"), "T5 fix it"),
        ]):
            with self.subTest(label=label):
                boards = [("02_tasks.md", RUN, 5), ("02_tasks-old.md", text, 900)]
                state, _, _ = real_ws("test-net-%d" % n, boards, ["T1", "R1"], [])
                before = tree(state)
                code, out = close_cmd(state, "02_tasks.md")
                self.assertTrue(code == 1 and "nothing moved" in out and part in out,
                                "%s: %d: %s" % (label, code, out))
                self.assertEqual(tree(state), before, "%s: %s" % (label, out))
        pasted = (
            "- 10:40 the call returns\n             | Error::BadPath\n| a | b |\n| name | value | more | cells |\n"
            "cat log | grep E0308 | wc -l\n12 | let x = a | b;\n"
            "| Finding | What | Count |\n|---|---|---|\n| F1 | fix the crash | 3 |\n\n| Task | State |\n|---|---|\n"
            "| T1 parser | review |\n"
        )
        boards = [("02_tasks.md", RUN, 5), ("02_tasks-old.md", below(pasted), 900)]
        state, _, _ = real_ws("test-net-pasted", boards, ["T1", "R1"], [])
        code, out = close_cmd(state, "02_tasks.md")
        self.assertTrue(code == 0 and not stays(state, "T1"), "pasted text without a task is no refusal: " + out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_close_changes_no_reading_of_the_running_boards_rows(self):
        rule = "|%s\n" % ("---|" * 10)
        run_table = "| ID | Task | Goal | Files | Size | After | Model | Status | Rounds | Tests |\n" + rule
        old_table = "| ID | Task | Goal | Files | Size | After | Model | Effort | Status | Rounds |\n" + rule
        turned = "| Status | ID | Task | Goal | Files | Size | After | Model | Rounds | Tests |\n" + rule

        def row(id_):
            return "| %s | a | b | c | S | - | opus | done | 0 | 0 |\n" % id_

        old = ("# Old\n\n%s| V1 | a | b | c | S | - | opus | high | todo | 0 |\n"
               "| V2 | a | b | c | S | - | opus | high | done | 0 |\n" % old_table)
        more = old.replace("| V", "| W")
        run_row = "| R1 | a | b | c | S | - | opus | in progress | 0 | 0 |\n"
        flipped = "| in progress | R1 | a | b | c | S | - | opus | 0 | 0 |\n"
        usual = "# Run\n\n%s%s\n## Notes\n- 11:00 R1 started\n" % (run_table, run_row)
        for n, (label, run, late, before_notes) in enumerate([
            ("below the notes", usual, row("FX9"), False),
            ("before the notes", usual, row("FX9"), True),
            ("no notes", "# Run\n\nOur rows:\n\n%s%s" % (run_table, run_row), row("FX9"), False),
            ("under a heading", "# Run\n\n## Tasks\n\n%s%s\n## Notes\n" % (run_table, run_row), row("FX9"), False),
            ("the status first", "# Run\n\n%s%s\n## Notes\n- 11:00 R1 started\n" % (turned, flipped),
             "| done | FX9 | a | b | c | S | - | opus | 0 | 0 |\n", False),
        ]):
            with self.subTest(label=label):
                boards = [("02_tasks.md", run, 5), ("02_tasks-old.md", old, 900)]
                state, ws, _ = real_ws("test-reading-%d" % n, boards, ["FX9", "V2", "R1"], [])
                board = os.path.join(ws, "02_tasks.md")

                def add(text):
                    if before_notes:
                        return text.replace("## Notes", "%s\n## Notes" % late)
                    return text + late

                code, out = close_cmd(state, "02_tasks.md")
                self.assertEqual(code, 0, "%s: %s" % (label, out))
                self.assertEqual(row_states(add(run)), (1, 1, []), label)
                text = add(read(board))
                self.assertEqual(row_states(text), (1, 2, []), "%s: the row is read as before the close: %s"
                                 % (label, text))
                write(board, text)
                write(os.path.join(ws, "02_tasks-more.md"), more)
                code, out = close_cmd(state, "02_tasks.md")
                text = read(board)
                self.assertEqual((code, row_states(text)), (0, (1, 3, [])), "%s, a second close: %s: %s"
                                 % (label, out, text))
                code, out = close_cmd(state, "all")
                self.assertTrue(code == 0 and not stays(state, "FX9"), "%s: %s" % (label, out))
                self.assertEqual(row_states(read(board)), (0, 3, []), "%s: %s" % (label, out))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_line_that_is_surely_an_open_task_is_refused_and_a_doubtful_one_printed(self):
        def close_beside_run(sid, text):
            boards = [("02_tasks.md", RUN, 5), ("02_tasks-old.md", text, 900)]
            state, _, _ = real_ws(sid, boards, ["T1", "R1"], [])
            before = tree(state)
            code, out = close_cmd(state, "02_tasks.md")
            return code, out, tree(state) == before

        for n, line in enumerate([
            "T5 fix the door | todo",
            "| #5 | fix the door | be | todo | 0 |",
            "| 🔧 T5 | fix the door | be | todo | 0 |",
            "- [ ] T5 fix the door",
            "### T5 | fix the door | todo",
            "｜ T5 ｜ fix the door ｜ todo ｜",
        ]):
            with self.subTest(line=line):
                code, out, unmoved = close_beside_run("test-sure-line-%d" % n, noted_board(line + "\n"))
                self.assertTrue(code == 1 and "nothing moved" in out and line in out and unmoved,
                                "%s: %d: %s" % (line, code, out))
        for n, (line, shown) in enumerate([
            ("<!-- | T5 | fix the door | be | todo | 0 | -->", "T5"),
            ("<!--\nT5 | fix the door | be | todo | 0\n-->", "T5 |"),
            ("docs | fix the door | be | todo | 0 |", "docs |"),
            ("| Part | Work | State |\n|---|---|---|\n| docs | fix the door | todo |", "| docs |"),
            ("| Part | Work | State |\n|---|---|---|\n| T5 | fix the door after T1 | todo |", "| T5 |"),
            ("the hinges, see the plan | todo", "the hinges"),
            ("- [ ] call the printer about the door", "call the printer"),
            ("- 10:40 T5 the door | todo", "T5 the door"),
            ("### T5 fix the door (todo)", "### T5"),
            ("1. [ ] T5 fix the door", "1. [ ] T5"),
            ("2) fix the door: todo", "2) fix"),
            ("[ ] T5 fix the door", "[ ] T5"),
            ("- [~] T5 fix the door, in progress", "- [~] T5"),
            ("- T5 fix the door: todo", "- T5 fix"),
            ("- **T5** [todo] fix the door", "- **T5**"),
            ("T5 fix the door in progress", "T5 fix"),
            ("- 10:40 T5 the door: todo", "T5 the door"),
        ]):
            with self.subTest(line=line):
                code, out, _ = close_beside_run("test-doubt-line-%d" % n, noted_board(line + "\n"))
                named = any("02_tasks-old.md line" in x and shown in x for x in out.split("\n"))
                self.assertTrue(code == 0 and named, "%s: %d: %s" % (line, code, out))
        quiet = (
            "- [x] T5 shipped\nT1 | done\ncat log | grep E0308 | wc -l\n- 10:41 T1 gate | green\n"
            "- 10:42 T1-r2: review\n- 10:43 T7 review: two findings\n1. [x] T5: todo list shipped\n"
            "### T5 the door (done)\n- T1: todo\n"
            "the statuses are: todo, done\n[1] see the plan\n"
            "(2) X-1 review, commit abc → review_X-1.md\n(4) QC (sonnet) with qa/flows.md\n"
            "X-2 checked (review by opus) → qc/X-2.md\n"
        )
        code, out, _ = close_beside_run("test-quiet-line", noted_board(quiet))
        self.assertTrue(code == 0 and "02_tasks-old.md line" not in out,
                        "finished work and pasted output are not named: " + out)

        long = "- T5 fix the door: todo. %s\n" % ("é" * 300)
        text = noted_board(long).replace("| T1 | parser | be | done",
                                         "| R1 | mail | be | todo | 0 |\n| T1 | parser | be | done")
        code, out, _ = close_beside_run("test-long-line", text)
        doubtful, renamed = out.find("- T5 fix the door"), out.find("R1 of 02_tasks-old.md is now")
        self.assertTrue(code == 0 and 0 <= doubtful < renamed,
                        "what the leader must act on stands last: %d: %s" % (code, out))
        self.assertTrue("éé…" in out and "é" * 160 not in out, "a long line is cut: " + out)

        still = noted_board("- [ ] T6 waits for the key\n").replace(
            LANDED, "\n| T6 | door | be | todo | 0 |\n\n## Notes")
        code, out, _ = close_beside_run("test-carried-line", still)
        self.assertTrue(code == 0 and "02_tasks-old.md line" not in out, "a note that goes on is not named: " + out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_line_a_close_leaves_out_is_printed_by_the_run_that_ends_it(self):
        old = noted_board("docs | fix the door | be | todo | 0 |\n")
        boards = [("02_tasks.md", RUN, 5), ("02_tasks-old.md", old, 900)]
        state, ws, _ = real_ws("test-left-out", boards, ["T1", "R1"], [])
        with self.assertRaises(Refused):
            close_with(state, "02_tasks.md", stop_at(os.path.join(ws, "02_tasks-old.md")))
        self.assertTrue(os.path.exists(os.path.join(state, "closing")))
        code, out = close_cmd(state, "")
        self.assertTrue(code == 0 and "docs | fix the door" in out, "%d: %s" % (code, out))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_what_an_older_board_took_off_is_printed_whole(self):
        old = (BOARD + "| T1 | mail digest | blocked: needs user | 1 |\n| T8 | icons | done | 0 |\n\n## Notes\n"
               "- 09:10 T1 waits for the sender address\n  the user knows it\n- held for user: the tag\n"
               "- 09:20 T8 done\n")
        run = BOARD + "| T1 | search | in progress | 0 |\n\n## Notes\n- 11:00 T1 started\n"
        boards = [("02_tasks-old.md", old, 600), ("02_tasks.md", run, 3)]
        state, ws, _ = real_ws("test-took-off", boards, ["T1", "T8"], [])
        board = os.path.join(ws, "02_tasks.md")
        self.assertEqual(close_cmd(state, "02_tasks.md")[0], 0)
        closed = read(board)
        self.assertIn("| T9 | mail digest |", closed)
        prune = prune_now(state)

        rename_over(board, run)
        code, out = sh(prune)
        self.assertTrue(code == 1 and "COST-22 kept" in out, "%d: %s" % (code, out))
        for part in [
            "| T9 | mail digest | blocked: needs user | 1 |",
            "- T9 was T1 on 02_tasks-old.md",
            "- 09:10 T1 waits for the sender address\n  the user knows it\n",
            "- held for user: the tag",
            "`dropped`",
        ]:
            self.assertIn(part, out, "%s: %s" % (part, out))
        self.assertTrue("| T1 | mail digest" not in out and "11:00" not in out and "09:20" not in out, out)
        paste_sections(board, out)
        code, out = sh(prune)
        self.assertTrue(code == 0 and not archived(state), "%d: %s" % (code, out))

        state, ws, _ = real_ws("test-took-id", boards, ["T1", "T8"], [])
        self.assertEqual(close_cmd(state, "02_tasks.md")[0], 0)
        rename_over(os.path.join(ws, "02_tasks.md"),
                    run.replace(LANDED, "\n| T9 | another new task | todo | 0 |\n\n## Notes"))
        code, out = sh(prune_now(state))
        self.assertTrue(code == 1 and "mail digest" in out,
                        "another task took the new ID on the older board: %d: %s" % (code, out))

        done = old.replace("| blocked: needs user |", "| done |")
        boards_done = [("02_tasks-old.md", done, 600), ("02_tasks.md", run, 3)]
        state, ws, _ = real_ws("test-took-note", boards_done, ["T1", "T8"], [])
        prune = prune_now(state)
        self.assertEqual(close_cmd(state, "02_tasks.md")[0], 0)
        rename_over(os.path.join(ws, "02_tasks.md"), run)
        code, out = sh(prune)
        self.assertTrue(code == 0 and "- held for user: the tag" in out and not archived(state),
                        "a note alone keeps nothing: %d: %s" % (code, out))

        state, ws, _ = real_ws("test-took-early", boards_done, ["T1", "T8"], [])
        board = os.path.join(ws, "02_tasks.md")
        before = renaming_past(board, run, board)
        with self.assertRaises(Refused, msg="the note is held for the user") as got:
            close_with(state, "02_tasks.md", before)
        why = got.exception.why
        self.assertTrue(before.seen["wrote"] and "- held for user: the tag" in why
                        and os.path.exists(os.path.join(state, "closing")), why)
        write(board, run + "- the tag is v2, the user said\n")
        code, out = close_cmd(state, "")
        self.assertTrue(code == 1 and "answered or reworded" in out and "add these rows" not in out,
                        "how to settle a note: %d: %s" % (code, out))
        write(os.path.join(ws, "02_tasks-log.md"), "- held for user: the tag\n")
        code, out = close_cmd(state, "")
        self.assertEqual(code, 0, out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_renamed_row_is_found_missing_without_the_board_the_close_made(self):
        old = BOARD + "| T5 | mail digest | todo | 0 |\n| T8 | icons | done | 0 |\n"
        run = BOARD + "| T5 | search | in progress | 0 |\n\n## Notes\n- 11:00 T5 started\n"
        boards = [("02_tasks-old.md", old, 600), ("02_tasks.md", run, 3)]
        for n, which in enumerate(["02_tasks.md", "all"]):
            with self.subTest(which=which):
                state, ws, _ = real_ws("test-no-kept-%d" % n, boards, ["T8"], [])
                board = os.path.join(ws, "02_tasks.md")
                self.assertEqual(close_cmd(state, which)[0], 0)
                os.remove(os.path.join(archive_of(state), "board-at-close.md"))
                closed = read(board)
                # under `all` the board that is read last gives way
                lost = "mail digest" if n == 0 else "search"
                self.assertIn("| T9 | %s |" % lost, closed, "%s: %s" % (which, closed))
                prune = prune_now(state)
                rename_over(board, run if n == 0 else old)
                code, out = sh(prune)
                self.assertTrue(code == 1 and "COST-22 kept" in out and lost in out, "%s: %d: %s" % (which, code, out))
                self.assertTrue(archived(state), "%s: %s" % (which, out))
                rename_over(board, closed.replace(lost, "another wording"))
                code, out = sh(prune)
                self.assertTrue(code == 0 and not archived(state),
                                "%s, reworded under its new ID: %d: %s" % (which, code, out))

        state, ws, _ = real_ws("test-no-kept-cut", boards, ["T8"], [])
        board = os.path.join(ws, "02_tasks.md")
        gone = os.path.join(ws, "02_tasks-old.md")
        with self.assertRaises(Refused):
            close_with(state, "02_tasks.md", stop_at(gone))
        self.assertTrue(os.path.exists(gone))
        os.remove(os.path.join(state, "closing/board-at-close.md"))
        os.remove(gone)
        rename_over(board, run)
        code, out = close_cmd(state, "")
        self.assertTrue(code == 1 and "mail digest" in out and os.path.exists(os.path.join(state, "closing")),
                        "%d: %s" % (code, out))
        paste_sections(board, out)
        code, out = close_cmd(state, "")
        self.assertTrue(code == 0 and not os.path.exists(os.path.join(state, "closing")), "%d: %s" % (code, out))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_an_archive_whose_check_fails_is_kept(self):
        state, ws, _ = real_ws("test-no-check", [("02_tasks.md", RUN, 5), ("02_tasks-fix.md", FIX, 600)],
                               ["F1", "R1"], [])
        self.assertEqual(close_cmd(state, "02_tasks.md")[0], 0)
        broken = os.path.join(state, "broken-tool")
        write(broken, '#!/bin/sh\n[ "$2" = lost-rows ] && exit 101\nexec "$REAL" "$@"\n')
        os.chmod(broken, 0o755)
        prune = prune_now(state)
        for tool in [broken, os.path.join(state, "no-tool")]:
            with self.subTest(tool=tool):
                code, out = sh('REAL="$AI_DEV_TEAM_TOOL" AI_DEV_TEAM_TOOL="%s" %s' % (tool, prune))
                self.assertTrue(code == 1 and "COST-22 kept" in out and "could not be checked" in out,
                                "%s: %d: %s" % (tool, code, out))
                self.assertTrue(archived(state) and "1 archives, 1 left" in out, "%s: %s" % (tool, out))
        code, out = sh(prune)
        self.assertTrue(code == 0 and not archived(state), "%d: %s" % (code, out))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_an_ordinary_edit_of_a_carried_row_raises_no_alarm(self):
        old = (BOARD + "| T5 | mail digest | todo | 0 |\n| T6 | sender form | todo | 0 |\n"
               "| T8 | icons | done | 0 |\n")
        run = BOARD + "| T5 | search | in progress | 0 |\n\n## Notes\n- 11:00 T5 started\n"
        boards = [("02_tasks-old.md", old, 600), ("02_tasks.md", run, 3)]
        for n, (label, found, to, kept) in enumerate([
            ("the text of the renamed row", "| T9 | mail digest | todo |",
             "| T9 | mail digest, weekly | in progress |", False),
            ("another ID for the same task", "| T6 | sender form |", "| T16 | sender form |", False),
            ("split in two", "| T6 | sender form | todo | 0 |",
             "| T6a | form | todo | 0 |\n| T6b | its tests | todo | 0 |", False),
            ("ended", "| T6 | sender form | todo |", "| T6 | sender form | done |", False),
            ("deleted", "| T6 | sender form | todo | 0 |\n", "", True),
            ("a longer number is no part of it", "| T6 | sender form | todo | 0 |", "| T60 | form | todo | 0 |",
             True),
        ]):
            with self.subTest(label=label):
                state, ws, _ = real_ws("test-edit-%d" % n, boards, ["T8"], [])
                board = os.path.join(ws, "02_tasks.md")
                self.assertEqual(close_cmd(state, "02_tasks.md")[0], 0)
                text = read(board)
                self.assertIn(found, text, "%s: %s" % (label, text))
                rename_over(board, text.replace(found, to))
                code, out = sh(prune_now(state))
                self.assertEqual((code == 1, "sender form" in out), (kept, kept), "%s: %s" % (label, out))
                if kept:
                    self.assertTrue("by hand" in out and "`dropped`" in out, "how to settle it: " + out)

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_status_that_a_close_does_not_take_is_printed(self):
        def row(status):
            return "%s| T5 | mail digest | %s | 0 |\n" % (BOARD, status)

        for n, (first, second, kept) in enumerate([
            ("todo", "in progress", "todo"), ("done", "review", "review"), ("fix", "done", "fix"),
            ("todo", "todo", "todo"),
        ]):
            with self.subTest(first=first, second=second):
                boards = [("02_tasks-a.md", row(first), 60), ("02_tasks-b.md", row(second), 50)]
                state, ws, _ = real_ws("test-status-%d" % n, boards, ["T5"], [])
                code, out = close_cmd(state, "all")
                text = read(os.path.join(ws, "02_tasks.md"))
                self.assertTrue(code == 0 and text.count("mail digest") == 1
                                and "| T5 | mail digest | %s |" % kept in text, "%d: %s" % (n, text))
                other = second if kept == first else first
                named = any("T5" in x and "`%s`" % other in x and "`%s`" % kept in x for x in out.split("\n"))
                self.assertEqual(named, first != second, "%d: %s" % (n, out))
                self.assertTrue(stays(state, "T5"), out)
        boards = [("02_tasks-old.md", row("todo"), 60), ("02_tasks.md", row("done"), 5)]
        state, _, _ = real_ws("test-status-run", boards, [], [])
        code, out = close_cmd(state, "02_tasks.md")
        self.assertTrue(code == 0 and any("T5" in x and "`todo`" in x and "`done`" in x for x in out.split("\n")), out)

    def test_a_report_names_a_row_that_two_tables_read_differently(self):
        root, tr, lead = batch_run("test-two-readings", "")
        board = (
            "# Old\n\n| ID | Task | Owner | Status | Review |\n|---|---|---|---|---|\n| T1 | a | be | done | done |\n"
            "\n| ID | Task | Owner | Review | Status |\n|---|---|---|---|---|\n| T2 | b | be | done | done |\n"
            "\n## Notes\n- 10:00 one more\n| T3 | c | be | todo | done |\n"
        )
        write(os.path.join(root, ".ai-dev-team/workspace/02_tasks.md"), board)
        clean = tool_line("Bash", {"command": "$TEAM_BIN/rule-checks.sh end-clean /r --fix"})
        write(tr, skill_load() + clean)
        stop = with_(lead, {"hook_event_name": "Stop", "last_assistant_message": "\U0001F3C1 Done"})
        printed = guard.Out()
        guard.handle_bytes(jdump(stop).encode("utf-8"), printed)
        out = printed.text()
        reason = (json.loads(out).get("reason") or "") if out else ""
        self.assertTrue("T3 (" in reason and "header" in reason and "T1 (" not in reason, reason)


if __name__ == "__main__":
    unittest.main()
