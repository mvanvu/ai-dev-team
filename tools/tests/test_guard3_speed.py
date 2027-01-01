"""Guard cases: a built row without its review and a task past its time, at the end of a leader's turn."""
import os
import time
import unittest
from unittest import mock

import guard_support as gs
from guard_support import guard

DEV, QC, REVIEWER = gs.DEV, gs.QC, "ai-dev-team:reviewer"
REVIEW, LATE = "Phase 4 step 2", "(COST-34, COST-35)"
ROWS = "| T1 | list | review | 0 |\n| T2 | form | in progress | 0 |\n"
T1, T2 = ROWS.splitlines(True)
OTHER = (DEV, "Build T2", "Implement T2", True)
PREPARE = (QC, "Prepare QC T1", "x", False)
WORKFLOW = [{"id": "w1", "type": "workflow", "status": "running", "name": "final"}]


def ago(minutes, now=None):
    return time.strftime("%H:%M", time.localtime((now or time.time()) - minutes * 60))


def gate(task="T1", minutes=10):
    return f"- {ago(minutes)} DONE gate {task}: ✓ (guard ok), committed\n"


def forget(sid):
    name = os.path.join(os.environ["TMPDIR"], "ai-dev-team-final-" + sid)
    if os.path.exists(name):
        os.remove(name)


def lead_run(sid, rows):
    """A run of a session that began six hours ago: its root, its transcript and the event base."""
    root, tr, lead = gs.batch_run(sid, rows)
    gs.write(tr, gs.first_prompt(360) + gs.skill_load() + gs.usage(40))
    forget(sid)
    return root, tr, lead


def stop(lead):
    return gs.in_process(gs.with_(lead, {"hook_event_name": "Stop", "last_assistant_message": "On it."}))


class EndCase(gs.GuardCase):
    def end(self, notes="", agents=(), rows=ROWS, **extra):
        return gs.turn_end("test-speed", rows, notes, [*agents], extra)

    def asked(self, mark, *args, **kw):
        got = self.end(*args, **kw)
        self.assertIn(mark, got, (args, kw))
        return got

    def quiet(self, mark, *args, **kw):
        self.assertNotIn(mark, self.end(*args, **kw), (args, kw))


