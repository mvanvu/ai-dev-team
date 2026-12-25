"""Guard cases: team switch, hand-off and resume, running agents, checkpoints and the team Chrome."""
import json
import os
import subprocess
import time
import unittest

from guard_support import (ENV_KEYS, GuardCase, cmd, d, drain, end_clean, guard, handoff_out, iso, jdump, jline, read,
                           rt, scratch, skill_load, with_, write)

SKILL_CALL = {"tool_name": "Skill", "tool_input": {"skill": "ai-dev-team:dev-team"}}


class TeamSwitch(GuardCase):
    def test_team_switch(self):
        team = {"session_id": "test-team", "cwd": scratch()}

        def prompt(p):
            return guard.team_prompt(with_(team, {"prompt": p}))

        def switch():
            return guard.team_switch(d(team))

        self.assertIsNone(prompt("turn it on please"))
        self.assertIsNone(switch())
        self.assertIsNone(prompt("/ai-dev-team:onboarding"))
        self.assertIsNone(switch())
        self.assertEqual(prompt("/ai-dev-team:off"), guard.TEAM_NOTE_OFF)
        self.assertFalse(guard.leading_run(d(team), True))
        for tool, value, want in (
            ("Skill", {"skill": "ai-dev-team:dev-team"}, True),
            ("Agent", {"subagent_type": "ai-dev-team:developer", "prompt": "x"}, True),
            ("Agent", {"subagent_type": "Explore", "prompt": "x"}, False),
            ("Skill", {"skill": "superpowers:brainstorming"}, False),
        ):
            with self.subTest(tool=tool, input=value):
                self.assertEqual(guard.team_off_denied(with_(team, {"tool_name": tool, "tool_input": value})), want)
        tmp = scratch()
        write(os.path.join(tmp, "lead.jsonl"), skill_load())
        off_at = float(json.loads(read(guard.team_marker(d(team))))["since"])
        for name, offset, want in (("before", -60.0, True), ("after", 60.0, False)):
            with self.subTest(agent=name):
                tr = os.path.join(tmp, "lead", "subagents", "agent-%s.jsonl" % name)
                write(tr, jline({"type": "user", "timestamp": iso(off_at + offset)}))
                data = with_(team, {"agent_id": name, "transcript_path": tr})
                self.assertEqual(guard.team_session(data), want)
        self.assertIsNone(prompt("/continue"))
        self.assertEqual(switch(), "off")
        self.assertEqual(prompt("/ai-dev-team:continue"), guard.TEAM_NOTE_CONTINUE)
        self.assertEqual(switch(), "on")
        prompt("/ai-dev-team:off")
        prompt("<command-message>ai-dev-team:on</command-message>\n<command-name>/ai-dev-team:on</command-name>")
        self.assertEqual(switch(), "on")
        self.assertTrue(guard.leading_run(d(team), True))
        self.assertFalse(guard.team_off_denied(with_(team, SKILL_CALL)))
        touch = "rm ~/.local/state/ai-dev-team/team/%sx" % guard.TEAM_PREFIX
        self.assertTrue(guard.hangup_marker_touched(cmd(touch)))

    def test_default_switch(self):
        auto = {"session_id": "test-auto", "cwd": scratch()}
        skill_call = with_(auto, SKILL_CALL)

        def launcher(p):
            return guard.launcher_prompt(with_(auto, {"prompt": p}))

        self.assertIsNone(launcher("build the page"))
        self.assertTrue(guard.team_off_denied(skill_call))
        os.environ["AI_DEV_TEAM_LAUNCHER"] = "1"
        self.assertIsNone(launcher("/ai-dev-team:off"))
        self.assertFalse(os.path.exists(guard.team_marker(d(auto))))
        self.assertFalse(guard.team_off_denied(skill_call))
        self.assertEqual(launcher("build the page"), guard.TEAM_NOTE_AUTO)
        self.assertEqual(guard.team_switch(d(auto)), "on")
        self.assertTrue(guard.leading_run(d(auto), True))
        guard.team_prompt(with_(auto, {"prompt": "/ai-dev-team:off"}))
        self.assertIsNone(launcher("next"))
        self.assertEqual(guard.team_switch(d(auto)), "off")
        self.assertTrue(guard.team_off_denied(skill_call))


