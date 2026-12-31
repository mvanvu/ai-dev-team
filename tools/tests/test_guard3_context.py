"""Guard cases: context limits of agents and the leader, the qc beside a build, Workflow runs."""
import json
import os
import shutil
import unittest

import guard_support as gs
from guard_support import guard

DEV, QC, BUILT = gs.DEV, gs.QC, gs.BUILT
HOOKS_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "hooks", "hooks.json")


def counted_file(name):
    path = os.path.join(os.environ["TMPDIR"], name)
    if os.path.exists(path):
        os.remove(path)


def launcher(switch="/tmp/none/switch.json"):
    os.environ["AI_DEV_TEAM_LAUNCHER"] = "1"
    os.environ["AI_DEV_TEAM_SWITCH"] = switch


def clear_env():
    for key in gs.ENV_KEYS:
        os.environ.pop(key, None)


def hooks_matchers():
    with open(HOOKS_JSON, encoding="utf-8") as handle:
        return json.load(handle)["hooks"]["PreToolUse"]


def agent_tool(kind, description, prompt):
    return {"tool_name": "Agent", "tool_input": {"subagent_type": f"ai-dev-team:{kind}", "model": "sonnet",
                                                 "description": description, "prompt": prompt}}


def workflow_tool(run):
    return {"tool_name": "Workflow", "tool_input": {"script": "x", "resumeFromRunId": run}}


