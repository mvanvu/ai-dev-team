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


def stop(lead):
    return gs.in_process(gs.with_(lead, {"hook_event_name": "Stop", "last_assistant_message": "On it."}))


class SpeedTests(gs.GuardCase):
    def end(self, notes="", agents=(), rows=ROWS, **extra):
        return gs.turn_end("test-speed", rows, notes, [*agents], extra)

    def asked(self, mark, *args, **kw):
        got = self.end(*args, **kw)
        self.assertIn(mark, got, (args, kw))
        return got

    def quiet(self, mark, *args, **kw):
        self.assertNotIn(mark, self.end(*args, **kw), (args, kw))

    def test_a_built_row_gets_its_review_at_once(self):
        for agents in ([], [OTHER], [PREPARE], [OTHER, PREPARE], [(QC, "Prepare QC T1", "x", True)],
                       [(DEV, "Build T1", "x", False)], [OTHER, (REVIEWER, "Review T2", "reads the kit of T1", True)],
                       [OTHER, (QC, "QC T1", "runs the check set", True)]):
            with self.subTest(agents):
                got = self.asked(REVIEW, gate(), agents)
                self.assertIn("T1 review waits: <reason>", got)
        self.asked(REVIEW, "")
        fresh = T1.replace("review", "in progress")
        for note in (gate(), f"- {ago(5)} T1 DONE by its report, DONE gate ok\n",
                     f"- {ago(5)} T1 round 1 DONE gate passed; review waits for T2\n",
                     f"- {ago(5)} DONE gate T1: ✓. Review after T2's half\n"):
            with self.subTest(note):
                self.asked(REVIEW, note, rows=fresh)
        for note in (f"- {ago(5)} DONE gate T1: sent back (no guard line)\n", f"- {ago(5)} DONE gate T1: ✗ no table\n",
                     gate() + f"- {ago(3)} T1 blocked by the stack\n", gate("T3"), ""):
            with self.subTest(note):
                self.quiet(REVIEW, note, rows=fresh)
        for status in ("todo (after T2)", "done", "blocked", "done (push held)", "review passed", "reviewed"):
            with self.subTest(status):
                self.quiet(REVIEW, "", rows=T1.replace("review", status))

    def test_two_halves_on_rows_of_their_own_are_reviewed_apart(self):
        rows = "| T1a | list, part 1 | review | 0 |\n| T1b | list, part 2 | in progress | 0 |\n"
        got = self.asked(REVIEW, gate("T1a"), [(DEV, "Build T1b", "the other half of T1a", True)], rows)
        self.assertIn("T1a passed", got)
        both = self.asked(REVIEW, gate("T1a") + gate("T1b"), [], rows.replace("in progress", "review"))
        self.assertIn("T1a, T1b passed", both)

    def test_a_review_of_this_round_is_enough_and_one_of_the_last_is_not(self):
        for agent in ((REVIEWER, "Review T1", "x", True), (REVIEWER, "Review T1", "x", False),
                      (REVIEWER, "Review the list", "Review T1", True), (QC, "Verify T1", "x", True),
                      ("general-purpose", "Review T1 and T2", "x", True), (DEV, "Fix T1 round 1", "x", True),
                      (REVIEWER, "Review the batch", "x", True)):
            with self.subTest(agent):
                self.quiet(REVIEW, gate(), [agent])
        old = (REVIEWER, "Review T1", "x", False, 60)
        self.asked(REVIEW, gate(), [old])
        self.quiet(REVIEW, "", [old])
        self.asked(REVIEW, gate(), [(REVIEWER, "Review the plan", "x", False, 60)])
        # a gate 24 h 20 min ago, its review five minutes after it
        day_old = [(DEV, "Build T1", "x", False, 1461), (REVIEWER, "Review T1", "x", False, 1455)]
        self.quiet(REVIEW, f"- {ago(20)} DONE gate T1: ✓\n", day_old)
        alone = f"- {ago(20)} T1 single-verifier: 2 files\n" + gate()
        self.quiet(REVIEW, alone, [(QC, "QC T1", "x", True)])
        self.asked("no qc in Verify mode", alone, [])
        self.asked("no qc in Verify mode", f"- {ago(30)} route: light tier\n" + gate(), [])

    def test_a_resumed_reviewer_counts_before_its_log_grows(self):
        root, tr, lead = gs.batch_run("test-speed-resume", T1 + "\n## Notes\n" + gate())
        agent = os.path.join(os.path.dirname(tr), "lead/subagents/agent-r1")
        gs.write(agent + ".meta.json", gs.jdump(
            {"agentType": REVIEWER, "description": "Review T1", "requestShape": "background", "finished": True}))
        gs.write(agent + ".jsonl", "{}\n")
        os.utime(agent + ".jsonl", (time.time() - 3600,) * 2)

        def sent_to(name):
            call = {"type": "assistant", "timestamp": gs.iso(time.time()), "message": {"content": [
                {"type": "tool_use", "name": "SendMessage", "input": {"to": name, "message": "Re-check T1"}}]}}
            gs.write(tr, gs.skill_load() + gs.jline(call) + gs.usage(40))
            forget("test-speed-resume")
            return stop(lead)

        self.assertIn(REVIEW, sent_to("another"))
        self.assertNotIn(REVIEW, sent_to("r1"))
        gs.write(os.path.join(root, ".ai-dev-team/workspace/05_review_T1.md"), "APPROVED")
        self.assertNotIn(REVIEW, sent_to("another"))

    def test_what_keeps_the_review_check_quiet(self):
        for note in ("T1 review waits: the shared build of T2", "T1 review (opus) started", "T1 review spawned at 10:00",
                     "T1 review (opus): CHANGES_REQUESTED, 2 major", "T1: the same reviewer re-checks",
                     "T1 own row: leftover — 3 findings", "held for user: T1 design", "T1 is docs-only"):
            with self.subTest(note):
                self.quiet(REVIEW, gate() + f"- {ago(5)} {note}\n")
        for note in ("T1 review waits:", "T1 review not started yet", "T2 review started", "T1 review starts after T2",
                     "T1 committed"):
            with self.subTest(note):
                self.asked(REVIEW, gate() + f"- {ago(5)} {note}\n")
        self.asked(REVIEW, gate(minutes=60) + f"- {ago(50)} T1 review started\n" + gate())
        self.quiet(REVIEW, gate("POLISH-ui"), rows="| POLISH-ui | x | review | 0 |\n")
        self.quiet(REVIEW, gate(), [OTHER], size=330)
        self.asked(REVIEW, gate(), [OTHER], size=270)
        for extra in ({"last_assistant_message": "🔄 next: T2"}, {"last_assistant_message": "⏳ waits"}, {"background_tasks": WORKFLOW},
                      {"session_id": "test-speed-plain"}, {"size": 270}):
            with self.subTest(extra):
                self.quiet(REVIEW, gate(), **extra)
        full = [(REVIEWER, f"Review T{n}", "x", True) for n in range(6, 10)]
        rows = ROWS + "".join(f"| T{n} | x | in progress | 0 |\n" for n in range(6, 10))
        self.quiet(REVIEW, gate(), full, rows)
        self.asked(REVIEW, gate(), full[1:], rows)

    def test_docs_and_batch_builds_have_no_review_to_start(self):
        root, _, lead = gs.batch_run("test-speed-batch", "")

        def end(tags, mode):
            gs.write(os.path.join(root, ".ai-dev-team/workspace/02_tasks.md"),
                     "| ID | Task | Tags | Status | Rounds |\n|---|---|---|---|---|\n| T1 | x | %s | review | 0 |\n" % tags)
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
        root, _, lead = gs.batch_run("test-speed-once", ROWS + notes)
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
        _, _, lead = gs.batch_run("test-speed-active", ROWS + notes)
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
                     "T4 DONE gate: accepted", "T4 DONE gate round 2: ok"):
            with self.subTest(note):
                self.asked("T4 passed", f"- {ago(9)} {note}\n", [], rows)
        for note in ("T1 DONE gate failed: guard ✓, rule table missing", "T1 DONE gate sent back, guard ✓, table open",
                     "DONE gate T1: guard ✓, table ✗", "T5 DONE gate ok"):
            with self.subTest(note):
                self.quiet(REVIEW, f"- {ago(9)} {note}\n", [], rows)
        self.quiet(REVIEW, gate() + f"- {ago(5)} T1 sent back: no table\n", [], rows)
        for status in ("review ✓", "review r1: passed", "review 2/3, approved", "in review (APPROVED)"):
            with self.subTest(status):
                self.quiet(REVIEW, "", rows=T1.replace("review", status))

    def test_holds_routes_and_odd_rows(self):
        hold = f"- {ago(40)} T1 blocked: needs user\n"
        self.quiet(REVIEW, hold)
        self.asked(REVIEW, hold + f"- {ago(30)} user answered T1, goes on\n" + gate())
        light = f"- {ago(30)} T1 route: light tier\n" + gate()
        self.quiet(REVIEW, light, [(QC, "QC T1", "x", True)])
        self.asked("no qc in Verify mode", light)
        self.asked(REVIEW, "\n| ID | Covers |\n|---|---|\n| T1 | AC-1 |\n\n" + gate())
        for row in ("T1 [security]", "T1 (security)", "T1 security", "T1 / T2"):
            with self.subTest(row):
                _, _, lead = gs.batch_run("test-speed-odd", T1.replace("T1", row) + "\n## Notes\n" + gate())
                forget("test-speed-odd")
                got = [stop(lead) for _ in range(4)]
                self.assertLessEqual(sum(REVIEW in one for one in got), 1, got)
                self.assertEqual(REVIEW in got[0], "[" in row or "(" in row, got[0])


if __name__ == "__main__":
    unittest.main()