class SpeedTests(EndCase):
    def test_a_built_row_gets_its_review_at_once(self):
        for agents in ([], [OTHER], [PREPARE], [OTHER, PREPARE], [(QC, "Prepare QC T1", "x", True)],
                       [(DEV, "Build T1", "x", False)], [OTHER, (REVIEWER, "Review T2", "reads the kit of T1", True)]):
            with self.subTest(agents):
                got = self.asked(REVIEW, gate(), agents)
                self.assertIn("T1 review waits: <reason>", got)
        fresh = T1.replace("review", "in progress")
        for note in (gate(), f"- {ago(5)} T1 DONE by its report, DONE gate ok\n",
                     f"- {ago(5)} T1 round 1 DONE gate passed; review waits for T2\n",
                     f"- {ago(5)} DONE gate T1: ✓. Review after T2's half\n"):
            with self.subTest(note):
                self.asked(REVIEW, note, rows=fresh)
        for note in (f"- {ago(5)} DONE gate T1: sent back (no guard line)\n", f"- {ago(5)} DONE gate T1: ✗ no table\n",
                     f"- {ago(5)} DONE gate T1: guard ✓, table ✓\n", f"- {ago(5)} DONE gate ok. T1 starts next\n",
                     f"- {ago(5)} T2 waits for T1, DONE gate ok\n", f"- {ago(5)} DONE gate T1: not ok\n",
                     gate() + f"- {ago(3)} T1 blocked by the stack\n", gate("T3"), ""):
            with self.subTest(note):
                self.quiet(REVIEW, note, rows=fresh)
        for status in ("done", "blocked", "done (push held)", "review passed", "reviewed", "review ✓", "review r1: passed",
                       "review 2/3, approved", "in review (APPROVED)", "✅"):
            with self.subTest(status):
                self.quiet(REVIEW, gate(), rows=T1.replace("review", status))
        for status in ("review (dev done)", "review, guard ok", "in review", "fix", "todo"):
            with self.subTest(status):
                self.asked(REVIEW, gate(), rows=T1.replace("review", status))

    def test_only_a_gate_of_this_session_is_judged(self):
        verdicts = ("verdict gate T1 review: ✓ (CHANGES_REQUESTED 0/3/3; Rule check ok). Fix round waits for T1 qc",
                    "verdict gate T1 re-check fix1: ✓ (APPROVED 0/0/0). Waiting T1 qc re-run",
                    "T1 review (opus: APPROVED, 2 minors)", "review (T1): APPROVED", "re-check (T1, T2): APPROVED",
                    "review started (T1)", "T1 reviewed: no findings", "T1 review started with opus-5, high",
                    "T1: the same reviewer re-checks the new diff after the suite", "T1 review verdict: approved",
                    "Verdict from T1's reviewer: APPROVED", "T1 review (opus) started", "T1 committed")
        for verdict in verdicts:
            note = gate(minutes=30) + f"- {ago(25)} {verdict}\n"
            with self.subTest(verdict):
                self.quiet(REVIEW, note, began=20)
                self.asked(REVIEW, note, began=40)
                self.quiet(REVIEW, note, [(REVIEWER, "Review T1", "x", False, 25)], began=40)
        self.quiet(REVIEW, "")
        self.quiet(REVIEW, "- DONE gate T1: ✓\n")
        self.quiet(REVIEW, f"- 12-31 {ago(9)} DONE gate T1: ✓\n")
        self.quiet(REVIEW, gate(minutes=9) + f"- {ago(-60)} T2 spawned\n")
        self.asked(REVIEW, gate(minutes=9) + f"- {ago(12)} T2 spawned\n")

    def test_two_halves_on_rows_of_their_own_are_reviewed_apart(self):
        rows = "| T1a | list, part 1 | review | 0 |\n| T1b | list, part 2 | in progress | 0 |\n"
        got = self.asked(REVIEW, gate("T1a"), [(DEV, "Build T1b", "the other half of T1a", True)], rows)
        self.assertIn("T1a passed", got)
        both = self.asked(REVIEW, gate("T1a") + gate("T1b"), [], rows.replace("in progress", "review"))
        self.assertIn("T1a, T1b passed", both)

    def test_a_review_of_this_round_is_enough_and_one_of_the_last_is_not(self):
        for agent in ((REVIEWER, "Review T1", "x", True), (REVIEWER, "Review T1", "x", False),
                      (REVIEWER, "Review the list", "Review T1", True), (QC, "Verify T1", "x", True), (QC, "QC T1", "runs the check set", True),
                      ("general-purpose", "Review T1 and T2", "x", True), (DEV, "Fix T1 round 1", "x", True),
                      (REVIEWER, "Review the batch", "x", True)):
            with self.subTest(agent):
                self.quiet(REVIEW, gate(), [agent])
        old = (REVIEWER, "Review T1", "x", False, 60)
        self.asked(REVIEW, gate(), [old])
        built = (DEV, "Build T1", "x", False, 70)
        again = gate(minutes=65) + f"- {ago(10)} T1: DONE gate ✓, its review came back clean\n"
        self.quiet(REVIEW, again, [built, old])
        self.asked(REVIEW, again, [built, old, (DEV, "Fix T1 round 1", "x", False, 12)])
        self.asked(REVIEW, gate(), [(REVIEWER, "Review the plan", "x", False, 60)])
        # a gate 24 h 20 min ago, its review five minutes after it, a note half an hour later
        self.quiet(REVIEW, gate(minutes=20) + f"- {ago(-10)} T1 review (opus): APPROVED\n",
                   [(REVIEWER, "Review T1", "x", False, 1455)], began=3000)
        alone = f"- {ago(20)} T1 single-verifier: 2 files\n" + gate()
        self.quiet(REVIEW, alone, [(QC, "QC T1", "x", True)])
        self.asked(REVIEW, alone, [])
        self.asked(REVIEW, f"- {ago(30)} route: light tier\n" + gate(), [])

    def test_a_resumed_reviewer_counts_before_its_log_grows(self):
        _, tr, lead = lead_run("test-speed-resume", T1 + "\n## Notes\n" + gate())
        agent = os.path.join(os.path.dirname(tr), "lead/subagents/agent-r1")
        gs.write(agent + ".meta.json", gs.jdump(
            {"agentType": REVIEWER, "description": "Review T1", "requestShape": "background", "finished": True}))
        gs.write(agent + ".jsonl", "{}\n")
        os.utime(agent + ".jsonl", (time.time() - 3600,) * 2)

        def sent_to(name):
            call = {"type": "assistant", "timestamp": gs.iso(time.time()), "message": {"content": [
                {"type": "tool_use", "name": "SendMessage", "input": {"to": name, "message": "Re-check T1"}}]}}
            gs.write(tr, gs.first_prompt(360) + gs.skill_load() + gs.jline(call) + gs.usage(40))
            forget("test-speed-resume")
            return stop(lead)

        self.assertIn(REVIEW, sent_to("another"))
        self.assertNotIn(REVIEW, sent_to("r1"))

    def test_what_keeps_the_review_check_quiet(self):
        for note in ("T1 review waits: the shared build of T2", "T1 own row: leftover — 3 findings",
                     "held for user: T1 design", "T1 (held for user: picks the design)", "waiting on user (T1)",
                     "T1 held for user: the merge dialog", "T1 on hold, the user picks the layout",
                     "T1 paused by the user", "T1 sent back: no table"):
            with self.subTest(note):
                self.quiet(REVIEW, gate() + f"- {ago(5)} {note}\n")
        for note in ("T1 review waits:", "T1 review not started yet", "T2 review started", "T1 review starts after T2",
                     "T2 review waits: the build of T1", "T1 is no longer blocked", "T1 push held for user"):
            with self.subTest(note):
                self.asked(REVIEW, gate() + f"- {ago(5)} {note}\n")
        self.quiet(REVIEW, gate(), rows=T1.replace("list", "docs-only"))
        self.asked(REVIEW, gate(minutes=60) + f"- {ago(50)} T1 review waits: the stack\n" + gate())
        self.asked(REVIEW, gate(minutes=60) + f"- {ago(50)} T1 review started\n" + gate())
        self.quiet(REVIEW, gate("POLISH-ui"), rows="| POLISH-ui | x | review | 0 |\n")
        self.quiet(REVIEW, gate(), [OTHER], size=330)
        self.asked(REVIEW, gate(), [OTHER], size=270)
        for extra in ({"last_assistant_message": "🔄 next: T2"}, {"last_assistant_message": "⏳ waits"},
                      {"background_tasks": WORKFLOW}, {"session_id": "test-speed-plain"}, {"size": 330}):
            with self.subTest(extra):
                self.quiet(REVIEW, gate(), **extra)
        full = [(REVIEWER, f"Review T{n}", "x", True) for n in range(6, 10)]
        rows = ROWS + "".join(f"| T{n} | x | in progress | 0 |\n" for n in range(6, 10))
        self.quiet(REVIEW, gate(), full, rows)
        self.asked(REVIEW, gate(), full[1:], rows)

    def test_docs_and_batch_builds_have_no_review_to_start(self):
        root, _, lead = lead_run("test-speed-batch", "")

        def end(tags, mode):
            gs.write(os.path.join(root, ".ai-dev-team/workspace/02_tasks.md"),
                     "| ID | Task | Tags | Status | Rounds |\n|---|---|---|---|---|\n| T1 | x | %s | review | 0 |\n\n" % tags + gate())
            gs.write(os.path.join(root, ".ai-dev-team/project-profile.md"), f"build_mode: {mode}\n")
            forget("test-speed-batch")
            return stop(lead)

        self.assertIn(REVIEW, end("ui", "per-task | batch"))
        self.assertNotIn(REVIEW, end("docs", "per-task"))
        self.assertNotIn(REVIEW, end("ui", "batch"))

    def test_a_task_past_its_time_needs_a_new_one(self):
        def eta(late, rest=""):
            return f"eta: ~{ago(-60)} (T2 {ago(late)}{rest}; basis: T2 first, 3 agents)\n"

        for agents in ([], [OTHER]):
            self.assertIn(f"T2 {ago(7)}", self.asked(LATE, eta(7), agents, T2))
        self.assertIn(f"T2 {ago(9)}, T1 {ago(8)}", self.asked(LATE, eta(9, f", T1 ~{ago(8)}")))
        self.asked(LATE, "- " + eta(7), [], T2)
        self.asked(LATE, f"- {ago(40)} T2 spawned, eta: ~{ago(-60)} (T2 {ago(7)})\n", [], T2)
        self.asked(LATE, eta(7) + f"- {ago(3)} T2 is late, the eta: line follows\n", [], T2)
        self.asked(LATE, eta(7), [OTHER], T2, background_tasks=WORKFLOW)
        for notes in (eta(4), eta(-20), eta(7).replace("T2 ", "T9 "), eta(7).replace("(T2", "(T2 about"),
                      eta(7) + eta(-9), f"eta: ~{ago(7)} (basis: T2 {ago(7)})\n", "eta: soon (T2 25:99)\n",
                      f"eta: ~{ago(7)}\n", eta(7) + f"- {ago(2)} T2 split, eta: ~{ago(-30)}\n",
                      eta(7) + f"- {ago(20)} eta: ~{ago(-60)} (T2 {ago(-9)})\n",
                      f"- {ago(40)} eta: ~{ago(-60)} (T2 {ago(7)})\n- {ago(20)} T1 done, eta: ~{ago(-50)}\n",
                      eta(7) + f"- {ago(20)} held for user: T2 design\n"):
            with self.subTest(notes):
                self.quiet(LATE, notes, [], T2)
        hold = f"- {ago(40)} T2 blocked: needs user\n"
        self.quiet(LATE, eta(7) + hold, [], T2)
        self.asked(LATE, eta(7) + hold + f"- {ago(30)} user answered T2, goes on\n", [], T2)
        for status in ("done", "done (push held)", "blocked", "dropped", "✅", "finished", "complete", "committed"):
            with self.subTest(status):
                self.quiet(LATE, eta(7), [], T2.replace("in progress", status))
        self.quiet(LATE, eta(7), [], T2, last_assistant_message="🔄 next: T2")

    def test_times_around_midnight(self):
        day = time.localtime()
        night = time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 0, 4, 0, 0, 0, -1))
        with mock.patch.object(guard.rt, "now", lambda: night):
            self.asked(LATE, "eta: ~01:00 (T2 23:55)\n", [], T2)
            self.quiet(LATE, "eta: ~01:00 (T2 23:59)\n", [], T2)
            self.quiet(LATE, "eta: ~01:00 (T2 00:30)\n", [], T2)
        with mock.patch.object(guard.rt, "now", lambda: night - 600):
            self.quiet(LATE, "eta: ~01:00 (T2 00:10)\n", [], T2)

    def test_one_refusal_carries_every_reason_once(self):
        notes = f"\n## Notes\n{gate()}eta: ~{ago(-9)} (T2 {ago(8)})\n"
        root, _, lead = lead_run("test-speed-once", ROWS + notes)
        forget("test-speed-once")
        first = stop(lead)
        self.assertTrue(REVIEW in first and LATE in first, first)
        self.assertEqual(stop(lead), "", "the second turn end passes")
        tasks = os.path.join(root, ".ai-dev-team/workspace/02_tasks.md")
        with open(tasks, encoding="utf-8") as handle:
            text = handle.read()
        gs.write(tasks, text + gate(minutes=0))
        again = stop(lead)
        self.assertTrue(REVIEW in again and LATE not in again, "the next round is asked for again: " + again)
        gs.write(tasks, text.replace(f"T2 {ago(8)}", f"T2 {ago(6)}"))
        again = stop(lead)
        self.assertTrue(LATE in again and REVIEW not in again, "a new time that passed too: " + again)

    def test_both_checks_also_hold_on_a_stop_already_sent_back(self):
        notes = f"\n## Notes\n{gate()}eta: ~{ago(-9)} (T2 {ago(8)})\n"
        sent_back = {"stop_hook_active": True}
        for agents in ([], [OTHER]):
            got = self.end(notes, agents, **sent_back)
            self.assertTrue(REVIEW in got and LATE in got, got)
        self.assertNotIn("no checkpoint", got)
        _, _, lead = lead_run("test-speed-active", ROWS + notes)
        forget("test-speed-active")
        self.assertIn(REVIEW, stop(lead))
        for _ in range(4):
            self.assertEqual(stop(gs.with_(lead, sent_back)), "", "no loop")
        forget("test-speed-active")
        self.assertIn(REVIEW, stop(gs.with_(lead, sent_back)))
        for _ in range(4):
            self.assertEqual(stop(gs.with_(lead, sent_back)), "", "no loop")

    def test_a_half_held_for_its_sibling_is_asked_for_in_ordinary_wordings(self):
        for status in ("in progress", "review", "in review"):
            rows = f"| T1a | list, part 1 | {status} | 0 |\n| T1b | part 2 | in progress | 0 |\n| T2 | x | todo | 0 |\n"
            for note in ("reviewed together with T1b", "will be reviewed once T1b is done", "review starts with T1b",
                         "waits for its other half", "T1b is next", "one reviewer for both when T1b is DONE"):
                with self.subTest((status, note)):
                    self.asked("T1a passed", f"- {ago(9)} T1a DONE gate ok; {note}\n", [], rows)
            for note in ("T1a is reviewed after T1b", "T2 review (opus): APPROVED, T1a still waits",
                         "T1b review started; T1a comes later", "T1b at 60%, T1a joins it later",
                         "running: T1b (developer), T1a built", "T1b spawn: developer, after T1a",
                         "held for user: push of T1a", f"eta: ~{ago(-60)} (T1a {ago(-20)}, T1b {ago(-30)})"):
                with self.subTest((status, note)):
                    self.asked("T1a passed", gate("T1a") + f"- {ago(5)} {note}\n", [], rows)
            for description in ("Build T1b, second half of T1a", "Build T1b (joins T1a)", "Build T2, uses the kit of T1a"):
                with self.subTest((status, description)):
                    self.asked("T1a passed", gate("T1a"), [(DEV, description, "x", True)], rows)
            self.quiet(REVIEW, gate("T1a") + gate("T1b"), [(DEV, "Build T1a, T1b", "x", True)], rows)
        self.asked("T1 passed", f"- {ago(9)} T1 DONE, DONE gate ok. T2 re-check: APPROVED, T2 done\n")
        self.asked("T1, T2 passed", f"- {ago(9)} T1, T2 DONE gate ✓\n")

    def test_only_a_gate_that_passed_counts_and_for_its_own_task(self):
        rows = T1.replace("review", "in progress") + "| T4 | x | in progress | 0 |\n| T5 | x | todo | 0 |\n"
        for note in ("T5 can start, T4 DONE gate ok", "T5 waits for T4; T4 DONE, DONE gate ok",
                     "T4 DONE gate: accepted", "T4 DONE gate round 2: ok", "T1 done and T4 DONE gate ok",
                     "DONE gate (T4): ✓", "DONE gate ✓ (T4)", "T4 DONE (opus; DONE gate ✓ notes-table ok)",
                     "T4 DONE gate ✓, red on the old code ✗", "T4 DONE gate passed after T1 was sent back",
                     "T4 DONE gate ok. T4 is no longer blocked"):
            with self.subTest(note):
                self.asked("T4 passed", f"- {ago(9)} {note}\n", [], rows)
        for note in ("T4 T1 DONE gate: accepted", "DONE gate T4 T1 fix round 2: ✓", "DONE gate ✓ (T4, T1)"):
            with self.subTest(note):
                self.asked("T1, T4 passed", f"- {ago(9)} {note}\n", [], rows)
        for note in ("T1 DONE gate failed: guard ✓, rule table missing", "T1 DONE gate sent back, guard ✓, table open",
                     "DONE gate T1: guard ✓, table ✗", "T1 DONE gate: guard-line ok, table missing"):
            with self.subTest(note):
                self.quiet(REVIEW, f"- {ago(9)} {note}\n", [], rows)

    def test_every_joined_task_waits_for_the_reason_given(self):
        rows = "| T1a | x | review | 0 |\n| T1b | y | review | 0 |\n"
        gates = gate("T1a") + gate("T1b")
        for named in ("T1a, T1b", "T1a and T1b", "T1a + T1b", "**T1a**, **T1b**"):
            with self.subTest(named):
                self.quiet(REVIEW, gates + f"- {ago(5)} {named} review waits: one build\n", rows=rows)
        self.asked("T1a passed", gates + f"- {ago(5)} T1a started, T1b review waits: one build\n", rows=rows)
        self.asked("T1a, T1b passed", gates + f"- {ago(5)} T1a, T1b review waits:\n", rows=rows)

    def test_docs_only_said_in_a_note_on_the_task(self):
        rows = T1 + "| T4 | x | review | 0 |\n"
        for note in ("T1 is docs-only", "T1 DONE, docs only, no review", "docs-only: T1", "T4 and T1 docs-only",
                     "T4 code; T1 docs-only", "T1 DONE gate ok, docs-only.", "**T1** docs-only (no code changed)",
                     "T1, T4 are docs-only ✓", "T1 is docs-only. Commit next", "T1: docs-only (README.md, a/b.md)"):
            with self.subTest(note):
                self.quiet(REVIEW, gate() + f"- {ago(5)} {note}\n", rows=rows)
        for note in ("T4 is docs-only", "T1 code, T4 docs-only", "T1 is not docs-only", "T1 isn't docs-only",
                     "T1 is no longer docs-only", "T1 goes on. The docs-only row is T4", "T1 isn't a docs-only task",
                     "T1 was never docs-only", "T1 cannot be docs-only", "T1 is not just docs-only",
                     "T1 has one docs-only finding left", "T1 is hardly docs-only", "if T1 is docs-only, no review",
                     "T1: the docs-only part is merged, the code is in review", "T1 is docs-only?", "T1 docs-only part",
                     "T1 is docs-only (not the script)", "T1 is docs-only, but for one script", "T1 or T4 is docs-only",
                     "nobody said T1 is docs-only", "not docs-only: T1", "docs-only: T1 no", "docs-only: T1?",
                     "docs-only: T4, not T1", "T1 is mostly docs-only", "after T1 docs-only: T4",
                     "T1 is docs-only (half of it)", "T1 is docs-only, no review yet"):
            with self.subTest(note):
                self.asked("T1 passed", gate() + f"- {ago(5)} {note}\n", rows=rows)
        self.asked("T1 passed", gate() + f"- {ago(5)} T1 is docs-only\n- {ago(4)} T1 is no longer docs-only\n", rows=rows)
        self.quiet(REVIEW, gate() + f"- {ago(5)} T1 is not docs-only\n- {ago(4)} T1 is docs-only\n", rows=rows)

    def test_docs_only_said_in_the_row(self):
        for title, want in (("Docs-only: hand-off text", False), ("docs-only change of the guide", False), ("No code: docs-only", False),
                            ("isn't a docs-only task", True), ("never docs-only", True), ("the docs-only part is left", True),
                            ("not just docs-only", True)):
            with self.subTest(title):
                rows = f"| T1 | {title} | review | 0 |\n"
                if want:
                    self.asked("T1 passed", gate(), rows=rows)
                else:
                    self.quiet(REVIEW, gate(), rows=rows)

    def test_a_task_only_mentioned_before_the_gate_did_not_pass_it(self):
        rows = "".join(f"| {name} | x | {status} | 0 |\n" for name, status in (
            ("T1", "in progress"), ("T2", "todo"), ("T3", "todo"), ("FR-A", "in progress"), ("FR-B", "in progress")))
        for note, want in (
                ("T1 DONE by its report, T2 can start next, DONE gate ok", "T1 passed"),
                ("T1 DONE, T2 and T3 can start next, DONE gate ok", "T1 passed"),
                ("FR-A round 1 (with FR-B items 3, 4) DONE gate ✓", "FR-A passed"),
                ("T1 merged, T2 DONE gate ok", "T2 passed"),
                ("T1 merged, T2 DONE, DONE gate ok", "T2 passed"),
                ("T2 can start next, DONE gate ok", "T2 passed"),
                ("round 1 (FR-B) DONE gate ✓", "FR-B passed")):
            with self.subTest(note):
                self.asked(want, f"- {ago(9)} {note}\n", rows=rows)
        root, _, lead = lead_run("test-speed-noted", rows)
        gs.write(os.path.join(root, ".ai-dev-team/workspace/04_dev_T2.md"), "# T2\n")
        board = os.path.join(root, ".ai-dev-team/workspace/02_tasks.md")
        gs.write(board, gs.read(board) + f"\n- {ago(9)} T1 merged, T2 built too, DONE gate ok\n")
        forget("test-speed-noted")
        self.assertIn("T2 passed", stop(lead), "a todo row with developer notes was built")

    def test_holds_routes_and_odd_rows(self):
        hold = f"- {ago(40)} T1 blocked: needs user\n"
        self.quiet(REVIEW, gate(minutes=50) + hold)
        self.asked(REVIEW, hold + f"- {ago(30)} user answered T1, goes on\n" + gate())
        light = f"- {ago(30)} T1 route: light tier\n" + gate()
        self.quiet(REVIEW, light, [(QC, "QC T1", "x", True)])
        self.asked(REVIEW, light)
        self.asked(REVIEW, "\n| ID | Covers |\n|---|---|\n| T1 | AC-1 |\n\n" + gate())
        for row in ("T1 [security]", "T1 (security)", "T1 security", "T1 / T2"):
            with self.subTest(row):
                _, _, lead = lead_run("test-speed-odd", T1.replace("T1", row) + "\n## Notes\n" + gate())
                forget("test-speed-odd")
                got = [stop(lead) for _ in range(4)]
                self.assertLessEqual(sum(REVIEW in one for one in got), 1, got)
                self.assertEqual(REVIEW in got[0], "[" in row or "(" in row, got[0])


