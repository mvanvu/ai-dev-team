"""Guard cases: context limits of agents and the leader, the qc beside a build, Workflow runs."""
import json
import os
import shutil
import time
import unittest
from unittest import mock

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


OPUS, SONNET, HAIKU = gs.MODEL, "claude-sonnet-5-1", "claude-haiku-4-5-20251001"
VERSION = "2.1.358"


def compacted(size, minutes, trigger="auto", version=VERSION, after=800, **told):
    return gs.jline({"type": "system", "subtype": "compact_boundary", "timestamp": gs.iso(time.time() - minutes * 60),
                     "version": version, "compactMetadata": {"trigger": trigger, "preTokens": size * 1000,
                                                             "postTokens": after, **told}})


def turn(k, minutes, model=OPUS, version=VERSION):
    return gs.usage(k, model, timestamp=gs.iso(time.time() - minutes * 60), version=version)


class CompactLimitTest(gs.GuardCase):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(gs.scratch(), "config")
        self.project = os.path.join(gs.scratch(), "repo")
        self.folder = os.path.join(gs.scratch(), "projects/p")
        self.log = os.path.join(self.folder, "lead.jsonl")
        gs.write(self.log, turn(40, 1))
        os.environ["CLAUDE_CONFIG_DIR"] = self.home

    def limit(self, model=OPUS, window=1_000_000):
        return guard.compact.compact_limit(model, window, self.project, self.log, self.log)

    def settings(self, value, name=None):
        path = os.path.join(self.project, ".claude", name) if name else os.path.join(self.home, "settings.json")
        gs.write(path, value if isinstance(value, str) else json.dumps(value))
        gs.ago(path, 600)
        return path

    def record(self, lines, folder="p", name="old.jsonl"):
        path = os.path.join(os.path.dirname(self.folder), folder, name)
        gs.write(path, lines)
        for kept in os.listdir(os.environ["TMPDIR"]):
            if kept.startswith("ai-dev-team-compact-"):
                os.remove(os.path.join(os.environ["TMPDIR"], kept))
        return path

    def test_the_documented_default_of_each_model(self):
        for model, window, want in (
                (OPUS, 1_000_000, 367_000), (OPUS, None, 367_000), ("", None, 367_000), (SONNET, None, 367_000),
                ("claude-fable-5-1", None, 367_000), ("claude-haiku-5-5", 1_000_000, 367_000),
                ("us.anthropic.claude-opus-4-8-v1:0", None, 367_000), (OPUS, 200_000, 167_000),
                (HAIKU, 200_000, 167_000), (HAIKU, None, 167_000), ("claude-sonnet-4-5-20250929", None, 167_000),
                ("claude-opus-4-6", 200_000, 167_000), ("claude-opus-4-6[1m]", 1_000_000, 967_000),
                ("claude-opus-4-6[1m]", None, 967_000), ("claude-opus-4-20250514", None, 167_000),
                ("my-gateway", 400_000, 367_000), (OPUS, True, 367_000), (OPUS, "x", 367_000)):
            with self.subTest(model=model, window=window):
                self.assertEqual(self.limit(model, window), want)
        os.environ["CLAUDE_CODE_DISABLE_1M_CONTEXT"] = "1"
        for model in (OPUS, OPUS + "[1m]", "claude-opus-4-6[1m]", "my-gateway[1m]"):
            with self.subTest(model=model, without="1M"):
                self.assertEqual(self.limit(model, None), 167_000)
        del os.environ["CLAUDE_CODE_DISABLE_1M_CONTEXT"]
        self.assertEqual(self.limit("my-gateway[1M]", None), 967_000)

    def test_the_window_variable_wins(self):
        self.settings({"autoCompactWindow": 300_000})
        for value, want in (("500000", 467_000), ("500k", 467_000), ("1M", 967_000), ("200", 67_000),
                            ("9000000", 967_000), ("soon", 267_000), ("", 267_000), ("0", 267_000),
                            ("9" * 400, 267_000), ("9" * 305 + "M", 267_000), ("-5", 267_000), ("0.0001k", 267_000)):
            with self.subTest(value[:20]):
                os.environ["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = value
                self.assertEqual(self.limit(), want)

    def test_settings_by_file_and_model(self):
        self.settings({"autoCompactWindow": 600_000, "modelSettings": {OPUS: {"autoCompactWindow": 500_000}}})
        self.assertEqual((self.limit(), self.limit(OPUS + "[1m]"), self.limit(SONNET)), (467_000, 467_000, 567_000))
        self.assertEqual(self.limit(HAIKU, 200_000), 167_000, "never more than the model's window")
        self.settings({"autoCompactWindow": 250_000}, "settings.json")
        self.assertEqual(self.limit(), 217_000, "the project's file decides over the user's")
        self.settings({"modelSettings": {OPUS: {"autoCompactWindow": "auto"}}}, "settings.local.json")
        self.assertEqual((self.limit(), self.limit(SONNET)), (367_000, 217_000))

    def test_a_broken_source_is_passed_over(self):
        for value in ("{", "[]", "3", '{"autoCompactWindow": "x", "modelSettings": 3}', '{"autoCompactWindow": 50}',
                      '{"autoCompactWindow": true, "modelSettings": {"claude-opus-5-6": []}}',
                      '{"autoCompactWindow": 1e999}', '{"autoCompactWindow": %s}' % ("9" * 5000), "[" * 100_000):
            with self.subTest(value):
                self.settings(value)
                self.assertEqual(self.limit(), 367_000)
        os.remove(os.path.join(self.home, "settings.json"))
        os.makedirs(os.path.join(self.home, "settings.json"))
        self.assertEqual(self.limit(), 367_000, "a folder in its place")

    def test_the_share_of_the_window(self):
        os.environ["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"] = "50"
        self.assertEqual(self.limit(), 500_000, "it makes the default window 1M")
        self.assertEqual(self.limit(HAIKU, 200_000), 167_000, "not where the context limit is the default")
        self.assertEqual(self.limit("claude-opus-4-6", 200_000), 100_000)
        os.environ["CLAUDE_CODE_DISABLE_1M_CONTEXT"] = "1"
        for window in (None, 200_000):
            self.assertEqual(self.limit(window=window), 100_000, "held at 200K, a native 1M model compacts before it")
        self.assertEqual(self.limit(HAIKU, 200_000), 167_000)
        del os.environ["CLAUDE_CODE_DISABLE_1M_CONTEXT"]
        os.environ["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = "400k"
        self.assertEqual(self.limit(), 200_000)
        for value, want in (("99", 367_000), ("0", 367_000), ("101", 367_000), ("50k", 367_000), ("x", 367_000),
                            ("9" * 400, 367_000)):
            with self.subTest(value[:20]):
                os.environ["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"] = value
                self.assertEqual(self.limit(), want)

    def test_without_automatic_compaction_the_window_is_the_limit(self):
        for name in ("DISABLE_AUTO_COMPACT", "DISABLE_COMPACT"):
            with self.subTest(name):
                os.environ[name] = "1"
                self.assertEqual(self.limit(), 1_000_000)
                del os.environ[name]
        self.settings({"autoCompactEnabled": False})
        self.assertEqual(self.limit(HAIKU, None), 200_000)
        self.settings({"autoCompactEnabled": True}, "settings.json")
        self.assertEqual(self.limit(HAIKU, None), 167_000)

    def test_the_newest_recorded_compaction_of_the_model(self):
        self.record(turn(595, 200) + compacted(601, 199) + turn(480, 90) + compacted(486, 89) + turn(60, 88))
        self.assertEqual(self.limit(), 486_000)
        self.assertEqual(self.limit(SONNET), 367_000, "another model")
        self.record(turn(510, 20, SONNET) + compacted(512, 19), name="sonnet.jsonl")
        self.assertEqual((self.limit(), self.limit(SONNET)), (486_000, 512_000))
        os.environ["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = "300k"
        self.assertEqual(self.limit(), 267_000, "what it is told comes first")

    def test_records_that_tell_no_limit(self):
        for label, lines in (
                ("idle", turn(228, 70) + compacted(229, 15)), ("by hand", turn(228, 16) + compacted(229, 15, "manual")),
                ("another version", turn(228, 16) + compacted(229, 15, version="2.1.200")),
                ("broken", turn(228, 16) + compacted(229, 15)[:-20] + "\n"),
                ("no size", turn(228, 16) + compacted(229, 15, preTokens="x")),
                ("no time", turn(228, 16) + compacted(229, 15).replace('"timestamp":', '"when":')),
                ("odd time", turn(228, 16) + gs.jline({"timestamp": 3, "compactMetadata": {
                    "trigger": "auto", "preTokens": 229_000}})),
                ("no turn before it", compacted(229, 15)), ("past the window", turn(900, 16) + compacted(1200, 15))):
            with self.subTest(label):
                self.record(lines)
                self.assertEqual(self.limit(), 367_000)
        path = self.settings({"model": "opus"})
        gs.ago(path, 5)
        self.record(turn(228, 16) + compacted(229, 15))
        self.assertEqual(self.limit(), 367_000, "older than the last change of the settings")
        gs.ago(path, 60_000)
        self.record(turn(228, 16) + compacted(229, 15))
        self.assertEqual(self.limit(), 229_000)

    def test_another_project_counts_when_this_one_has_no_record(self):
        self.record(turn(228, 16) + compacted(229, 15), "other")
        self.assertEqual(self.limit(), 229_000)
        self.record(turn(480, 90) + compacted(486, 89))
        self.assertEqual(self.limit(), 486_000)

    def test_the_search_for_records_is_kept(self):
        self.record(turn(480, 90) + compacted(486, 89))
        with mock.patch.object(guard.compact, "_newest_record", wraps=guard.compact._newest_record) as search:
            self.assertEqual([self.limit() for _ in range(5)], [486_000] * 5)
            self.assertLessEqual(search.call_count, 2)
            kept = [name for name in os.listdir(os.environ["TMPDIR"]) if name.startswith("ai-dev-team-compact-")]
            path = os.path.join(os.environ["TMPDIR"], kept[0])
            for broken in ("", "{", '"x"', "-5", "true"):
                gs.write(path, broken)
                self.assertEqual(self.limit(), 486_000, broken)
            search.reset_mock()
            gs.ago(path, 16)
            self.limit()
            self.assertGreater(search.call_count, 0, "it is looked up again after a while")

    def test_the_record_of_an_agent_is_its_own(self):
        small, other = (os.path.join(self.folder, "lead/subagents/agent-%s.jsonl" % name) for name in ("a1", "a2"))
        gs.write(other, turn(40, 1))

        def agent(log):
            return guard.compact.compact_limit(OPUS, 1_000_000, self.project, self.log, log)

        for lines, rest in (("", 367_000), (turn(480, 90) + compacted(486, 89), 486_000)):
            with self.subTest(rest=rest):
                gs.write(small, turn(160, 16) + compacted(167, 15))
                self.record(lines)
                self.assertEqual((agent(small), self.limit(), agent(other)), (167_000, rest, rest))
                self.record(lines)
                self.assertEqual((self.limit(), agent(small)), (rest, 167_000), "also once an answer is kept")
        self.assertEqual(self.limit(SONNET), 367_000)

    def test_a_search_of_large_transcripts_is_fast(self):
        filler = gs.jline({"type": "user", "message": {"role": "user", "content": "x" * 4000}}) * 2200
        for n in range(guard.compact.RECORD_FILES + 2):
            self.record(filler, name=f"big{n}.jsonl")
        began = time.process_time()
        self.assertEqual(self.limit(), 367_000)
        self.assertLess(time.process_time() - began, 1.5)

    def test_the_hand_over_leaves_its_room(self):
        room = guard.compact.HAND_OVER_ROOM

        def at(model=OPUS, window=None):
            return guard.compact.hand_over_at(model, window, self.project, self.log, self.log)

        self.assertEqual(at(), 367_000 - room)
        for model, window in ((HAIKU, None), (OPUS, 200_000), ("claude-sonnet-4-6", None)):
            with self.subTest(model=model):
                self.assertIsNone(at(model, window), "the work starts about there")
        for value, want in (("100000", None), ("200k", None), ("300k", None), ("330k", 257_000), ("1M", 927_000)):
            with self.subTest(value):
                os.environ["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = value
                self.assertEqual(at(), want)


class ContextLimitTest(gs.GuardCase):
    def test_a_workflow_agent_past_the_limit_returns_a_partial_result(self):
        tmp, lead = gs.sized_run("test-wf", 40)
        runs = os.path.join(tmp, "lead/subagents/workflows")
        gs.write(os.path.join(runs, "wf_1/journal.jsonl"), "{\"type\":\"launched\"}\n")
        gs.write(os.path.join(runs, "wf_2/agent-big.jsonl"), gs.usage(40) + gs.usage(336))
        gs.write(os.path.join(runs, "wf_2/agent-small.jsonl"), gs.usage(120))
        gs.write(os.path.join(tmp, "lead/subagents/agent-plain.jsonl"), gs.usage(336))

        def agent(name):
            return gs.bash(gs.with_(lead, {"agent_id": name, "agent_type": "ai-dev-team:reviewer"}), "git diff main")

        reason = gs.hook_reason(agent("big"))
        for part in ("COST-16", "336k", "notReviewed"):
            self.assertIn(part, reason)
        self.assertNotIn("HANDOVER T", reason)
        gs.expect_hook(agent("big"), False, "a workflow agent is refused once")
        gs.expect_hook(agent("small"), False, "a workflow agent under the limit")
        gs.expect_hook(agent("unknown"), False, "an agent without a transcript")
        self.assertIn("HANDOVER T", gs.hook_reason(agent("plain")))

    def sized_refusal(self, sid):
        tmp, lead = gs.sized_run(sid, 40)

        def refused(name, kind, size, folder="subagents", model=OPUS, after="", event=None):
            gs.write(os.path.join(tmp, "lead", folder, f"agent-{name}.jsonl"),
                     gs.usage(40, model) + gs.usage(size, model) + after)
            who = gs.with_(lead, {"agent_id": name, **({"agent_type": kind} if kind else {}), **(event or {})})
            return gs.hook_reason(gs.bash(who, "git diff main"))

        return tmp, lead, refused

    def test_an_agent_is_refused_once_before_the_compact_limit(self):
        tmp, lead, refused = self.sized_refusal("test-limit")
        for name, kind in (("d1", DEV), ("r1", "ai-dev-team:reviewer"), ("v1", gs.VERIFIER), ("q1", QC), ("n1", None),
                           ("p1", "web-developer")):
            with self.subTest(kind=kind):
                self.assertEqual(refused(name, kind, 320), "")
                notes = gs.with_(lead, {"agent_id": name, **({"agent_type": kind} if kind else {})})
                gs.write(os.path.join(tmp, f"lead/subagents/agent-{name}.jsonl"), gs.usage(330))
                gs.expect_hook(gs.with_(notes, gs.write_call(f"{tmp}/.ai-dev-team/workspace/04_dev_T1.md")), False,
                               "the notes write passes and uses up no refusal")
                first = refused(name, kind, 330)
                for part in ("COST-16", "330k", "past ~327k", "next step first", "`## Hand-over`", "HANDOVER T",
                             "SPLIT T<id>", "Only this call was refused"):
                    self.assertIn(part, first)
                self.assertEqual(refused(name, kind, 360), "", "one refusal only")
        in_run = refused("w1", DEV, 330, "subagents/workflows/wf_1")
        self.assertIn("past ~327k", in_run)
        self.assertIn("notReviewed", in_run)
        self.assertEqual(refused("w1", DEV, 335, "subagents/workflows/wf_1"), "", "one refusal only")

    def test_the_refusal_lets_running_commands_end(self):
        _, _, refused = self.sized_refusal("test-let-end")
        said = refused("v1", gs.VERIFIER, 330)
        for part in ("no new command or step", "queued ones too", "do not stop them", "End the turn while they run",
                     "summary lines", "When none of these is left, stop your servers, watchers and emulators (COST-5)",
                     "`TaskStop` is refused once"):
            self.assertIn(part, said)
        self.assertLess(said.index("do not stop them"), said.index("HANDOVER T"))
        in_run = refused("w1", gs.VERIFIER, 330, "subagents/workflows/wf_1")
        self.assertIn("stop no test run or build", in_run)
        self.assertIn("only servers, watchers and emulators (COST-5)", in_run)

    def stop_case(self, sid):
        """A run whose agents have started `b1run` and the server `b2srv` in the background and a monitor `b3mon`."""
        tmp, lead = gs.sized_run(sid, 40)
        started = "".join(
            gs.jline({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "toolu_" + task, "name": tool, "input": {"command": command}}]}})
            + gs.jline({"type": "user", "toolUseResult": {"backgroundTaskId": task}, "message": {"content": [
                {"type": "tool_result", "tool_use_id": "toolu_" + task, "content": f"started {task}"}]}})
            for task, tool, command in (("b1run", "Bash", "run-heavy.sh\nnpm test"), ("b2srv", "Bash", "npm run dev"),
                                        ("b3mon", "Monitor", "tail -f x.log")))

        def stop(size, given, name="v1", folder="subagents", **event):
            log = os.path.join(tmp, "lead", folder, f"agent-{name}.jsonl")
            gs.write(log, started + gs.usage(size))
            who = gs.with_(lead, {"agent_id": name, "agent_type": gs.VERIFIER, **event})
            return gs.hook_reason(gs.with_(who, {"tool_name": "TaskStop", "tool_input": given}))

        return tmp, lead, stop

    def test_a_stop_past_the_hand_over_point_is_refused_once_per_task(self):
        tmp, lead, stop = self.stop_case("test-stop")
        said = stop(330, {"task_id": "b1run"})
        for part in ("COST-16", "`run-heavy.sh npm test`", "end the turn", "a server", "watcher", "emulator", "browser",
                     "COST-5", "hangs", "code has changed", "told you to stop", "same call again"):
            self.assertIn(part, said)
        self.assertEqual(stop(330, {"task_id": "b1run"}), "", "the same call again passes")
        self.assertIn("`npm run dev`", stop(330, {"shell_id": "b2srv"}), "each task is refused on its own")
        self.assertEqual(stop(330, {"task_id": "b2srv"}), "")
        self.assertIn("COST-16", stop(330, {"task_id": "b1run"}, "v2"), "another agent")
        in_run = stop(330, {"task_id": "b1run"}, "w1", "subagents/workflows/wf_1")
        self.assertIn("notReviewed", in_run)
        self.assertNotIn("hand over", in_run)
        who = gs.with_(lead, {"agent_id": "v1", "agent_type": gs.VERIFIER})
        self.assertIn("HANDOVER T", gs.hook_reason(gs.bash(who, "ls")), "a stop uses up no hand-over reminder")

    def test_other_stops_pass(self):
        tmp, lead, stop = self.stop_case("test-stop-ok")
        self.assertEqual(stop(320, {"task_id": "b1run"}), "", "before the point")
        for given in ({"task_id": "b3mon"}, {"task_id": "b9none"}, {"task_id": 3}, {"task_id": ""}, {}, None):
            with self.subTest(given=given):
                self.assertEqual(stop(330, given), "")
        self.assertEqual(stop(330, {"task_id": "b1run"}, session_id="plain"), "", "no team session")
        gs.write(os.path.join(tmp, "lead.jsonl"), gs.skill_load() + gs.usage(340))
        self.assertEqual(gs.hook_reason(gs.with_(
            lead, {"tool_name": "TaskStop", "tool_input": {"task_id": "b1run"}})), "", "the leader")
        with mock.patch.object(guard.rules.rt, "gettempdir", return_value=os.path.join(tmp, "none")):
            self.assertEqual(gs.in_process(gs.with_(lead, {
                "agent_id": "v1", "tool_name": "TaskStop", "tool_input": {"task_id": "b1run"}})), "",
                "a refusal it cannot record would block for good")
        self.assertIn("COST-16", stop(330, {"task_id": "b1run"}))
        gs.write(os.path.join(tmp, "repo/.ai-dev-team/local.md"), "leader_guard: off\n")
        self.assertEqual(stop(330, {"task_id": "b2srv"}), "", "the guard is off")

    def test_the_hook_sees_a_stop(self):
        self.assertIn("TaskStop", hooks_matchers()[0]["matcher"].split("|"))

    def test_the_limit_is_that_of_the_agents_own_model(self):
        _, _, refused = self.sized_refusal("test-model")
        large = "claude-sonnet-4-6[1m]"
        self.assertEqual(refused("h1", QC, 340, model=large), "")
        self.assertIn("past ~927k", refused("h1", QC, 930, model=large))
        told = {"model": large, "context_window": {"context_window_size": 1_000_000}}
        self.assertEqual(refused("h3", QC, 340, event=told), "", "the hook input names the model")
        self.assertIn("past ~927k", refused("h3", QC, 930, event=told))
        for odd in ({"context_window": 3}, {"context_window": {"context_window_size": None}}, {"model": 3}):
            with self.subTest(odd):
                name = "x%d" % len(str(odd))
                self.assertEqual(refused(name, QC, 320, event=odd), "")
                self.assertIn("past ~327k", refused(name, QC, 330, event=odd))
        os.environ["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = "1M"
        self.assertEqual(refused("o2", QC, 900), "")
        self.assertIn("past ~927k", refused("o2", QC, 930))

    def test_a_200k_window_goes_on_through_its_compactions(self):
        native = {"context_window": {"context_window_size": 200_000}}
        for name, env, model in (("off", {"CLAUDE_CODE_DISABLE_1M_CONTEXT": "1"}, OPUS),
                                 ("set", {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "200000"}, OPUS), ("small", {}, HAIKU)):
            with self.subTest(name):
                launcher()
                self.addCleanup(clear_env)
                with mock.patch.dict(os.environ, env):
                    _, _, refused = self.sized_refusal("test-200k-" + name)
                    for size in (130, 166):
                        self.assertEqual(refused("d1", DEV, size, model=model, event={"model": model, **native}), "")
                    _, lead = gs.sized_run("test-200k-lead-" + name, 130)
                    lead = gs.with_(lead, {"model": model, **native})
                    self.assertEqual(gs.in_process(gs.with_(lead, agent_tool("developer", "Build T7 export", "x"))), "")
                    end = {"hook_event_name": "Stop", "last_assistant_message": "T3 merged"}
                    self.assertNotIn("past ~", gs.in_process(gs.with_(lead, end)))

    def test_a_200k_window_that_never_compacts_is_handed_over(self):
        told = {"model": HAIKU, "context_window": {"context_window_size": 200_000}}
        settings = os.path.join(gs.scratch(), "settings.json")
        gs.write(settings, '{"autoCompactEnabled": false}')
        for env in ({"DISABLE_AUTO_COMPACT": "1"}, {"DISABLE_COMPACT": "1"},
                    {"CLAUDE_CONFIG_DIR": os.path.dirname(settings)}):
            name = next(iter(env))
            with self.subTest(name), mock.patch.dict(os.environ, env):
                launcher()
                self.addCleanup(clear_env)
                _, _, refused = self.sized_refusal("test-off-" + name)
                self.assertEqual(refused("d1", DEV, 155, model=HAIKU, event=told), "")
                said = refused("d1", DEV, 165, model=HAIKU, event=told)
                self.assertIn("past ~160k", said)
                for reason in (said, guard.rules.CONTEXT_WORKFLOW_REASON):
                    self.assertIn("or stops where automatic compaction is off", reason)
                self.assertEqual(refused("d1", DEV, 170, model=HAIKU, event=told), "", "one refusal only")
                spawn = agent_tool("developer", "Build T7 export", "x")
                _, lead = gs.sized_run("test-off-small-" + name, 155)
                self.assertEqual(gs.in_process(gs.with_(gs.with_(lead, told), spawn)), "")
                _, lead = gs.sized_run("test-off-lead-" + name, 165)
                lead = gs.with_(lead, told)
                self.assertIn("past ~160k", gs.in_process(gs.with_(lead, spawn)))
                end = {"hook_event_name": "Stop", "last_assistant_message": "T3 merged"}
                self.assertIn("past ~160k", gs.in_process(gs.with_(lead, end)))
                self.assertEqual(gs.in_process(gs.with_(lead, spawn)), "", "the reminder lifts the refusal")

    def test_an_absurd_window_leaves_the_other_rules_on(self):
        _, lead = gs.sized_run("test-absurd", 40)
        who = gs.with_(lead, {"agent_id": "a1", "agent_type": DEV})
        gs.write(os.path.join(os.path.dirname(lead["transcript_path"]), "lead/subagents/agent-a1.jsonl"), gs.usage(40))
        for name in ("CLAUDE_CODE_AUTO_COMPACT_WINDOW", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"):
            with self.subTest(name), mock.patch.dict(os.environ, {name: "9" * 400}):
                self.assertIn("deny", gs.in_process(gs.bash(who, "git stash")))

    def test_a_compacted_agent_goes_on(self):
        _, _, refused = self.sized_refusal("test-compacted")
        self.assertEqual(refused("c1", DEV, 366, after=compacted(368, 1, after=60_000)), "",
                         "its last turn is from before the compaction")
        self.assertEqual(refused("c1", DEV, 120, after=""), "")
        self.assertIn("past ~327k", refused("c1", DEV, 330), "the point was not reached before")
        self.assertEqual(refused("c1", DEV, 366, after=compacted(368, 1)), "")
        self.assertEqual(refused("c1", DEV, 340), "", "asked once, it goes on through its next compaction")

    def test_a_compacted_leader_goes_on(self):
        launcher()
        tmp, lead = gs.sized_run("test-compacted-lead", 366)
        spawn = gs.with_(lead, agent_tool("qc", "QC T3", "x"))
        self.assertIn("past ~327k", gs.in_process(spawn))
        with open(os.path.join(tmp, "lead.jsonl"), "a", encoding="utf-8") as handle:
            handle.write(compacted(368, 1, after=60_000))
        self.assertEqual(gs.in_process(spawn), "")
        stop = {"hook_event_name": "Stop", "last_assistant_message": "T3 merged"}
        self.assertNotIn("past ~", gs.in_process(gs.with_(lead, stop)))
        clear_env()

    def test_a_running_workflow_holds_the_hand_off(self):
        tmp, lead = gs.sized_run("test-wf-stop", 330)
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
        self.assertNotIn("past ~", waiting)
        queued = stop("pending", "🔄 handing off; next: T7")
        self.assertIn("dev-team-final-review", queued)
        self.assertFalse(os.path.exists(switch_file), queued)
        self.assertIn("past ~327k", stop("completed", "the final review is in"))
        stop("completed", "🔄 handing off; next: T7")
        self.assertTrue(os.path.exists(switch_file))
        clear_env()

    def test_a_leader_past_the_limit_spawns_nothing(self):
        workflow, resumed = workflow_tool(""), workflow_tool("wf_1")
        tools = (workflow, agent_tool("developer", "Build T7 export", "Implement T7; notes 04_dev_T7.md"),
                 agent_tool("developer", "Fix T3 round 2", "go on from 04_dev_T3.md"), agent_tool("qc", "QC T3", "x"))

        def call(who, tool):
            return gs.in_process(gs.with_(who, tool))

        _, small = gs.sized_run("test-new-320", 320)
        tmp, lead = gs.sized_run("test-new-330", 330)
        for start in (clear_env, launcher):
            start()
            for tool in tools:
                with self.subTest(launcher=start is launcher, tool=tool):
                    self.assertEqual(call(small, tool), "")
                    denied = call(lead, tool)
                    for part in ("330k tokens, past ~327k", "deny", "no new agent is spawned"):
                        self.assertIn(part, denied)
        old = os.path.join(tmp, "repo/.ai-dev-team/workspace/02_tasks-old.md")
        gs.write(old, gs.BOARD + "| P1 | a | done | 0 |\n")
        gs.ago(old, 60)
        self.assertIn("~327k", call(lead, tools[-1]))
        self.assertIn("~327k", call(lead, workflow))
        os.remove(old)
        gs.write(os.path.join(tmp, "repo/.ai-dev-team/workspace_20250101-1000/02_tasks.md"), "x")
        self.assertIn("~327k", call(lead, tools[-1]), "with an archive left too")
        self.assertEqual(call(lead, resumed), "", "only this session can resume its run")
        shutil.rmtree(os.path.join(tmp, "repo/.ai-dev-team/workspace_20250101-1000"))

        _, hotfix = gs.sized_run("test-new-hotfix", 330)

        def prompt(text):
            return gs.in_process(gs.with_(hotfix, {"hook_event_name": "UserPromptSubmit", "prompt": text}))

        prompt("hotfix: the button label")
        self.assertTrue(
            call(hotfix, tools[1]) == "" and call(hotfix, workflow) == "",
            "no Stop reminder comes in a hotfix, so nothing would lift the refusal")
        prompt("hotfix off")
        self.assertIn("deny", call(hotfix, tools[1]))

        nudge = gs.in_process(gs.with_(lead, {"hook_event_name": "Stop", "last_assistant_message": "T3 merged"}))
        self.assertIn("past ~327k", nudge)
        self.assertIn("`references/hand-off.md`", nudge)
        self.assertTrue(
            call(lead, tools[1]) == "" and call(lead, workflow) == "",
            "after the reminder the leader may go on, so a session never stalls")
        clear_env()
        matcher = hooks_matchers()[0]["matcher"]
        self.assertIn("Workflow", matcher.split("|"), matcher)

    def test_a_draining_leader_still_resumes_its_agents(self):
        launcher()
        for sid, size in (("test-send-330", 330), ("test-send-360", 360)):
            with self.subTest(size=size):
                tmp, lead = gs.sized_run(sid, size)
                counted_file(f"ai-dev-team-context-{sid}-big")
                message = {"tool_name": "SendMessage", "tool_input": {"to": "a1", "message": "QC T3"}}
                self.assertEqual(gs.in_process(gs.with_(lead, message)), "", f"{size}k")
                build = {"tool_name": "Agent", "tool_input": {
                    "subagent_type": DEV, "model": "sonnet", "description": "Build T7", "prompt": "x"}}
                denied = gs.in_process(gs.with_(lead, build))
                for part in ("First, a task that is built or in review", "SendMessage is not refused",
                             "past its hand-over point", "`resume:`", "`references/hand-off.md`"):
                    self.assertIn(part, denied)
                for hole in ("{resume}", "{bin}", "{root}"):
                    self.assertNotIn(hole, denied)
                gs.write(os.path.join(tmp, "lead/subagents/agent-ok.jsonl"), gs.usage(90))
                gs.write(os.path.join(tmp, "lead/subagents/agent-big.jsonl"), gs.usage(340))

                def resumed(name):
                    return gs.in_process(gs.bash(gs.with_(lead, {"agent_id": name, "agent_type": QC}), "git diff main"))

                self.assertEqual(resumed("ok"), "", f"a resumed agent works on in a leader of {size}k")
                self.assertIn("HANDOVER T", resumed("big"), "one past its own limit hands over")
        clear_env()
        for entry in hooks_matchers():
            names = entry.get("matcher", "*")
            self.assertNotEqual(names, "*")

    def test_clean_up_and_context_checks_hold_on_the_same_calls(self):
        tmp, lead = gs.sized_run("test-both", 330)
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
            self.assertIn("past ~327k", spawn(kind, description), f"the hand-off comes first: {description}")
        self.assertIn("past ~327k", workflow(""))
        self.assertEqual(workflow("wf_1"), "")
        os.rmdir(closing)
        self.assertIn("past ~327k", workflow(""))
        self.assertEqual(workflow("wf_1"), "")
        self.assertIn("past ~327k", spawn("developer", "Build T7"))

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
            self.assertNotIn("past ~", ended)
        clear_env()


class QcBesideBuildTest(gs.GuardCase):
    def test_a_task_in_build_has_its_qc_prepare_beside_it(self):
        build = (DEV, "Build T1", "Implement T1", True)

        def asked(label, notes, agents):
            got = gs.turn_end("test-prep", BUILT, notes, agents, {})
            self.assertTrue("COST-19" in got and "Phase 4 step 1" in got, f"{label}: {got}")
            self.assertTrue("no prepare: <reason>" in got and "no checkpoint" not in got, f"{label}: {got}")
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
        self.assertIn("Prepare T1", both)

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

    def test_a_verifier_edits_no_project_file_while_a_developer_works(self):
        root, tr, lead = gs.batch_run("test-verifier-write", BUILT)
        folder = os.path.join(os.path.dirname(tr), "lead/subagents")

        def running(**kinds):
            for name in os.listdir(folder) if os.path.isdir(folder) else []:
                os.remove(os.path.join(folder, name))
            for name, kind in kinds.items():
                meta = {"agentType": kind, "description": "x T1", "requestShape": "background"}
                gs.write(os.path.join(folder, f"agent-{name}.meta.json"), gs.jdump(meta))

        def refused(path, kind):
            who = gs.with_(lead, {"agent_id": "v1", "agent_type": kind})
            return gs.hook_reason(gs.with_(who, gs.write_call(os.path.join(root, path))))

        spec, harness = "e2e/list.spec.ts", ".ai-dev-team/workspace/qa-artifacts/T1/x.ts"
        for kind in (gs.VERIFIER, "verifier", QC):
            for other in (DEV, "ai-dev-team:reviewer"):
                with self.subTest(kind=kind, other=other):
                    running(v1=kind, v2=gs.VERIFIER, o1=other)
                    self.assertIn("BASE-50", refused(spec, kind))
                    self.assertNotIn("BASE-50", refused(harness, kind))
            running(v1=kind, v2=gs.VERIFIER, v3="verifier")
            self.assertNotIn("BASE-50", refused(spec, kind), "two verifiers write tests while no developer runs")
        running(v1=gs.VERIFIER, o1=DEV)
        self.assertNotIn("BASE-50", refused("src/a.ts", DEV))
        message = {"tool_name": "SendMessage", "tool_input": {"to": "o1", "message": "Fix T1: the parts marked fix"}}
        self.assertEqual(gs.hook_reason(gs.with_(lead, message)), "", "a developer goes on while the verifier tests")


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
                lines += done + gs.usage(330) + gs.text_line("🏁 Done")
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
        nudge, ask = "past ~327k", "without the end-of-run"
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