class ContextLimitTest(gs.GuardCase):
    def test_a_workflow_agent_past_the_limit_returns_a_partial_result(self):
        tmp, lead = gs.sized_run("test-wf", 40)
        runs = os.path.join(tmp, "lead/subagents/workflows")
        gs.write(os.path.join(runs, "wf_1/journal.jsonl"), "{\"type\":\"launched\"}\n")
        gs.write(os.path.join(runs, "wf_2/agent-big.jsonl"), gs.usage(40) + gs.usage(286))
        gs.write(os.path.join(runs, "wf_2/agent-small.jsonl"), gs.usage(120))
        gs.write(os.path.join(tmp, "lead/subagents/agent-plain.jsonl"), gs.usage(286))

        def agent(name):
            return gs.bash(gs.with_(lead, {"agent_id": name, "agent_type": "ai-dev-team:reviewer"}), "git diff main")

        reason = gs.hook_reason(agent("big"))
        for part in ("COST-16", "286k", "notReviewed"):
            self.assertIn(part, reason)
        self.assertNotIn("HANDOVER T", reason)
        gs.expect_hook(agent("big"), False, "a workflow agent is refused once")
        gs.expect_hook(agent("small"), False, "a workflow agent under the limit")
        gs.expect_hook(agent("unknown"), False, "an agent without a transcript")
        self.assertIn("HANDOVER T", gs.hook_reason(agent("plain")))

    def sized_refusal(self, sid):
        tmp, lead = gs.sized_run(sid, 40)

        def refused(name, kind, size, folder="subagents"):
            gs.write(os.path.join(tmp, "lead", folder, f"agent-{name}.jsonl"), gs.usage(40) + gs.usage(size))
            who = gs.with_(lead, {"agent_id": name, **({"agent_type": kind} if kind else {})})
            return gs.hook_reason(gs.bash(who, "git diff main"))

        return tmp, lead, refused

    def test_a_developer_is_asked_once_early_to_go_on_or_split(self):
        tmp, lead, refused = self.sized_refusal("test-early")
        self.assertEqual(refused("d1", DEV, 140), "", "a developer under ~150k")
        gs.write(os.path.join(tmp, "lead/subagents/agent-d1.jsonl"), gs.usage(155))
        notes = gs.with_(lead, {"agent_id": "d1", "agent_type": DEV})
        gs.expect_hook(gs.with_(notes, gs.write_call(f"{tmp}/.ai-dev-team/workspace/04_dev_T1.md")), False,
                       "the notes write passes and uses up no refusal")
        early = refused("d1", DEV, 155)
        for part in ("COST-16", "155k", "past ~150k", "~240k", "SPLIT T<id>", "`## Hand-over`", "parts left",
                     "fix round", "Only this call was refused"):
            self.assertIn(part, early)
        self.assertNotIn("HANDOVER T", early)
        self.assertEqual(refused("d1", DEV, 260), "", "refused once, also when resumed later")
        self.assertIn("past ~290k", refused("d1", DEV, 295), "the early refusal does not use up the next one")
        self.assertIn("past ~290k", refused("d3", DEV, 295))
        self.assertEqual(refused("d3", DEV, 296), "", "one jump past two limits is one refusal")
        self.assertEqual(refused("w0", DEV, 155, "subagents/workflows/wf_1"), "", "no early check in a Workflow run")
        for name, kind in (("r1", "ai-dev-team:reviewer"), ("q1", QC), ("p1", "web-developer")):
            self.assertEqual(refused(name, kind, 155), "", f"no early check for {kind}")

    def test_a_developer_has_a_higher_limit_and_a_second_refusal(self):
        _, _, refused = self.sized_refusal("test-limit")
        first = refused("d1", DEV, 295)
        for part in ("COST-16", "295k", "past ~290k", "next step first", "`## Hand-over`", "HANDOVER T"):
            self.assertIn(part, first)
        self.assertEqual(refused("d1", DEV, 300), "", "refused once at the first limit")
        self.assertIn("past ~330k", refused("d1", DEV, 335))
        self.assertEqual(refused("d1", DEV, 340), "", "refused once at the second limit")
        self.assertIn("past ~330k", refused("d2", DEV, 335))
        self.assertEqual(refused("d2", DEV, 336), "", "one jump past both limits is one refusal")
        for name, kind in (("r1", "ai-dev-team:reviewer"), ("q1", QC), ("n1", None), ("p1", "web-developer"),
                           ("p2", "developer")):
            with self.subTest(kind=kind):
                self.assertIn("past ~250k", refused(name, kind, 260))
                self.assertEqual(refused(name, kind, 335), "", "one refusal only")
        in_run = refused("w1", DEV, 260, "subagents/workflows/wf_1")
        self.assertIn("past ~250k", in_run)
        self.assertIn("notReviewed", in_run)
        self.assertEqual(refused("w1", DEV, 335, "subagents/workflows/wf_1"), "", "one refusal only")

    def test_a_running_workflow_holds_the_hand_off(self):
        tmp, lead = gs.sized_run("test-wf-stop", 270)
        switch_file = os.path.join(tmp, "switch.json")
        launcher(switch_file)

        def stop(status, text):
            return gs.in_process(gs.with_(lead, {
                "hook_event_name": "Stop", "last_assistant_message": text, "background_tasks": [
                    {"id": "b1", "type": "shell", "status": "running", "description": "dev server"},
                    {"id": "w1", "type": "workflow", "status": status, "name": "dev-team-final-review"}]}))

        held = stop("running", "🔄 handing off; next: T7")
        self.assertIn("dev-team-final-review", held)
        self.assertFalse(os.path.exists(switch_file), held)
        waiting = stop("running", "the final review runs")
        self.assertIn("no checkpoint", waiting)
        self.assertNotIn("past ~250k", waiting)
        queued = stop("pending", "🔄 handing off; next: T7")
        self.assertIn("dev-team-final-review", queued)
        self.assertFalse(os.path.exists(switch_file), queued)
        self.assertIn("past ~250k", stop("completed", "the final review is in"))
        stop("completed", "🔄 handing off; next: T7")
        self.assertTrue(os.path.exists(switch_file))
        clear_env()

    def test_a_leader_past_the_limit_starts_no_new_work(self):
        workflow, resumed = workflow_tool(""), workflow_tool("wf_1")
        new_task = agent_tool("developer", "Build T7 export", "Implement T7; notes 04_dev_T7.md; reads 04_dev_T3.md")
        _, lead = gs.sized_run("test-new-270", 270)

        def call(who, tool):
            return gs.in_process(gs.with_(who, tool))

        self.assertEqual(call(lead, new_task), "", "no launcher: nothing can hand off")
        self.assertEqual(call(lead, workflow), "", "no launcher: nothing can hand off")
        launcher()
        denied = call(lead, new_task)
        for part in ("T7", "270k", "deny"):
            self.assertIn(part, denied)
        self.assertIn("deny", call(lead, agent_tool("developer", "T7-resume", "x")))
        self.assertIn("deny", call(lead, workflow))
        for label, tool in (
            ("fix round", agent_tool("developer", "Fix T3 round 2", "go on from 04_dev_T3.md")),
            ("fix round naming a new row later", agent_tool("developer", "Fix T3 before T7", "04_dev_T3.md")),
            ("review", agent_tool("reviewer", "Review T3", "x")),
            ("qc", agent_tool("qc", "QC T3", "x")),
            ("an ID the board does not hold", agent_tool("developer", "HTTP2 probe for M9", "x")),
            ("no ID", agent_tool("developer", "UI design", "x")),
            ("the header of the ID column", agent_tool("developer", "ID column fix T3", "04_dev_T3.md")),
            ("a cell of another table", agent_tool("developer", "server fix for T3", "04_dev_T3.md")),
            ("a resumed Workflow run", resumed),
        ):
            with self.subTest(label):
                self.assertEqual(call(lead, tool), "")
        _, small = gs.sized_run("test-new-240", 240)
        self.assertEqual(call(small, new_task), "")
        self.assertEqual(call(small, workflow), "")
        tmp, drained = gs.sized_run("test-new-330", 330)
        old = os.path.join(tmp, "repo/.ai-dev-team/workspace/02_tasks-old.md")
        gs.write(old, gs.BOARD + "| P1 | a | done | 0 |\n")
        gs.ago(old, 60)
        self.assertIn("~320k", call(drained, agent_tool("qc", "QC T3", "x")))
        self.assertIn("~320k", call(drained, workflow))
        os.remove(old)
        gs.write(os.path.join(tmp, "repo/.ai-dev-team/workspace_20250101-1000/02_tasks.md"), "x")
        self.assertIn("~320k", call(drained, agent_tool("qc", "QC T3", "x")), "with an archive left too")
        self.assertEqual(call(drained, resumed), "", "only this session can resume its run")

        _, hotfix = gs.sized_run("test-new-hotfix", 270)

        def prompt(text):
            return gs.in_process(gs.with_(hotfix, {"hook_event_name": "UserPromptSubmit", "prompt": text}))

        prompt("hotfix: the button label")
        self.assertTrue(
            call(hotfix, new_task) == "" and call(hotfix, workflow) == "",
            "no Stop reminder comes in a hotfix, so nothing would lift the refusal")
        prompt("hotfix off")
        self.assertIn("deny", call(hotfix, new_task))

        nudge = gs.in_process(gs.with_(lead, {"hook_event_name": "Stop", "last_assistant_message": "T3 merged"}))
        self.assertIn("past ~250k", nudge)
        self.assertIn("`references/hand-off.md`", nudge)
        self.assertTrue(
            call(lead, new_task) == "" and call(lead, workflow) == "",
            "after the reminder the leader may go on, so a session never stalls")
        clear_env()
        matcher = hooks_matchers()[0]["matcher"]
        self.assertIn("Workflow", matcher.split("|"), matcher)

    def test_a_draining_leader_still_resumes_its_agents(self):
        launcher()
        for sid, size in (("test-send-270", 270), ("test-send-330", 330)):
            with self.subTest(size=size):
                tmp, lead = gs.sized_run(sid, size)
                counted_file(f"ai-dev-team-context-{sid}-big")
                message = {"tool_name": "SendMessage", "tool_input": {"to": "a1", "message": "QC T3"}}
                self.assertEqual(gs.in_process(gs.with_(lead, message)), "", f"{size}k")
                build = {"tool_name": "Agent", "tool_input": {
                    "subagent_type": DEV, "model": "sonnet", "description": "Build T7", "prompt": "x"}}
                denied = gs.in_process(gs.with_(lead, build))
                for part in ("First, a task that is built or in review", "SendMessage is not refused",
                             "~290k tokens for a developer, ~250k", "`resume:`", "`references/hand-off.md`"):
                    self.assertIn(part, denied)
                for hole in ("{resume}", "{bin}", "{root}"):
                    self.assertNotIn(hole, denied)
                gs.write(os.path.join(tmp, "lead/subagents/agent-ok.jsonl"), gs.usage(90))
                gs.write(os.path.join(tmp, "lead/subagents/agent-big.jsonl"), gs.usage(260))

                def resumed(name):
                    return gs.in_process(gs.bash(gs.with_(lead, {"agent_id": name, "agent_type": QC}), "git diff main"))

                self.assertEqual(resumed("ok"), "", f"a resumed agent works on in a leader of {size}k")
                self.assertIn("HANDOVER T", resumed("big"), "one past its own limit hands over")
        clear_env()
        for entry in hooks_matchers():
            names = entry.get("matcher", "*")
            self.assertNotEqual(names, "*")

    def test_clean_up_and_context_checks_hold_on_the_same_calls(self):
        tmp, lead = gs.sized_run("test-both", 270)
        launcher(os.path.join(tmp, "switch.json"))
        closing = os.path.join(tmp, "repo/.ai-dev-team/closing")
        os.makedirs(closing, exist_ok=True)

        def call(tool):
            return gs.in_process(gs.with_(lead, tool))

        def spawn(kind, description):
            return call(agent_tool(kind, description, "x"))

        def workflow(run):
            return call(workflow_tool(run))

        for kind, description in (("reviewer", "Review T3"), ("developer", "Build T7")):
            self.assertIn("closing", spawn(kind, description), f"an unfinished close comes first: {description}")
        self.assertIn("closing", workflow(""))
        self.assertEqual(workflow("wf_1"), "")
        os.rmdir(closing)
        self.assertIn("past ~250k", workflow(""))
        self.assertEqual(workflow("wf_1"), "")
        self.assertEqual(spawn("reviewer", "Review T3"), "")
        self.assertIn("past ~250k", spawn("developer", "Build T7"))

        def report(status, again):
            return call({"hook_event_name": "Stop", "last_assistant_message": "🏁 Done", "stop_hook_active": again,
                         "background_tasks": [{"id": "w1", "type": "workflow", "status": status,
                                               "name": "dev-team-final-review"}]})

        early = report("running", False)
        self.assertIn("no checkpoint", early)
        self.assertNotIn("end-clean", early)
        for again in (False, True):
            ended = report("completed", again)
            self.assertIn("end-clean", ended)
            self.assertNotIn("past ~250k", ended)
        clear_env()