class HandOff(GuardCase):
    def test_leader_handoff_and_resume(self):
        clean = ("bash", "$TEAM_BIN/rule-checks.sh end-clean /r --fix")
        self.assertTrue(end_clean([clean, ("text", "🏁 Done")]))
        self.assertFalse(end_clean([("text", "🏁 Done")]))
        self.assertFalse(end_clean([clean, ("text", "🏁 First"), ("text", "status"), ("text", "🏁 Second")]))
        self.assertFalse(end_clean([("bash", "$TEAM_BIN/rule-checks.sh end-clean /r"), ("text", "🏁 Done")]))
        self.assertTrue(end_clean([("text", "🏁 First"), clean, ("text", "🏁 Second")]))

        tmp = scratch()
        ws = os.path.join(tmp, ".ai-dev-team", "workspace")
        write(os.path.join(ws, "04_dev_FR-FLAKE2.md"), "## Steps\n- red proof done\n")
        write(os.path.join(ws, "04_dev_U3.md"), "")
        write(os.path.join(ws, "04_dev_POLISH-ui.md"), "x")
        write(os.path.join(ws, "04_dev_T3.md"), "x")

        dev = "ai-dev-team:developer"
        for desc, prompt, kind, want in (
            ("Build FR-FLAKE2", "Implement the task.", dev, True),
            ("Build FR-FLAKE2", "Resume from 04_dev_FR-FLAKE2.md", dev, False),
            ("Build U3", "x", dev, False),
            ("Build T9", "x", dev, False),
            ("QC FR-FLAKE2", "x", "ai-dev-team:qc", False),
            ("Polish POLISH-ui", "x", dev, True),
            ("Build T3-resume", "x", dev, True),
            ("Build T3-resume", "go on from 04_dev_T3.md", dev, False),
        ):
            with self.subTest(description=desc, prompt=prompt):
                data = {"tool_input": {"subagent_type": kind, "description": desc, "prompt": prompt}}
                self.assertEqual(guard.resume_denied(data, tmp) is not None, want)

        lead = {"session_id": "test-handoff", "cwd": scratch()}
        self.assertEqual((drain(lead, 180), drain(lead, 270), drain(lead, 330)), (None, None, 330))
        self.assertEqual(handoff_out(lead, 180), "")
        self.assertIn("/clear", handoff_out(lead, 270))
        self.assertEqual(handoff_out(lead, 300), "", "the reminder comes once per session")
        self.assertIsNone(drain(lead, 300), "after the reminder the leader may spawn again")


class Agents(GuardCase):
    def test_running_agents_after_restart(self):
        tmp = scratch()
        sub = os.path.join(tmp, "lead", "subagents")

        def agent(name, started, last):
            write(os.path.join(sub, "agent-%s.meta.json" % name),
                  jdump({"requestShape": "background", "description": name}))
            first = jline({"type": "user", "timestamp": started, "message": {"content": "brief"}})
            write(os.path.join(sub, "agent-%s.jsonl" % name), first + last + "\n")

        busy = jdump({"type": "assistant", "timestamp": "2026-01-01T10:30:00.000Z", "message": {"content": []}})
        quiet = jdump({"type": "assistant", "timestamp": "2026-01-01T09:30:00.000Z", "message": {"content": []}})
        agent("old", "2026-01-01T09:00:00.000Z", quiet)
        agent("resumed", "2026-01-01T09:00:00.000Z", busy)
        cut = {"type": "user", "message": {"content": [{"type": "text", "text": "[Request interrupted by user]"}]}}
        agent("cut", "2026-01-01T10:10:00.000Z", jdump(cut))
        agent("live", "2026-01-01T10:20:00.000Z", busy)
        restart = {"type": "user", "timestamp": "2026-01-01T10:00:00.000Z", "message": {"content":
                   "The account was switched by the user's command. Every agent and background task of the previous "
                   "process was stopped."}}
        prompt = {"type": "last-prompt",
                  "lastPrompt": "Every agent and background task of the previous process was stopped."}
        lead = os.path.join(tmp, "lead.jsonl")
        write(lead, jline(restart) + jline(prompt))
        self.assertEqual(sorted(a.name for a in guard.running_agents(lead)), ["live", "resumed"])

    def test_cron_checkpoints(self):
        now = time.time()
        fired, ahead = rt.localtime(now - 600.0), rt.localtime(now + 600.0)
        cases = (
            ({"cron": "%d %d %d %d *" % (fired.min, fired.hour, fired.mday, fired.mon), "recurring": False},
             20.0, False),
            ({"cron": "%d %d %d %d *" % (ahead.min, ahead.hour, ahead.mday, ahead.mon), "recurring": False},
             5.0, True),
            ({"cron": "%d %d * * *" % (fired.min, fired.hour)}, 20.0, True),
        )
        for args, ago, want in cases:
            with self.subTest(args=args):
                tr = os.path.join(scratch(), "t.jsonl")
                write(tr, jline({"type": "assistant", "timestamp": iso(now - ago * 60.0), "message": {"content": [
                    {"type": "tool_use", "name": "CronCreate", "input": args}]}}))
                self.assertEqual(guard.checkpoint_armed(tr), want)