class VerifierTests(EndCase):
    """One verifier per task, which sends the failing parts of its review while it goes on testing the others."""

    def run_of(self, agents, messages=(), notes="", rows=T1, **names):
        """What the Stop check says of agents as (kind, description, running, began, seen) in minutes ago, and of the
        leader's messages as (agent, text, minutes ago); `names` gives each named agent its spawn."""
        _, tr, lead = lead_run("test-verifier", rows + "\n## Notes\n" + notes)
        for n, (kind, description, running, began, seen) in enumerate(agents):
            agent = os.path.join(os.path.dirname(tr), f"lead/subagents/agent-v{n}")
            gs.write(agent + ".meta.json", gs.jdump({
                "agentType": kind, "description": description, "requestShape": "background", "finished": not running,
                "toolUseId": f"call{n}"}))
            gs.write(agent + ".jsonl", gs.agent_log(began, description))
            os.utime(agent + ".jsonl", (time.time() - seen * 60,) * 2)

        def call(at, **block):
            return gs.jline({"type": "assistant", "timestamp": gs.iso(time.time() - at * 60), "message": {
                "content": [{"type": "tool_use", **block}]}})

        calls = [call(90, name="Agent", id=spawn, input={"name": name}) for name, spawn in names.items()]
        calls += [call(at, name="SendMessage", input={"to": to if isinstance(to, str) else f"v{to}", "message": text})
                  for to, text, at in messages]
        gs.write(tr, gs.first_prompt(360) + gs.skill_load() + "".join(calls) + gs.usage(40))
        return stop(lead)

    def test_one_verifier_satisfies_the_checks_with_and_without_prefix(self):
        for kind in (gs.VERIFIER, "verifier"):
            for description in ("Verify T1", "Re-check T1", "T1 checks", "Verify T1 list, group api"):
                for running in (True, False):
                    with self.subTest(kind=kind, description=description, running=running):
                        self.quiet(REVIEW, gate(), [(kind, description, "x", running)], rows=T1)
            self.quiet("COST-19", "", [OTHER, (kind, "Prepare T2", "x", False)])
            self.asked("COST-19", "", [OTHER, (kind, "Prepare T1", "x", False)])
        self.asked(REVIEW, gate(), [("other:verifier", "Verify T1", "x", True)], rows=T1)

    def test_a_mode_that_verifies_no_code_is_no_verdict(self):
        for description in ("Prepare T1", "Plan review T1", "Threat model", "Final review security", "Full audit",
                            "Sign-off"):
            with self.subTest(description):
                self.asked(REVIEW, gate(), [(gs.VERIFIER, description, "x", True)], rows=T1)
                if not description.startswith("Prepare"):
                    self.asked("COST-19", "", [OTHER, (gs.VERIFIER, description, "x", True)])
        self.quiet(REVIEW, gate(), [(gs.VERIFIER, "Final checks of T1", "Verify T1 after the final review", True)],
                   rows=T1)
        self.asked(REVIEW, gate(), [(gs.VERIFIER, "T1 checks", "Mode: Prepare T1", True)], rows=T1)

    def test_variables_before_the_mode_of_a_brief(self):
        lines = "export TEAM_BIN=/a/b TEAM_WS=" + "/c" * 400
        for before in (lines + "\n", "`" + lines + "`\n\n", "```bash\n" + lines + "\nexport X=1\n```\n"):
            with self.subTest(before[:12]):
                self.asked(REVIEW, gate(), [(gs.VERIFIER, "T1 check set", before + "Prepare T1", True)], rows=T1)
                self.quiet(REVIEW, gate(), [(gs.VERIFIER, "T1 check set", before + "Verify T1", True)], rows=T1)
        self.quiet(REVIEW, gate(), [(gs.VERIFIER, "T1 checks", "Export the list of T1\nPrepare T1", True)], rows=T1)

    def test_a_message_without_a_mode_keeps_one_that_verifies_no_code(self):
        dev, built = (DEV, "Build T1", False, 60, 12), gate(minutes=11)
        drafts = (1, "Read the drafts of T1 against the plan", 10)
        for mode in ("Plan review T1", "Threat model T1", "Sign-off T1"):
            with self.subTest(mode):
                agents = [dev, (gs.VERIFIER, mode, True, 58, 1)]
                self.assertIn(REVIEW, self.run_of(agents, [drafts], built))
                self.assertIn(REVIEW, self.run_of(agents, [drafts, (1, "And those of the list", 9)], built))
                self.assertNotIn(REVIEW, self.run_of(agents, [drafts, (1, "Verify T1", 9)], built))
                self.assertNotIn(REVIEW, self.run_of(agents, [(1, "T1 is built: verify it now", 9)], built))
        self.assertNotIn(REVIEW, self.run_of(
            [dev, (gs.VERIFIER, "Verify T1", True, 58, 1)], [drafts], built), "one that verifies goes on verifying")

    def test_a_mode_word_inside_a_sentence_starts_no_verifying(self):
        agents, built = [(DEV, "Build T1", False, 60, 12), (gs.VERIFIER, "Plan review T1", True, 58, 1)], gate(minutes=11)
        for said in (
                "Read the drafts of T1 and review them against the plan", "The qc's drafts of T1 are ready: read them",
                "Here is the review of T1's drafts", "Review the drafts of T1 against the plan", "Verify the plan of T1",
                "Read the drafts of T1, then verify them against the plan", "You need not verify T1 itself",
                "Read what the verifier will use to verify T1", "Do not verify T1 yet; read its drafts",
                "Once T1 is built, verify it", "The list of T1 has a gap. Re-check the plan for it", "Verify T1's drafts",
                "Start verifying the plan of T1", "Re-verify the drafts of T1", "T1 is not built - read its drafts",
                "Verifying T1 starts after the build", "Once T1 is DONE - verify it"):
            with self.subTest(said):
                self.assertIn(REVIEW, self.run_of(agents, [(1, said, 9)], built))
        for said in (
                "Re-check T1", "recheck T1 now", "Review T1", "T1 is DONE on task/t1. Verify it against the plan",
                "T1 is DONE, now verify it", "Thanks. Please verify T1", "Plan read, thanks.\n- Verify the code of T1",
                "Review the code of T1", "Mode: Verify T1", "T1 is built; go on and verify it",
                "T1 is DONE - verify it", "T1 is DONE \u2014 verify it", "T1 is DONE \u2013 re-check it", "Re-verify T1",
                "Start verifying T1", "Start verifying T1, its diff is on task/t1", "Verify T1: drafts are in place"):
            with self.subTest(said):
                self.assertNotIn(REVIEW, self.run_of(agents, [(1, said, 9)], built))

    def test_prepare_verify_and_re_check_by_one_agent(self):
        dev, prepared = (DEV, "Build T1", False, 60, 12), (gs.VERIFIER, "Prepare T1", False, 58, 50)
        built = gate(minutes=11)
        self.assertIn(REVIEW, self.run_of([dev, prepared], notes=built))
        self.assertIn(REVIEW, self.run_of([dev, prepared], [(1, "PLAN_PASS T1", 45)], built))
        self.assertIn(REVIEW, self.run_of([dev, prepared], [(1, "Prepare T1: one more flow", 5)], built))
        self.assertNotIn(REVIEW, self.run_of([dev, prepared], [(1, "Verify T1", 10)], built))
        self.assertNotIn(REVIEW, self.run_of([dev, prepared], [(1, "T1 is done at abc, its checks are prepared", 10)],
                                             built))
        fixed = gate(minutes=40) + f"- {ago(5)} T1 fix DONE gate \u2713\n"
        dev = (DEV, "Build T1", False, 90, 6)
        verified = (gs.VERIFIER, "Prepare T1", False, 88, 20)
        first = (1, "Verify T1", 39)
        self.assertIn(REVIEW, self.run_of([dev, verified], [first, (0, "Fix T1", 19)], fixed))
        self.assertNotIn(REVIEW, self.run_of([dev, verified], [first, (0, "Fix T1", 19), (1, "Re-check T1", 4)], fixed))

    def test_an_interim_list_is_no_verdict_and_a_verdict_no_interim_list(self):
        built = gate(minutes=40)
        fixed = built + f"- {ago(5)} T1 fix DONE gate \u2713\n"
        # the developer works on the list while the verifier tests the other parts
        at_work = (gs.VERIFIER, "Verify T1", True, 39, 1)
        self.assertNotIn(REVIEW, self.run_of([(DEV, "Build T1", True, 90, 1), at_work], [(0, "Fix T1", 30)], built))
        # the fix is in, the verifier still runs
        self.assertNotIn(REVIEW, self.run_of([(DEV, "Build T1", False, 90, 6), at_work], [(0, "Fix T1", 30)], fixed))
        # it ended after the fix came in, without having been told of it
        ended = (gs.VERIFIER, "Verify T1", False, 39, 2)
        agents = [(DEV, "Build T1", False, 90, 6), ended]
        self.assertIn(REVIEW, self.run_of(agents, [(0, "Fix T1", 30)], fixed))
        self.assertNotIn(REVIEW, self.run_of(agents, [(0, "Fix T1", 30), (1, "Re-check T1", 4)], fixed))

    def test_an_ended_verifier_counts_from_its_own_start(self):
        dev, built = (DEV, "Build T1", False, 90, 12), gate(minutes=11)
        for kind, description in ((gs.VERIFIER, "Verify T1"), (gs.VERIFIER, "T1 checks"), (REVIEWER, "Review T1")):
            with self.subTest(kind=kind, description=description):
                self.assertNotIn(REVIEW, self.run_of([dev, (kind, description, False, 10, 3)], [], built))
        self.assertIn(REVIEW, self.run_of([dev, (gs.VERIFIER, "Verify T1", False, 30, 3)], [], built))

    def test_a_task_that_a_message_only_mentions_gets_no_verifier_by_it(self):
        rows, built = T1 + "| T2 | form | review | 0 |\n", gate(minutes=11)
        builds = [(DEV, "Build T1", False, 90, 12), (DEV, "Build T2", False, 90, 12)]
        prepared, at_work = (gs.VERIFIER, "Prepare T2", False, 80, 60), (gs.VERIFIER, "Verify T2", True, 10, 1)
        for text in ("Verify T2: commit abc1234. T1 is built too, its files are not yours",
                     "Verify T2 (T1 is built too)", "Verify T2, T1 is built too", "Verify T2 and the API of T1",
                     "Verify now, T1 is committed at abc1234", "Re-check: T1 is merged", "Re-check against the API of T1",
                     "T1 is committed at abc1234, take it in", "PLAN_PASS T2: T1 is done"):
            for other in (prepared, at_work):
                with self.subTest(text=text, other=other):
                    self.assertIn("2): T1 passed", self.run_of([*builds, other], [(2, text, 5)], built, rows))
        for text in ("Verify T1: commit abc1234", "**Verify T1**", "Mode: Verify T1", "Verify the fix of T1",
                     "Verify T2 and T1", "Verify T2 (abc1234), T1 (abc1235)", "Re-check T1, round 1"):
            with self.subTest(text):
                self.assertNotIn(REVIEW, self.run_of([*builds, prepared], [(2, text, 5)], built, rows))

    def test_a_message_about_another_task_leaves_a_verifier_as_it_was(self):
        rows, fixed = T1 + "| T2 | form | review | 0 |\n", gate(minutes=40) + f"- {ago(5)} T1 fix DONE gate \u2713\n"
        dev, fix = (DEV, "Build T1", False, 90, 6), (0, "Fix T1", 20)
        for text in ("T2 is committed at abc1234, go on", "Verify T2", "Plan review T2", "Re-check it, T2 is merged"):
            with self.subTest(text):
                self.assertNotIn(REVIEW, self.run_of(
                    [dev, (gs.VERIFIER, "Verify T1", True, 39, 1)], [fix, (1, text, 3)], fixed, rows))
        for first in ((gs.VERIFIER, "Verify T1", False, 39, 2), (gs.VERIFIER, "Prepare T1", False, 39, 2),
                      (gs.VERIFIER, "Prepare T1", True, 39, 2)):
            with self.subTest(first):
                self.assertIn(REVIEW, self.run_of([dev, first], [fix, (1, "T2 is committed, go on", 3)], fixed, rows))

    def test_a_mention_does_not_answer_the_prepare_check(self):
        rows = T1.replace("review", "in progress") + "| T2 | form | in progress | 0 |\n"
        agents = [(DEV, "Build T1", True, 90, 1), (DEV, "Build T2", True, 90, 1),
                  (gs.VERIFIER, "Prepare T2", False, 80, 60)]
        for text in ("T1 is committed at abc1234", "Prepare T2: one more flow. T1 waits"):
            with self.subTest(text):
                self.assertIn("T1 is being built", self.run_of(agents, [(2, text, 5)], rows=rows))
        self.assertNotIn("COST-19", self.run_of(agents, [(2, "Prepare T1", 5)], rows=rows))

    def test_a_plan_verdict_leaves_a_verifier_as_it_was(self):
        fixed = gate(minutes=40) + f"- {ago(5)} T1 fix DONE gate \u2713\n"
        dev, fix = (DEV, "Build T1", False, 90, 6), (0, "Fix T1", 20)
        for verdict in ("PLAN_PASS T1: write the specs", "PLAN_FAIL T1: two criteria are missing", "T1: PLAN_PASS"):
            for at in (30, 3):
                with self.subTest(verdict=verdict, at=at):
                    told = [fix, (1, verdict, at)]
                    self.assertNotIn(REVIEW, self.run_of([dev, (gs.VERIFIER, "Verify T1", True, 39, 1)], told, fixed))
                    for running in (True, False):
                        prepared = (gs.VERIFIER, "Prepare T1", running, 39, 1)
                        self.assertIn(REVIEW, self.run_of([dev, prepared], told, fixed))

    def test_a_message_to_the_name_of_a_verifier_reaches_it(self):
        agents = [(DEV, "Build T1", False, 90, 12), (gs.VERIFIER, "Prepare T1", False, 80, 3)]
        told, built = [("checker", "Verify T1", 10)], gate(minutes=11)
        self.assertNotIn(REVIEW, self.run_of(agents, told, built, checker="call1"))
        self.assertIn(REVIEW, self.run_of(agents, told, built, checker="call0"))
        self.assertIn(REVIEW, self.run_of(agents, told, built))

    def test_two_verifiers_on_one_task_and_old_agents_beside_a_new_one(self):
        two = [(gs.VERIFIER, "Verify T1 group api", "x", True), (gs.VERIFIER, "Verify T1 group web", "x", False)]
        self.quiet(REVIEW, gate(), two, rows=T1)
        for old in ((REVIEWER, "Review T1", "x", True), (QC, "QC T1", "x", True), ("reviewer", "Review T1", "x", True),
                    ("qc", "QC T1", "x", True)):
            with self.subTest(old):
                self.quiet(REVIEW, gate(), [old], rows=T1)
                self.quiet(REVIEW, gate(), [old, (gs.VERIFIER, "Verify T1", "x", True)], rows=T1)
                self.quiet("COST-19", "", [OTHER, (old[0], "Prepare QC T2", "x", False)] if "qc" in old[0] else [old])
        for cell in ("review", "fix", "in progress"):
            for file in ("05_qc_T1.md", "05_review_T1.md"):
                with self.subTest(cell=cell, file=file):
                    self.quiet(REVIEW, f"- {ago(9)} T1 verdicts in {file}\n" + gate(minutes=10),
                               [(REVIEWER, "Review T1", "x", False, 5), (QC, "Prepare QC T1", "x", False, 30)],
                               rows=T1.replace("review", cell))

    def test_a_missing_verifier_is_asked_once_per_round(self):
        _, _, lead = lead_run("test-verifier-once", T1 + "\n## Notes\n" + gate())
        got = [stop(lead) for _ in range(3)]
        self.assertEqual([REVIEW in one for one in got], [True, False, False], got)
        self.assertIn("`Re-check T1`", got[0])
        self.assertNotIn("still tests", got[0], "a re-check waits for the final line")


if __name__ == "__main__":
    unittest.main()
