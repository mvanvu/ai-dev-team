"""Finished batches: the digest at the final report, archives before a spawn, a close cut at any step."""
import os
import time
import unittest

from guard_support import (
    BOARD, DONE, HELD, MANY, Refused, GuardCase, ago, archived, bash, batch_run, call_lines, clock, close, close_cmd,
    close_with, given_command, guard, hook_reason, jdump, jline, read, review_spawn, row_counts, rt, rule_checks,
    scratch, sh,
    skill_load, text_line, tool_line, tree, with_, write,
)


def hook_output(event):
    """In-process, so that an error of the guard fails the test instead of reading as silence."""
    out = guard.Out()
    guard.handle_bytes(jdump(event).encode("utf-8"), out)
    return out.text()


def dirs(sid, rows=""):
    root, tr, lead = batch_run(sid, rows)
    state = os.path.join(root, ".ai-dev-team")
    return root, state, os.path.join(state, "workspace"), tr, lead


class BatchTests(GuardCase):
    def test_a_finished_batch_reports_only_with_its_digest_entry(self):
        done = "| T1 | a | done | 0 |\n| T2 | b | cancelled | 1 |\n"
        clean = tool_line("Bash", {"command": "$TEAM_BIN/rule-checks.sh end-clean /r --fix"})

        def report(sid, rows, history, lines, extra):
            root, tr, lead = batch_run(sid, rows)
            if history:
                write(os.path.join(root, ".ai-dev-team/memory/history.md"), "- x\n")
            write(tr, skill_load() + lines)
            stop = with_(lead, {"hook_event_name": "Stop", "last_assistant_message": "\U0001F3C1 Done"})
            return hook_output(with_(stop, extra))

        edit = tool_line("Edit", {"file_path": "/r/.ai-dev-team/memory/history.md"})
        refused = report("test-digest-1", done, True, clean, {})
        self.assertTrue("COST-22" in refused and "02_tasks.md" in refused
                        and "my repo/.ai-dev-team/memory/history.md" in refused, refused)
        calls = [
            edit,
            tool_line("Write", {"file_path": "/r/.ai-dev-team/memory/history.md"}),
            tool_line("Bash", {"command": "cat >> \"$TEAM_STATE/memory/history.md\" <<'EOF'\n- x\nEOF"}),
            tool_line("Bash", {"command": "(cd /r/.ai-dev-team/memory && echo '- x' >> history.md)"}),
            tool_line("Bash", {"command": "f=/r/.ai-dev-team/memory/history.md; perl -pi -e 's/a/b/' $f"}),
        ]
        for i, call in enumerate(calls):
            with self.subTest(call=call):
                self.assertEqual(report("test-digest-ok-%d" % i, done, True, call + clean, {}), "", call)
        read_only = tool_line("Bash", {"command": "cat /r/.ai-dev-team/memory/history.md > /tmp/x"})
        self.assertIn("COST-22", report("test-digest-2", done, True, read_only + clean, {}))
        stale = edit + text_line("\U0001F3C1 First") + clean + text_line("\U0001F3C1 Done")
        self.assertIn("digest", report("test-digest-3", done, True, stale, {}))
        self.assertIn("digest", report("test-digest-4", done, False, edit + clean, {}),
                      "a refused write leaves no file")
        for i, rows in enumerate([
            "| T1 | a | done | 0 |\n| T2 | b | blocked: needs user | 0 |\n",
            "| T1 | a | merged unfinished: abc123 | 0 |\n| T2 | b | review | 0 |\n",
            "",
        ]):
            with self.subTest(rows=rows):
                self.assertEqual(report("test-digest-open-%d" % i, rows, True, clean, {}), "", rows)
        for i, status in enumerate(
                ["merged unfinished: abc123", "done, push held for user", "cancelled (waits for the user)"]):
            with self.subTest(status=status):
                rows = "| T1 | a | %s | 0 |\n| T2 | b | done | 0 |\n" % status
                out = report("test-digest-doubt-%d" % i, rows, True, clean, {})
                self.assertTrue(status in out and "T1" in out and "digest entry was not written" not in out,
                                "%s: %s" % (status, out))
        self.assertIn("end-clean", report("test-digest-5", done, True, "", {}))
        self.assertIn("digest", report("test-digest-6", done, True, clean, {"stop_hook_active": True}))
        guard.write_hangup({"session_id": "test-digest-7"}, "active")
        self.assertIn("digest", report("test-digest-7", done, True, clean, {}))

        root, tr, lead = batch_run("test-digest-8", done)
        write(os.path.join(root, ".ai-dev-team/workspace/02_tasks-old.md"), BOARD + "| T9 | a | todo | 0 |\n")
        write(tr, skill_load() + clean)
        stop = with_(lead, {"hook_event_name": "Stop",
                            "last_assistant_message": "\U0001F3C1 Done, 02_tasks-old.md stays"})
        self.assertEqual(hook_output(stop), "", "open rows of an older second board")
        other = with_(stop, {"session_id": "test-digest-plain"})
        self.assertEqual(hook_output(other), "", "no team session")

    def test_a_spawn_waits_for_one_prune_of_the_archives(self):
        root, state, _, tr, lead = dirs("test-prune", "| T1 | a | todo | 0 |\n")

        def spawn(who, kind):
            return hook_reason(with_(who, {"tool_name": "Agent", "tool_input": {
                "subagent_type": kind, "model": "sonnet", "description": "Review T1", "prompt": "x"}}))

        team = "ai-dev-team:reviewer"
        write(os.path.join(state, "workspace/qa-artifacts/T1/a"), "x")
        for alike in ["workspace_old", "workspace_20261101-1000-2", "workspace_20261101-1000.bak"]:
            write(os.path.join(state, alike, "qa-artifacts/a"), "x")
        self.assertEqual(spawn(lead, team), "", "folders the script never deletes")
        for n in range(1, 6):
            write(os.path.join(state, "workspace_2025010%d-1000/02_tasks.md" % n), "x")
        reason = spawn(lead, team)
        self.assertTrue("COST-22" in reason and "workspace_20250101-1000" in reason
                        and 'rule-checks.sh" prune-archives "%s"' % state in reason,
                        "old archives with text only: " + reason)
        write(os.path.join(state, "workspace_20261101-1000/qa-artifacts/cfg/.claude.json"), "{}")
        self.assertEqual(spawn(lead, "general-purpose"), "")
        plain = with_(lead, {"session_id": "test-prune-plain"})
        self.assertNotIn("COST-22", spawn(plain, team))
        mention = tool_line("Bash", {"command": "grep -n prune-archives rule-checks.sh; rule-checks.sh end-clean /r"})
        write(tr, skill_load() + mention)
        self.assertIn("COST-22", spawn(lead, team))
        for command in ['"$TEAM_BIN/rule-checks.sh" prune-archives "%s"' % state,
                        "/p/rule-checks.sh end-clean /r --fix"]:
            with self.subTest(command=command):
                self.assertEqual(hook_reason(bash(lead, command)), "", "the fix itself is allowed")
                write(tr, skill_load() + tool_line("Bash", {"command": command}))
                self.assertEqual(spawn(lead, team), "",
                                 "a config folder the script kept never blocks: " + command)
        write(tr, read(tr) + text_line("\U0001F3C1 Done"))
        self.assertEqual(spawn(lead, team), "", "once per session")

    def test_only_a_clean_up_that_ran_on_this_project_counts(self):
        root, state, _, tr, lead = dirs("test-proof", "| T1 | a | todo | 0 |\n")
        write(os.path.join(state, "workspace_20250101-1000/02_tasks.md"), "x")
        spawn = with_(lead, {"tool_name": "Agent", "tool_input": {
            "subagent_type": "ai-dev-team:reviewer", "model": "sonnet", "description": "Review T1", "prompt": "x"}})
        stop = with_(lead, {"hook_event_name": "Stop", "last_assistant_message": "\U0001F3C1 Done"})
        prune = "$TEAM_BIN/rule-checks.sh prune-archives $TEAM_STATE"
        clean = "$TEAM_BIN/rule-checks.sh end-clean /r --fix"
        pruned = "COST-22 prune-archives: %s: 1 archives, 1 left, 0 MB freed" % state
        cleaned = "COST-22 end-clean --fix ran for %s" % root
        elsewhere = ("COST-22 prune-archives: /other/.ai-dev-team: 1 archives, 0 left, 0 MB freed\n"
                     "COST-22 end-clean --fix ran for /other")
        nested = "COST-22 prune-archives: %s/a/.ai-dev-team: 0 archives\nCOST-22 end-clean --fix ran for %s/a" % (
            root, root)
        out = os.path.join(scratch(), "run.output")
        write(out, "%s\n%s\n" % (pruned, cleaned))

        def background(file):
            return ("Command running in background with ID: b1. Output is being written to: %s. You will be "
                    "notified when it completes." % file)

        long = ("<persisted-output>\nOutput too large (50KB). Full output saved to: %s\n\nPreview (first 2KB):\nx\n"
                "</persisted-output>" % out)
        failed = "Exit code 127\nbash: /old/rule-checks.sh: No such file or directory"
        kept = "Exit code 1\nCOST-22 kept x\n%s\n%s" % (pruned, cleaned)
        for label, result, counts in [
            ("failed", failed, False),
            ("on another project", elsewhere, False),
            ("on a folder inside this one", nested, False),
            ("no output", "", False),
            ("interrupted", "[Request interrupted by user for tool use]", False),
            ("in the background, nothing to read", background("/nowhere/b1.output"), False),
            ("in the background, its output read", background(out), True),
            ("an output too long for the transcript", long, True),
            ("kept something", kept, True),
            ("not over yet", None, True),
        ]:
            with self.subTest(label=label):
                write(tr, skill_load() + call_lines("c1", prune, result))
                self.assertEqual(hook_reason(spawn) == "", counts, "prune-archives, " + label)
                write(tr, skill_load() + call_lines("c1", clean, result))
                self.assertEqual(hook_reason(spawn) == "", counts, "end-clean before a spawn, " + label)
                self.assertEqual(guard.end_clean_ran(tr, root), counts, "end-clean before the report, " + label)
        for echoed in [prune, clean]:
            with self.subTest(echoed=echoed):
                write(tr, skill_load() + call_lines("c1", 'echo "%s"' % echoed, echoed))
                self.assertNotEqual(hook_reason(spawn), "", "echo of " + echoed)
        write(tr, skill_load() + call_lines("c1", prune, failed) + call_lines("c2", prune, pruned))
        self.assertEqual(hook_reason(spawn), "", "the second try worked")
        first = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "c1",
                                                          "content": [{"type": "text", "text": pruned}]}]}}
        write(tr, skill_load() + call_lines("c1", prune, None) + jline(first))
        self.assertEqual(hook_reason(spawn), "", "a result in blocks")

        write(tr, skill_load() + call_lines("c1", clean, failed))
        sent_back = hook_output(stop)
        self.assertTrue("end-clean" in sent_back and root in sent_back, sent_back)
        write(tr, skill_load() + call_lines("c1", clean, kept))
        self.assertEqual(hook_output(stop), "")

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_close_stopped_at_any_step_loses_nothing_and_goes_on(self):
        for label, batches in [("many", MANY), ("held", HELD), ("done", DONE)]:
            with self.subTest(label=label):
                self.cut_at_every_step(label, batches)

    def cut_at_every_step(self, label, batches):
        root, state, ws, _, _ = dirs("test-cut")
        batches.lay(ws)
        said = close(state, batches.which)
        want, want_old = tree(ws), archived(state)
        for file in batches.stay:
            self.assertEqual(want.get(file), "text of " + file, "%s: %s stays: %s" % (label, file, said))
        for file in batches.old:
            self.assertEqual(want_old.get(file), "text of " + file, "%s: %s closes: %s" % (label, file, said))
            self.assertNotIn(file, want, label)
        self.assertEqual(sum(k.startswith("02_tasks") for k in want), 1 + bool(batches.stay))
        for step in range(60):
            at = "%s, stopped after %d changes" % (label, step)
            root, state, ws, _, lead = dirs("test-cut-%s-%d" % (label, step))
            batches.lay(ws)
            try:
                close(state, batches.which, step)
                whole = True
            except Refused:
                whole = False
            self.assertTrue(os.path.isfile(os.path.join(ws, "02_tasks.md")), at + ": no board")
            board = read(os.path.join(ws, "02_tasks.md"))
            boards = "".join(text for k, text in tree(ws).items() if k.startswith("02_tasks"))
            moved = any(not os.path.exists(os.path.join(ws, f)) for f in batches.old)
            for row in batches.open:
                self.assertTrue(row in boards and (not moved or row in board), "%s: %s in %s" % (at, row, board))
            command = rule_checks('prune-archives "%s" --close' % state)
            closing = os.path.join(state, "closing")
            if os.path.exists(closing):
                self.assertFalse(whole, at)
                reason = hook_reason(review_spawn(lead))
                self.assertTrue("COST-22" in reason and "closing" in reason, "%s: %s" % (at, reason))
                self.assertEqual(given_command(reason), command, at)
                for check in [rule_checks('end-clean "%s" --fix' % root),
                              'cd "%s" && %s' % (root, rule_checks("stray-team-files"))]:
                    code, out = sh(check)
                    self.assertTrue(code == 1 and "closing" in out and "--close" in out,
                                    "%s: %s: %s" % (at, check, out))
            elif not whole:
                self.assertEqual(step, 0, at)
                close(state, batches.which)
            for run in ["resumed", "run once more"]:
                code, out = sh(command)
                self.assertEqual(code, 0, "%s, %s: %s" % (at, run, out))
                self.assertEqual(tree(ws), want, "%s, %s: %s" % (at, run, out))
                self.assertEqual(archived(state), want_old, "%s, %s: %s" % (at, run, out))
                self.assertFalse(os.path.exists(closing), "%s, %s: %s" % (at, run, out))
            if whole:
                self.assertGreater(step, 5, at)
                break

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_closing_an_old_board_moves_nothing_of_the_running_batch(self):
        _, state, ws, _, lead = dirs("test-route")
        MANY.lay(ws)
        reason = hook_reason(review_spawn(lead))
        for part in ["02_tasks-", "team-paths.md", "in use", state]:
            self.assertIn(part, reason)
        code, out = sh(given_command(reason) + " 02_tasks-run.md")
        self.assertEqual(code, 0, out)
        self.assertTrue("workspace_" in out and "history.md" in out and "04_dev_T2.md" in out, out)
        self.assertTrue("04_dev_T4.md (a board there names T4)" in out and "01_spec-fix.md" not in out, out)
        board = read(os.path.join(ws, "02_tasks.md"))
        title, table = BOARD.split("|", 1)
        batch = ("\n## This batch\n\n|%s| T2 | sync | in progress | 1 |\n| T5 | search | done | 0 |\n" % table)
        self.assertTrue(board.startswith(title) and batch in board,
                        "the running rows stay together, below the carried ones: " + board)
        for row in [
            "| T3 | import after T4 | blocked: needs user | 0 |",
            "| T13 | mail | todo | 0 |",
            "| P2 | colours | todo | 0 |",
            "- held for user: push",
            "- 09:10 T3 waits for the user's file",
            "  a sample row is enough",
        ]:
            self.assertEqual(board.split("\n").count(row), 1, "%s: %s" % (row, board))
        self.assertIn("- T13 was T5 on 02_tasks.md", board)
        self.assertTrue("09:12" not in board and "eta: ~10:00" not in board
                        and board.endswith("- 11:00 T12 goes to review\n"), board)
        self.assertEqual(row_counts(board), (2, 5), board)
        self.assertNotIn("--close", hook_reason(review_spawn(lead)))
        code, out = sh(rule_checks('prune-archives "%s" --close all' % state))
        self.assertEqual(code, 0, out)
        left = tree(ws)
        for file, stays in [("04_dev_T10.md", False), ("04_dev_T5.md", True), ("04_dev_T12.md", True),
                            ("01_spec.md", True)]:
            self.assertEqual(file in left, stays, "T13, once T5, is still open; %s: %s" % (file, out))

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_new_batch_begun_over_a_stopped_close_keeps_its_files(self):
        for step in range(1, 60):
            _, state, ws, _, _ = dirs("test-over-%d" % step)
            DONE.lay(ws)
            try:
                close(state, "all", step)
                whole = True
            except Refused:
                whole = False
            if "login" in read(os.path.join(ws, "02_tasks.md")):
                continue
            time.sleep(0.02)
            new = BOARD + "| T1 | invoices | todo | 0 |\n"
            write(os.path.join(ws, "02_tasks.md"), new)
            write(os.path.join(ws, "01_spec.md"), "the new spec")
            write(os.path.join(ws, "qa-artifacts/N/a"), "new")
            old_notes = os.path.exists(os.path.join(ws, "04_dev_T1.md"))
            code, out = sh(rule_checks('prune-archives "%s" --close' % state))
            at = "step %d: %s" % (step, out)
            self.assertEqual(code, 0, at)
            self.assertEqual(read(os.path.join(ws, "02_tasks.md")), new, at)
            self.assertEqual(read(os.path.join(ws, "01_spec.md")), "the new spec", at)
            self.assertTrue(os.path.exists(os.path.join(ws, "qa-artifacts/N/a")), at)
            self.assertEqual(os.path.exists(os.path.join(ws, "04_dev_T1.md")), old_notes,
                             "an ID on the running board never moves, step %d" % step)
            self.assertTrue(not os.path.exists(os.path.join(ws, "05_qc_report.md"))
                            and not os.path.exists(os.path.join(state, "closing")), at)
            if whole:
                return
        self.fail("the close never ends")

    @unittest.skipIf(os.name == "nt", "needs a Unix shell and file modes")
    def test_a_close_that_cannot_be_sure_moves_nothing(self):
        def case(sid, boards):
            state = dirs(sid)[1]
            for name, rows, minutes in boards:
                write(os.path.join(state, "workspace", name), BOARD + rows)
                ago(os.path.join(state, "workspace", name), minutes)
            return state

        def refused(state, which, code, part):
            before = tree(state)
            got = close_cmd(state, which)
            self.assertTrue(got[0] == code and part in got[1] and "prune-archives: " not in got[1],
                            "%s: %s" % (part, got))
            self.assertEqual(tree(state), before, "%s: %s" % (part, got))

        one, two = "| A1 | one | in progress | 0 |\n", "| B1 | two | fix | 0 |\n"
        state = case("test-sure-1", [("02_tasks.md", one, 60), ("02_tasks-b.md", two, 60)])
        refused(state, "", 64, "02_tasks-b.md")
        refused(state, "02_tasks-c.md", 64, "02_tasks-c.md")
        write(os.path.join(state, "workspace/02_tasks-b.md"),
              "%s%s\n## Notes\n- in use: session b, %s\n" % (BOARD, two, clock(0)))
        refused(state, "02_tasks.md", 1, "in use")
        ago(os.path.join(state, "workspace/02_tasks-b.md"), 60)
        self.assertEqual(close_cmd(state, "02_tasks-b.md")[0], 0, "the leader names it")

        def carried(state):
            board = read(os.path.join(state, "workspace/02_tasks.md"))
            self.assertTrue("## Carried over from 02_tasks.md\n" in board
                            and board.index("| one |") < board.index("| two |"), board)

        carried(state)

        odd, other = two + "| B2 | odd one |\n", "| C1 | x | done | 0 |\n| B2 | odd two |\n"
        state = case("test-sure-2", [("02_tasks.md", one, 60), ("02_tasks-b.md", odd, 50),
                                     ("02_tasks-c.md", other, 5)])
        refused(state, "", 64, "last argument")
        code, out = close_cmd(state, "02_tasks-b.md")
        self.assertTrue(code == 0 and "02_tasks-b.md goes on" in out, "two run, the leader names one: " + out)
        board = read(os.path.join(state, "workspace/02_tasks.md"))
        self.assertTrue("| B2 | odd one |" in board and "| B3 | odd two |" in board,
                        "rows with a missing cell: " + board)
        carried(state)

        state = case("test-sure-3", [("02_tasks.md", one, 60)])
        write(os.path.join(state, "workspace/02_tasks-b.md"), "| Task | State |\n|---|---|\n| B1 | open |\n")
        refused(state, "02_tasks.md", 1, "02_tasks-b.md")
        write(os.path.join(state, "workspace/02_tasks-b.md"), BOARD + "| B1 | x | done | 0 |\n")
        write(os.path.join(state, "closing/mine.txt"), "x")
        refused(state, "02_tasks.md", 1, "mine.txt")

        state = case("test-sure-5", [("02_tasks.md", "| C1 | x | done | 0 |\n", 60), ("02_tasks-b.md", two, 50)])
        board = os.path.join(state, "workspace/02_tasks.md")
        second = os.path.join(state, "workspace/02_tasks-b.md")
        turned = [False]

        def before(path):
            go = not turned[0]
            turned[0] = turned[0] or path == board
            return go

        with self.assertRaises(Refused) as cut:
            close_with(state, "02_tasks.md", before)
        self.assertIn("two", read(board), str(cut.exception))
        write(second, BOARD + two + "| B2 | late | todo | 0 |\n")
        refused(state, "", 1, "copy its new lines")
        os.remove(second)
        self.assertEqual(close_cmd(state, "")[0], 0)

        state = case("test-sure-4", [("02_tasks.md", "| T1 | a | done | 0 |\n", 60)])
        now = rt.now()
        named = ["workspace_" + guard.stamp(now + 60.0 * n) for n in range(5)]
        for name in named[:3]:
            write(os.path.join(state, name, "02_tasks.md"), "x")
        write(os.path.join(state, "memory/history.md"), "- earlier: %s\n- earlier: %s\n" % (named[3], named[4]))
        code, out = close_cmd(state, "all")
        self.assertEqual(code, 0, out)
        found = [n for n in os.listdir(state) if n.startswith("workspace_")]
        self.assertEqual(len(found), 4, "a stamp of its own, not a folder in another archive: %s" % found)
        self.assertTrue(all(len(tree(os.path.join(state, n))) == 1 for n in named[:3]), found)
        self.assertFalse(any(n in found for n in named[3:]), "a stamp the digest already gives to another batch")


if __name__ == "__main__":
    unittest.main()