class QcBesideBuildTest(gs.GuardCase):
    def test_a_task_in_build_has_its_qc_prepare_beside_it(self):
        build = (DEV, "Build T1", "Implement T1", True)

        def asked(label, notes, agents):
            got = gs.turn_end("test-prep", BUILT, notes, agents, {})
            self.assertTrue("COST-19" in got and "Phase 4 step 1" in got, f"{label}: {got}")
            self.assertTrue("slot: <reason>" in got and "no checkpoint" not in got, f"{label}: {got}")
            return got

        self.assertIn("T1 is being built and has", asked("no qc", "", [build]))
        asked("the qc of another task", "", [build, (QC, "Prepare QC T2", "reads the contract of T1", True)])
        asked("a sign-off qc", "", [build, (QC, "Sign-off", "the whole run", False)])
        for note in (
            "T1 dev spawned 1/5, qc after DONE", "T1 dev spawned, model sonnet, disk 90 G", "T1 qc not spawned yet",
            "T1 is not single-verifier", "T1 light theme first", "Route: full; not light tier",
            "one light tier task may come", "Route: T2 light tier", "T1 dev spawned; qc starts after DONE",
            "T1 qc will start at DONE", "T1 qc is spawned when the dev is done", "T1 qc runs once the dev is done",
            "T1 brief prepared, dev spawned", "route: feature, not on the light tier", "route: T9 light tier",
            "Route: light, small change T9",
        ):
            with self.subTest(note=note):
                asked(note, f"- 10:00 {note}", [build])
        asked("a marker of another task", "- 10:00 T2 single-verifier: small\n- 10:01 T1-b no qc slot: 4/4", [build])
        asked("a suffix after the ID", "", [(DEV, "T1-resume", "Implement T1", True)])
        both = asked("two tasks", "", [build, (DEV, "Implement T2", "x", True)])
        self.assertIn("T1, T2 are being built and have", both)
        self.assertIn("Prepare QC T1", both)

        def passes(label, rows, notes, agents, extra):
            with self.subTest(label):
                self.assertEqual(gs.turn_end("test-prep", rows, notes, agents, extra), "")

        def ok(label, notes, agents):
            passes(label, BUILT, notes, agents, {})

        ok("its qc prepares", "", [build, (QC, "Prepare QC T1", "x", True)])
        ok("its qc prepared and ended", "", [build, (QC, "Prepare T1", "x", False)])
        ok("the brief names the task", "", [build, (QC, "Prepare the checks", "Prepare T1", False)])
        ok("a qc of an unknown task", "", [build, (QC, "Prepare the checks", "x", False)])
        ok("the board names its qc", "- 10:00 T1 dev + qc prepare spawned, model sonnet", [build])
        ok("single verifier", "- 10:00 T1 single-verifier: 2 files, one module", [build])
        ok("no slot", "- 10:00 T1 no qc slot: 4/4 verifiers run", [build])
        ok("a row of the leftover batch", "- 10:00 T1 own row: leftover — 4 findings in src/api", [build])
        asked("another late row", "- 10:00 T1 own row: blocker — sign-in fails", [build])
        asked("a word that only starts like a reason", "- 10:00 T1 own row: leftover-like — x", [build])
        below = "- 10:00 T1 done\n\n| T8 | list | in progress | 0 |\n"
        self.assertIn("T8 is being built", asked("a row below a note", below, [(DEV, "Build T8", "x", True)]))
        polish = BUILT + "| POLISH-ui | x | in progress | 0 |\n"
        passes("a POLISH row", polish, "", [(DEV, "Implement POLISH-ui", "x", True)], {})
        for note in (
            "T1 PREPARED (8 files, 14 cases)", "T1 qc prepared and waits for DONE",
            "T1 qc PLAN_READY, reviewer reads it", "T1 dev and qc (prepare) spawned at 09:00",
            "T1 spawned: dev (sonnet), qc (sonnet)", "T1 qc already prepared",
            "T1 small low-risk: qc Verify at DONE", "Route: light, small change", "Route: small change, light tier",
            "T1 qc prepared, reviewer not spawned yet", "T1 qc spawned at 09:00", "T1 dev builds; qc runs beside it",
            "Route: layout complaint, light tier",
        ):
            ok(note, f"- 10:00 {note}", [build])
        ok("a developer that ended", "", [(DEV, "Build T1", "x", False)])
        ok("no task named", "", [(DEV, "Build the list", "Implement T1", True)])
        ok("two tasks named", "", [(DEV, "Build T1 like T2", "x", True)])
        ok("an ID the board does not hold", "", [(DEV, "Build T9", "x", True)])
        ok("a reviewer alone", "", [("ai-dev-team:reviewer", "Review T1", "x", True)])
        for description in ("Fix T1 round 1", "Quick pass T1", "UI design T1", "T1 env setup", "T1 docs",
                            "Escalation T1"):
            ok(description, "", [(DEV, description, "x", True)])
        ok("the brief names another mode", "", [(DEV, "T1 list", "Mode: Fix T1. Findings: x", True)])
        review = (QC, "Verify T9", "x", True)
        ok("no verifier slot", "", [build, review, ("ai-dev-team:reviewer", "Review T8", "x", True),
                                    ("general-purpose", "research", "x", True),
                                    ("ai-dev-team:reviewer", "Review T7", "x", True)])
        for rows in ("| T1 | list | review | 0 |\n", "| T1 | list | in progress | 1 |\n",
                     "| T1 | a | b | in progress | 0 |\n"):
            passes(rows, rows, "", [build], {})
        ok("an environment brief", "", [(DEV, "T1 list", "Environment task T1", True)])
        ok("a docs brief", "", [(DEV, "T1 list", "Mode: docs", True)])
        checked = gs.turn_end("test-prep", "| T1 | qc runs the flow | todo | 0 |\n", "", [build], {})
        self.assertIn("COST-19", checked, "a row speaks only through the single-verifier marker")
        passes("a single-verifier row", "| T1 | list (single-verifier) | todo | 0 |\n", "", [build], {})
        workflow = [{"id": "w1", "type": "workflow", "status": "running", "name": "final"}]
        for label, extra in (
            ("a stop already sent back", {"stop_hook_active": True}),
            ("a hand-off", {"last_assistant_message": "🔄 next: T2"}),
            ("a report", {"last_assistant_message": "🏁 Done"}),
            ("a Workflow run", {"background_tasks": workflow}),
            ("a leader that may spawn nothing", {"size": 330}),
            ("another session", {"session_id": "test-prep-plain"}),
        ):
            passes(label, BUILT, "", [build], extra)
        self.assertIn("COST-19", gs.turn_end("test-prep", BUILT, "", [build], {"size": 270}))

    def test_a_full_board_and_the_check_set_of_an_earlier_session(self):
        root, tr, lead = gs.batch_run("test-prep-full", "")
        ws = os.path.join(root, ".ai-dev-team/workspace")
        gs.write(os.path.join(ws, "02_tasks.md"), (
            "| ID | Task | Owner | Depends on | Tags | Rules | Files | Verify with | Status | Rounds | QP |\n"
            "|----|------|-------|-----------|------|-------|-------|-------------|--------|--------|----|\n"
            "| T1 | Orders | be | - | - | LIFE, AC-1 | src/a | `test a` | done | 0 | 0 |\n"
            "| T2 | List | fe | T1 | ui | LIST, AC-3 | web/b | `test b` | in progress | 0 | 0 |\n"
            "| T3 | Form | fe | T1 | ui | LIST, AC-4 | web/c | `test c` | in progress | 0 | 1 |\n"
            "\n## Notes\n- 10:00 T2 dev spawned 1/5, model sonnet\n"))
        for task in ("T1", "T2", "T3"):
            meta = {"agentType": DEV, "description": f"Build {task}", "requestShape": "background"}
            gs.write(os.path.join(os.path.dirname(tr), f"lead/subagents/agent-{task}.meta.json"), gs.jdump(meta))

        def stop():
            counted_file("ai-dev-team-final-test-prep-full")
            return gs.in_process(gs.with_(lead, {"hook_event_name": "Stop", "last_assistant_message": "On it."}))

        gs.write(os.path.join(ws, "qa-artifacts/T2/brief-qc.md"), "brief")
        self.assertIn("T2 is being built and has", stop(), "a brief is no check set")
        gs.write(os.path.join(ws, "qa-artifacts/T2/checks.mjs"), "x")
        self.assertNotIn("COST-19", stop())

    def test_a_missing_prepare_qc_is_asked_once_per_task(self):
        _, tr, lead = gs.batch_run("test-prep-once", BUILT)
        counted_file("ai-dev-team-final-test-prep-once")

        def agent(name, text):
            gs.write(os.path.join(os.path.dirname(tr), "lead/subagents", name), text)

        def dev(task):
            return gs.jdump({"agentType": DEV, "description": f"Build {task}", "requestShape": "background"})

        def stop():
            return gs.in_process(gs.with_(lead, {"hook_event_name": "Stop", "last_assistant_message": "On it."}))

        agent("agent-a.meta.json", dev("T1"))
        first = stop()
        self.assertIn("no checkpoint", first, "one send-back carries both")
        self.assertIn("T1 is being built and has", first, "one send-back carries both")
        second = stop()
        self.assertIn("no checkpoint", second)
        self.assertNotIn("COST-19", second)
        agent("agent-b.meta.json", dev("T2"))
        self.assertIn("T2 is being built and has", stop())
        agent("agent-c.meta.json", gs.jdump({"agentType": QC, "description": 5}))
        agent("agent-d.meta.json", dev("T1-b"))
        self.assertIn("no checkpoint", stop(), "a doubtful qc never lifts the checkpoint rule")