class Launcher(GuardCase):
    def test_launcher_handoff(self):
        tmp = scratch()
        root = scratch()
        tr = os.path.join(tmp, "lead.jsonl")
        write(tr, skill_load())
        switch_file = os.path.join(tmp, "switch.json")
        stop = {"session_id": "test-old", "cwd": root, "transcript_path": tr, "hook_event_name": "Stop"}

        def handoff(text):
            out = guard.Out()
            handled = guard.launcher_handoff(with_(stop, {"last_assistant_message": text}), out)
            return handled, out.text()

        self.assertFalse(handoff("🔄 handing off; next: T4")[0], "a plain claude session never writes a switch request")
        os.environ["AI_DEV_TEAM_LAUNCHER"] = "1"
        os.environ["AI_DEV_TEAM_SWITCH"] = switch_file
        self.assertFalse(handoff("T3 done, starting T4")[0])
        self.assertFalse(os.path.exists(switch_file))
        guard.team_prompt(with_(stop, {"prompt": "/ai-dev-team:on"}))
        live = os.path.join(tmp, "lead", "subagents")
        write(os.path.join(live, "agent-x.meta.json"),
              jdump({"requestShape": "background", "description": "T5 build"}))
        write(os.path.join(live, "agent-x.jsonl"), jline({"type": "user", "timestamp": "2026-01-01T10:00:00.000Z"}))
        handled, held = handoff("🔄 handing off; next: T4")
        self.assertTrue(handled, held)
        self.assertIn("T5 build", held)
        self.assertFalse(os.path.exists(switch_file), held)
        os.remove(os.path.join(live, "agent-x.meta.json"))
        os.remove(os.path.join(live, "agent-x.jsonl"))
        os.rmdir(live)
        self.assertTrue(handoff("🔄 handing off; next: T4")[0])
        self.assertEqual(json.loads(read(switch_file))["mode"], "clear")
        lead_ctx = {"session_id": "test-launcher-ctx", "cwd": root}
        self.assertIn("🔄", handoff_out(lead_ctx, 270))
        guard.write_hangup({"session_id": "test-old", "cwd": root}, "active")
        os.environ["AI_DEV_TEAM_FROM_SESSION"] = "test-old"
        guard.hangup_carry({"session_id": "test-new", "cwd": root})
        self.assertEqual(guard.hangup_state({"session_id": "test-new"}), "active")
        self.assertIsNone(guard.hangup_state({"session_id": "test-old"}))
        for key in ENV_KEYS:
            os.environ.pop(key, None)


@unittest.skipIf(os.name == "nt", "a Unix only case")
class TeamChrome(GuardCase):
    def test_team_chrome_at_final_report(self):
        tmp = scratch()
        run_root = os.path.join(tmp, "repo")
        write(os.path.join(run_root, ".ai-dev-team", "workspace", "02_tasks.md"), "")
        profile = os.path.join(tmp, "chrome-profiles", "repo-1")
        write(os.path.join(run_root, ".ai-dev-team", "team-chrome"), profile + "\n")
        tr = os.path.join(tmp, "lead.jsonl")
        clean = {"type": "assistant", "message": {"content": [{
            "type": "tool_use", "name": "Bash",
            "input": {"command": "$TEAM_BIN/rule-checks.sh end-clean /r --fix"}}]}}
        write(tr, skill_load() + jline(clean))
        stop = {"session_id": "test-chrome", "cwd": run_root, "transcript_path": tr, "hook_event_name": "Stop"}
        guard.team_prompt(with_(stop, {"prompt": "/ai-dev-team:on"}))

        def chrome_stop(text, extra):
            out = guard.Out()
            guard.stop_check(with_(with_(stop, {"last_assistant_message": text}), extra), out)
            return out.text()

        procs = []

        def reap():
            for proc in procs:
                proc.kill()
                proc.wait()
                proc.stdin.close()

        self.addCleanup(reap)

        def sleeper(*args):
            procs.append(subprocess.Popen(["sh", "-c", "read _", "sh", *args], stdin=subprocess.PIPE,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            return procs[-1]

        sleeper("--user-data-dir=" + profile, "--type=renderer")
        sleeper("--user-data-dir=" + profile + "-2", "x")
        cases = [chrome_stop("🏁 Run done", {})]
        main = sleeper("--user-data-dir=" + profile, "x")
        time.sleep(0.3)
        cases.append(chrome_stop("🏁 Run done", {}))
        cases.append(chrome_stop("T3 merged, starting T4", {}))
        cases.append(chrome_stop("🏁 Run done", {"stop_hook_active": True}))
        main.kill()
        main.wait()
        cases.append(chrome_stop("🏁 Run done", {}))
        self.assertEqual(cases[0], "", cases)
        self.assertIn("COST-5", cases[1], cases)
        self.assertIn("team-browser.sh stop", cases[1], cases)
        self.assertEqual(cases[2], "", cases)
        self.assertIn("COST-5", cases[3], cases)
        self.assertEqual(cases[4], "", cases)


if __name__ == "__main__":
    unittest.main()
