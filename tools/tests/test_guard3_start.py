"""The nudge of a leader that reads past its start without briefing an agent (COST-16, hand-off.md §2)."""
import glob
import os
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

import guard_support as gs
from guard_support import guard

ROOM = guard.compact.START_ROOM // 1000
ON = ("<command-message>ai-dev-team:on</command-message>\n<command-name>/ai-dev-team:on</command-name>\n"
      "<command-args>continue</command-args>")
TODO = "| T1 | list | todo | 0 |\n"
READ = {"tool_name": "Read", "tool_input": {"file_path": "/p/skills/dev-team/references/gates.md"}}


def shell(command):
    return {"tool_name": "Bash", "tool_input": {"command": command}}


def reply(k, name, **given):
    return gs.jline({"type": "assistant", "message": {"id": f"m{k}{name}", "role": "assistant", "model": gs.MODEL,
                     "usage": {"input_tokens": k * 1000}, "content": [
                         {"type": "tool_use", "name": name, "input": given}]}})


class StartNudgeTests(gs.GuardCase):
    count = 0

    def run_of(self, grown=ROOM + 2, calls="", said=ON, rows=TODO, switch=True):
        """A leader event whose skill load left 62k and whose context has grown by `grown` thousand since."""
        StartNudgeTests.count += 1
        sid = f"test-start-{self.count}"
        root, tr, lead = gs.batch_run(sid, rows)
        if not switch:
            guard.team_prompt({"session_id": sid, "prompt": "/ai-dev-team:off"})
        gs.write(tr, gs.user_line(said) + reply(45, "Skill", skill="ai-dev-team:dev-team")
                 + reply(62, "Bash", command="rule-checks.sh light-start .") + calls + gs.usage(62 + grown))
        return lead

    def reason(self, call=READ, **run):
        return gs.hook_reason({**self.run_of(**run), **call})

    def passes(self, call=READ, **run):
        self.assertEqual(self.reason(call, **run), "")

    def test_one_reading_call_is_refused_once(self):
        lead = self.run_of()
        first = gs.hook_reason({**lead, **READ})
        for part in ("COST-16", "hand-off.md` §2", f"grew {ROOM + 2}k", f"past ~{ROOM}k", "gates.md", "Brief the next row",
                     "light-start", "Only this call was refused"):
            self.assertIn(part, first)
        for call in (READ, shell("cat a.md")):
            self.assertEqual(gs.hook_reason({**lead, **call}), "", "one refusal only")

    def test_what_counts_as_reading(self):
        for command in ("cat a.md", "sed -n 1,90p a.md 2>/dev/null", "echo a; grep -n x a.md | head", "git -C /r log -5",
                        'export A=/x\n"$TEAM_BIN/rule-checks.sh" board-open /r', "git diff main",
                        "awk '$3 > 5 {print $1}' a.md", "awk '{print $1 \" > \" $2}' a.md", "sed -n '/w/p' a.md",
                        "sed -n '/show me/p' a.md", "sort -t o a.md; cat a.md", "git diff --output-indicator-new=+ main"):
            with self.subTest(command):
                self.assertIn("Denied at: `" + command.split("\n")[0][:8], self.reason(shell(command)))
        for tool, given in (("Grep", {"pattern": "x"}), ("Glob", {"pattern": "a.md"})):
            self.assertIn("COST-16", self.reason({"tool_name": tool, "tool_input": given}))
        for command in ("git -C /r worktree list","cat > /r/.ai-dev-team/workspace/brief-T1.md <<'E'\nx\nE",
                        "/b/rule-checks.sh light-start /r", "/b/rule-checks.sh prune-archives /r", "date"):
            with self.subTest(command):
                self.passes(shell(command))
        self.passes({"tool_name": "Write", "tool_input": {
            "file_path": "/r/.ai-dev-team/workspace/brief-T1.md", "content": "x"}})
        self.passes({"tool_name": "Agent", "tool_input": {
            "subagent_type": gs.VERIFIER, "model": "opus", "description": "Verify T1", "prompt": "Verify T1"}})

    def test_a_call_that_acts_is_no_reading(self):
        for command in (
                "git merge --no-edit task/t1 | tail -3", "npm test 2>&1 | tail -5", "git fetch && git status --short",
                "git commit -m \"$(cat <<'E'\nfix\nE\n)\"", "/b/rule-checks.sh end-clean --fix /r | tail -20",
                "kill $(cat /r/pid)", "kill \"$(cat /r/pid)\"", "/b/rule-checks.sh light-start /r | head",
                "git -C /r switch task/t1\ngit log -3", "cat a.sh | sh", "git show x | ssh h", "X=`git merge x`; cat a.md",
                "cat a.md; python3 -m unittest", "ls && make build", "find . -name x -exec chmod +x {} +",
                "sed -n 1,9p a.md || npm run build", "grep -l x a | xargs kill", "git -C /r pull; git diff",
                "run-heavy.sh npm test; cat a", "cat \"a", "awk '{print > \"f\"}' a.md",
                "awk '{ printf \"%s\", $1 >> \"f\" }' a.md", "awk '{print | \"sh\"}' a.md",
                "awk '{ \"date\" | getline d; print d }' a.md", "sed -n 'w f' a.md", "sed -n -e '/x/w f' a.md",
                "sed 's/a/b/gw f' a.md", "sort -o f f; cat f", "cat a.md; sort -uof f", "cat a.md; sort --output=f f",
                "git diff --output=f", "git log -p --output f", "awk '{print \"a > f}' a.md"):
            with self.subTest(command):
                self.passes(shell(command))

    def test_a_long_awk_text_with_unclosed_quotes_is_read_fast(self):
        for odd in ('\\"', '"\\"', '\\', '"'):
            began = time.process_time()
            guard.shell.reads_only("awk '" + odd * (30_000 // len(odd)) + "' a.md")
            self.assertLess(time.process_time() - began, 1, odd)

    def test_a_call_that_only_reads_is_reading_in_any_dress(self):
        for command in (
                "# the board\ncat a.md", "(cd /r && git --no-pager log -5) | cat", "X=1 cat a.md", "timeout 5 cat a.md",
                "cat a.md 2>&1 | sort | uniq -c | tail -5", "echo \"== a; b\"; sed -n '1,9p' a.md; echo; ls /r || true",
                "for f in a b; do cat $f; done", "head -5 $(ls *.md)", "git -C \"/r x\" -c color.ui=never diff | wc -l",
                "find . -name '*.md' -exec grep -l x {} +", "cat <<'E'\nx\nE\ncat a.md", "{ cat a; }",
                "run-heavy.sh --status; df -h /; git -C /r worktree list; git log -3"):
            with self.subTest(command):
                self.assertIn("COST-16", self.reason(shell(command)))

    def test_under_the_room_and_past_the_hand_over_point_it_passes(self):
        self.passes(grown=ROOM - 1)
        self.passes(grown=300)
        self.passes(calls=gs.jline({"type": "system", "compactMetadata": {"trigger": "auto", "preTokens": 9}}), grown=-20)

    def test_a_session_that_briefed_an_agent_passes(self):
        for name in ("Agent", "Workflow", "SendMessage"):
            with self.subTest(name):
                self.passes(calls=reply(70, name, prompt="Implement T1"))
        lead = self.run_of(calls=reply(70, "Agent", prompt="x"))
        self.assertEqual(gs.hook_reason({**lead, **READ}), "")
        with open(lead["transcript_path"], "a", encoding="utf-8") as file:
            file.write(gs.usage(200))
        self.assertEqual(gs.hook_reason({**lead, **READ}), "")

    def test_planning_profiling_and_research_pass(self):
        for name, given in (
                ("Skill", {"skill": "ai-dev-team:technical-design"}), ("Skill", {"skill": "superpowers:brainstorming"}),
                ("Skill", {"skill": "ai-dev-team:project-profiling"}), ("WebSearch", {"query": "x"}),
                ("WebFetch", {"url": "x"}), ("AskUserQuestion", {}),
                ("Read", {"file_path": "/p/references/plan-phases.md"}),
                ("Bash", {"command": "sed -n 1,80p /p/references/request-research.md"}),
                ("Read", {"file_path": "/p/skills/project-profiling/SKILL.md"}),
                ("Write", {"file_path": "/r/.ai-dev-team/workspace/02_plan.md"}),
                ("Edit", {"file_path": "/r/.ai-dev-team/project-profile.md"}),
                ("Bash", {"command": "cat > \"$TEAM_WS/01_spec.md\" <<'E'\nx\nE"})):
            with self.subTest(name=name, given=given):
                self.passes(calls=reply(70, name, **given))
        self.passes({"tool_name": "Read", "tool_input": {"file_path": "/p/references/plan-phases.md"}})
        for name, given in (("Read", {"file_path": "/r/.ai-dev-team/workspace/02_plan.md"}),
                            ("Edit", {"file_path": "/r/.ai-dev-team/workspace/02_tasks.md"}),
                            ("Bash", {"command": "$TEAM_BIN/run-heavy.sh --status; cat .ai-dev-team/project-profile.md"}),
                            ("Skill", {"skill": "ai-dev-team:dev-team"})):
            with self.subTest("no route of its own", name=name, given=given):
                more = reply(63, "Read") if name == "Skill" else ""
                self.assertIn("COST-16", self.reason(calls=reply(62, name, **given) + more))

    def test_a_request_of_the_user_passes(self):
        for said in ("/ai-dev-team:on add a login page", "why is the list slow", ON.replace("continue", "plan the export"),
                     "/ai-dev-team:dev-team research three stacks"):
            with self.subTest(said):
                self.passes(said=said)
        self.passes(calls=gs.user_line("how far is it?"))
        for said in ("/ai-dev-team:on", "/ai-dev-team:on continue", "go on", "Tiếp tục đi nhé", ON):
            with self.subTest(said):
                self.assertIn("COST-16", self.reason(said=said))
        self.assertIn("COST-16", self.reason(calls=gs.user_line(
            "<task-notification>a build ended</task-notification>")))

    def test_without_a_row_to_brief_it_passes(self):
        for rows in ("", "| T1 | list | done | 0 |\n", "| T1 | list | blocked: needs user | 0 |\n",
                     "| T1 | list, held for user | todo | 0 |\n"):
            with self.subTest(rows):
                self.passes(rows=rows)
        self.assertIn("COST-16", self.reason(rows="| T1 | a | blocked: needs user | 0 |\n| T2 | b | fix | 1 |\n"))

    def test_a_hand_off_in_the_middle_of_planning_passes(self):
        for said in ("finish the plan of the export, then its gate", "Phase 3, the user approved the spec",
                     "write its spec", "go on with Phase 2 of the export", "Verify is over. Next: draft the export plan",
                     "plan the next batch, then brief it", "go on planning the export", "**Phase 1**: spec of the export",
                     "finish planning", "T1 done. Plan T3 next", "continue the technical design of the export",
                     "update the spec with the user's answer", "research three stacks", "profile the repo first",
                     "T1 is merged \u2014 plan T3"):
            with self.subTest(said):
                self.passes(rows=TODO + "\n## Notes\n- 10:00 resume: hand-off on box\n  Run: " + said + "\n")
        for said in (
                "Verify T1, its plan is approved", "fix round of T1", "verify T1, write the brief, then update the board",
                "T1 finished Phase 3 plan gate; next: verify T1", "redo the board row of T1", "write the board row, then T1",
                "finish the verifier plan review of T1", "write the brief of T1 from the plan", "finish T1 as the spec says",
                "Phase 3 is done; brief T1", "Phase 2 passed, verify T1", "planning of batch 3 waits; build T1",
                "do not write the plan again, build T1", "brief T1 before you write the next spec",
                "T1 waits for Phase 3 of T9; build T2", "write the test plan of T1", "plan review of T1, then merge",
                "plan T1 is approved, build T1", "research is done; brief T1", "profile the repo is done, brief T1",
                "update the plan row of T1", "update the e2e spec of T1", "research notes of T1 go into its brief",
                "plan T1 review, then merge", "brief T1, the technical design names its files"):
            with self.subTest(said):
                self.assertIn("COST-16", self.reason(
                    rows=TODO + "\n## Notes\n- 10:00 resume: hand-off on box\n  Run: " + said + "\n"))

    def test_only_the_next_step_of_a_hand_off_tells_planning(self):
        note = TODO + "\n## Notes\n- 10:00 resume: hand-off on box\n  **Run**: build T1\n"
        for line in ("**Where to look**: Phase 3 of the plan", "**Each open task**: T1: its developer may write the plan anew"):
            with self.subTest(line):
                self.assertIn("COST-16", self.reason(rows=note + "  " + line + "\n"))
        self.passes(rows=note + "- 10:10 resume add: first write the spec of the export\n")
        self.passes(rows=TODO + "\n## Notes\n- 10:00 resume: hand-off on box\n  write the spec of the export\n")

    def test_other_sessions_pass(self):
        self.passes(switch=False)
        lead = self.run_of()
        guard.prompt_check({**lead, "prompt": "hotfix: fix the header yourself"})
        self.assertTrue(guard.hotfix_active(lead))
        self.assertEqual(gs.hook_reason({**lead, **READ}), "", "a hotfix")
        lead = self.run_of()
        self.assertEqual(gs.hook_reason({**lead, **READ, "cwd": gs.scratch()}), "", "no run")
        self.assertEqual(gs.hook_reason({**lead, **READ, "agent_id": "a1", "agent_type": gs.DEV}), "", "an agent")
        gs.write(lead["transcript_path"], gs.user_line(ON) + gs.usage(200))
        self.assertEqual(gs.hook_reason({**lead, **READ}), "", "the skill is not loaded yet")
        gs.write(lead["transcript_path"], "no json\n")
        self.assertEqual(gs.hook_reason({**lead, **READ}), "")

    def test_calls_side_by_side_are_refused_once(self):
        lead = self.run_of()
        with ThreadPoolExecutor(8) as pool:
            told = list(pool.map(lambda n: guard.start_nudge({**lead, **READ}, lead["cwd"]), range(8)))
        self.assertEqual(sum(bool(one) for one in told), 1)

    def test_a_lost_marker_brings_no_second_refusal(self):
        lead = self.run_of()
        told = gs.hook_reason({**lead, **READ})
        with open(lead["transcript_path"], "a", encoding="utf-8") as file:
            file.write(gs.jline({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "is_error": True, "content": told}]}}))
        for marker in glob.glob(os.path.join(guard.rt.gettempdir(), f"*{lead['session_id']}-start")):
            os.remove(marker)
        self.assertEqual(gs.hook_reason({**lead, **READ}), "")

    def test_a_large_transcript_is_judged_fast(self):
        filler = gs.jline({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "content": "x" * 40_000}]}})
        lead = self.run_of(calls="".join(reply(63, "Read", file_path=f"/a{n}") + filler for n in range(250)),
                           grown=ROOM - 1)
        began = time.process_time()
        self.assertEqual(gs.hook_reason({**lead, **READ}), "")
        self.assertLess(time.process_time() - began, 0.5)


if __name__ == "__main__":
    unittest.main()