class WorkflowRunTest(gs.GuardCase):
    def test_a_running_workflow_holds_an_old_board_as_an_agent_does(self):
        root, tr, lead = gs.batch_run("test-wf-board", "| T9 | a | in progress | 0 |\n")
        state = os.path.join(root, ".ai-dev-team")
        old = os.path.join(state, "workspace/02_tasks-p.md")
        gs.write(old, gs.BOARD + "| P1 | a | todo | 0 |\n")

        def refused():
            return "02_tasks-p.md" in gs.starts(lead)[0]

        self.assertTrue(refused())

        def notice(task):
            return f"<task-notification>\n<task-id>{task}</task-id>\n<status>completed</status>\n</task-notification>\n"

        launched = gs.launch_line("wf_1", "w1a2")
        queued = gs.jdump({"type": "attachment", "attachment": {
            "type": "queued_command",
            "prompt": "<task-notification>\n<task-id>w1a2</task-id>\n<status>completed</status>\n"
                      "</task-notification>"}})
        stopped = gs.call_lines("s1", "x", "{\"message\":\"Successfully stopped task: w1a2 (final review)\"}")
        two = gs.user_line(notice("b7") + notice("w1a2"))
        restart = gs.jdump({"type": "user", "timestamp": gs.iso(guard.rt.now() - 60.0), "message": {
            "role": "user", "content": "1 background task of the previous process was stopped"}})
        cases = (
            ("launched", "", True),
            ("another task ended", gs.notice_line("w1a", "completed"), True),
            ("still running", gs.notice_line("w1a2", "running"), True),
            ("completed", gs.notice_line("w1a2", "completed"), False),
            ("failed", gs.notice_line("w1a2", "failed"), False),
            ("killed", gs.notice_line("w1a2", "killed"), False),
            ("ended while the leader worked", f"{queued}\n", False),
            ("ended, told with another task", two, False),
            ("stopped by the leader", stopped, False),
            ("its process ended", f"{restart}\n", False),
            ("resumed", gs.notice_line("w1a2", "failed") + gs.launch_line("wf_1", "w3"), True),
            ("resumed and ended", gs.notice_line("w1a2", "failed") + gs.launch_line("wf_1", "w3")
             + gs.notice_line("w3", "completed"), False),
        )
        other = os.path.join(os.path.dirname(tr), "other-session.jsonl")
        for mine, session in ((True, tr), (False, other)):
            run = os.path.join(os.path.splitext(session)[0], "subagents/workflows/wf_1")
            log = os.path.join(run, "agent-a.jsonl")
            for label, more, holds in cases:
                with self.subTest(label, own=mine):
                    gs.write(session, gs.skill_load() + launched + more)
                    gs.ago(session, 60)
                    gs.write(log, "{}\n")
                    self.assertEqual(not refused(), holds, f"{label}, own session: {mine}")
                    self.assertEqual(gs.starts(lead)[1] == "", holds, f"a second run, {label}, own session: {mine}")
            gs.write(session, gs.skill_load() + launched)
            gs.ago(session, 60)
            gs.ago(log, 60)
            self.assertTrue(refused(), f"a log nobody writes, own session: {mine}")
            for name in os.listdir(run):
                os.remove(os.path.join(run, name))
            os.rmdir(run)
            gs.write(session, gs.skill_load())
            gs.ago(session, 60)

        # neither an agent nor a Workflow run holds an unfinished close or an unpruned archive
        sub = os.path.join(os.path.splitext(tr)[0], "subagents")

        def agent():
            gs.write(os.path.join(sub, "agent-a1.jsonl"), gs.jdump({"timestamp": gs.iso(guard.rt.now())}) + "\n")
            gs.write(os.path.join(sub, "agent-a1.meta.json"),
                     gs.jdump({"requestShape": "background", "description": "Fix T9"}))

        def workflow():
            gs.write(tr, gs.skill_load() + launched)
            gs.write(os.path.join(sub, "workflows/wf_1/agent-a.jsonl"), "{}\n")

        for label, begin in (("agent", agent), ("workflow", workflow)):
            with self.subTest(label):
                begin()
                self.assertFalse(refused(), label)
                for folder, said in (("closing", "--close"), ("workspace_20250101-1000", "prune-archives")):
                    os.makedirs(os.path.join(state, folder), exist_ok=True)
                    self.assertIn(said, gs.starts(lead)[0], f"{label}, {folder}")
                    os.rmdir(os.path.join(state, folder))
                shutil.rmtree(sub)
                gs.write(tr, gs.skill_load())
                self.assertTrue(refused())

    def test_a_new_workflow_run_waits_for_the_clean_up_like_a_spawn(self):
        root, tr, lead = gs.batch_run("test-wf-clean", "| T9 | a | in progress | 0 |\n")
        state = os.path.join(root, ".ai-dev-team")
        plain = gs.with_(lead, {"session_id": "test-wf-clean-plain"})
        old = os.path.join(state, "workspace/02_tasks-p.md")
        archive = os.path.join(state, "workspace_20250101-1000")

        def check(left):
            spawn, new, resumed = gs.starts(lead)
            self.assertIn(left, new)
            self.assertIn("COST-22", new)
            self.assertEqual(spawn, new, left)
            self.assertEqual(resumed, "", f"{left}: only this session can resume its run")
            self.assertEqual(gs.starts(plain)[1], "", f"{left}: no dev-team leader")

        self.assertEqual(gs.starts(lead), ["", "", ""])
        gs.write(old, gs.BOARD + "| P1 | a | todo | 0 |\n")
        check("02_tasks-p.md")
        os.remove(old)
        os.makedirs(os.path.join(state, "closing"), exist_ok=True)
        check("closing")
        os.rmdir(os.path.join(state, "closing"))
        os.makedirs(archive, exist_ok=True)
        check("workspace_20250101-1000")
        gs.write(tr, gs.skill_load() + gs.bash_line("$TEAM_BIN/rule-checks.sh prune-archives $TEAM_STATE",
                                                    guard.rt.now()))
        self.assertEqual(gs.starts(lead), ["", "", ""], "pruned")

    def test_a_report_sent_back_for_the_hand_off_keeps_its_clean_up(self):
        digest = gs.tool_line("Edit", {"file_path": "/r/.ai-dev-team/memory/history.md"})
        clean = gs.tool_line("Bash", {"command": "$TEAM_BIN/rule-checks.sh end-clean /r --fix"})

        # each entry: what the leader does before a report, and what sends that report back ("" when it goes out)
        def flow(sid, again, reports):
            root, tr, lead = gs.batch_run(sid, "| T1 | a | done | 0 |\n")
            gs.write(os.path.join(root, ".ai-dev-team/memory/history.md"), "- x\n")
            lines = gs.skill_load()
            for i, (done, said) in enumerate(reports):
                lines += done + gs.usage(270) + gs.text_line("🏁 Done")
                gs.write(tr, lines)
                stop = {"hook_event_name": "Stop", "last_assistant_message": "🏁 Done",
                        "stop_hook_active": again and i > 0}
                printed = guard.Out()
                guard.handle_bytes(gs.jdump(gs.with_(lead, stop)).encode("utf-8"), printed)
                out = printed.text()
                if said:
                    self.assertIn(said, out, f"{sid}, report {i}")
                else:
                    self.assertEqual(out, "", f"{sid}, report {i}")

        both = digest + clean
        nudge, ask = "past ~250k", "without the end-of-run"
        for sid, again in (("test-nudge-1", True), ("test-nudge-2", False)):
            flow(sid, again, [(both, nudge), ("", ""), ("", ask)])
        for i, call in enumerate(("Agent", "Workflow", "SendMessage")):
            work = gs.tool_line(call, {"prompt": "Build T2"})
            flow(f"test-nudge-work-{i}", True, [(both, nudge), (work, ask), ("", ask), (both, "")])
        flow("test-nudge-late", False, [("", ask), (clean, "digest"), (digest, nudge), ("", "")])
        flow("test-nudge-stale", False,
             [("", ask), (clean, "digest"), (digest, nudge), (gs.tool_line("Agent", {}), ask)])


if __name__ == "__main__":
    unittest.main()
