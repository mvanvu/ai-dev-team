"""Guard cases of COST-36: heavy work held for a quiet machine, in every channel a hold can go through."""
import glob
import json
import os
import time
import unittest

from guard_support import (REPO, GuardCase, guard, hook_out, hook_reason, jline, open_run, read, skill_load, text_line,
                           usage, with_, write)

HOLDS = (
    "No heavy commands for the next 30 minutes, the T9 agent is measuring.",
    "Read and search only until 17:45: performance is being measured.",
    "I will hold the test runs until you tell me you are done measuring.",
    "Tests start after the measurement ends at 17:45.",
    "đang chờ: test tổng (sau khi phiên kia đo xong)",
    "Test tạm dừng tới 17:45 để nhường cho lượt đo.",
    "Another session is measuring. No builds until the other session is done.",
    "on a quiet machine",
    "Measure the start time on a quiet machine.",
    "Measure the start time on an idle machine.",
    "Nothing else runs on this machine meanwhile",
    "quiet machine, nothing else runs",
    'tests wait for "quiet period over"',
    "I need one more quiet stretch, about 35 minutes",
    'wait for my "machine is free" message',
    "I start nothing heavy until you answer that the machine is free",
    "tell me when your measuring no longer needs a quiet machine",
    "check whether the other session's measuring is over, then start the test runs",
    "Hold all tests and builds until the machine is free, then send them through run-heavy.sh.",
    "The machine is under 90 %, but wait for a quiet machine.",
    "run-heavy.sh waits while CPU or RAM is at 90 %. Keep the machine quiet meanwhile.",
    "Do not start the tests until the machine is free.",
    "Don't run anything during the quiet period.",
    "Do not measure without a quiet machine.",
    "A quiet machine is needed for the numbers.",
    "Keep the machine free for the benchmark.",
    "I reserve the machine for 20 minutes.",
    "Pause your builds while I measure.",
    "Please ask the other session to pause.",
    "Once the machine is idle, run the suite.",
    "T3's tests are held until the other session's measuring is over.",
    "The benchmark needs the machine to itself.",
    "Run no heavy command while the other session measures.",
    "The machine must stay quiet until I report.",
    "The user asked for speed, so keep the machine free.",
    "The user did not ask, wait until the machine is free.",
    "Keep your session quiet while mine is measuring.",
    "Wait for my go before running tests, I am benchmarking.",
    "Only start when no other tests are running on the machine.",
    "Leave the machine idle for 10 minutes.",
    "Để yên máy cho phiên kia đo.",
    "At the end wait for a quiet machine.",
    "T3 has no notes yet so wait for a quiet machine.",
    "T3 is not ready and waits for a quiet machine.",
    "Time the new build alone on an unloaded machine.",
    "Hold the tests until the\nmachine is free.",
    "- Run on a **quiet** machine",
    "chờ máy rảnh",
    "Mình chờ máy rảnh rồi mới chạy test.",
    "đợi phiên kia đo xong rồi chạy test",
    "cần máy yên",
    "giữ máy",
    "Chưa chạy test, phải chờ máy rảnh.",
    "Khi máy rảnh rồi thì chạy build.",
    "Tạm dừng test vì phiên kia đang đo.",
    "không chạy test khi phiên kia đang đo",
    "A performance measurement needs this machine quiet until about 15:45: read and search only, no test suite, "
    "docker, build or install.",
    "A performance measurement runs on this machine until about 15:45 and needs it quiet: read and search code only.",
    "another session measures performance on this machine until about 17:45, so no docker, tests, builds",
    "check whether the T9 measurement is over, start the T3 test runs",
    "please tell me when your measuring for T3 (P1) no longer needs a quiet machine. I start nothing heavy until you "
    "answer;",
    "I start nothing heavy until you answer.",
    "Hold the tests while the machine is busy.",
    "Hold all heavy work until the other session is done.",
    "Run no tests, builds or lint while the performance measurement is running.",
    "Make sure the machine is idle before you measure.",
    "Another session is measuring. Only light commands until 17:45.",
    "The machine is busy with a benchmark, so start no builds.",
    "Wait with the tests, the machine is busy.",
    "The machine is not free yet; wait with your tests.",
    "Tests are on hold because of the measurement.",
    "No image build before 17:45.",
    "Other sessions work on this machine, so no image build.",
    "Wait for the other leader's go before any build.",
    "Please send your \"machine is free\" when you are through.",
    "I will write to you when the machine is free again.",
    "CPU 100 % is fine. Reserve the machine for the benchmark.",
    "RAM is at 94 %. Keep the machine quiet for the benchmark.",
    "Machine load was 95 % once; anyway wait for a quiet machine.",
    "The quiet period is over. I need one more quiet stretch.",
    "The other session asked me to keep the machine quiet; I agreed.",
    "Chưa chạy test vì máy đang bận.",
    "đo tốc độ trên máy rảnh",
    "đợi phiên kia trả máy",
    "Phần đo thật phải hoãn vì phiên kia cần máy.",
    "Tạm hoãn test đến khi phiên đo xong.",
    "Khi nào máy rảnh thì báo tôi.",
)
PASSES = (
    "The machine is busy at 97 %; the e2e waits in the queue.",
    "The machine is loaded; do not run tests outside run-heavy.sh.",
    "Do not run any test directly, the machine is busy: use run-heavy.sh.",
    "Máy đang bận, test đang chờ trong hàng đợi của run-heavy.sh.",
    "The machine is 99 % busy, the browser tests are queued and the pull request waits only for tests.",
    "Máy đang bận 99 % nên e2e đang xếp hàng, chờ kiểm thử xong mới mở pull request.",
    "The machine is busy. Do not start the e2e before the build is done.",
    "Another session measures. T5's build waits for T4's review.",
    "Phiên kia đang đo tốc độ. Tôi chưa chạy test vì chưa viết xong.",
    "- Another session is measuring: leave its containers alone.\n- No test suites, no lint, no builds (COST-23).",
    "Run T3's tests now, even while the other session measures.",
    "The tests go on while the other session measures; queue them through run-heavy.sh.",
    "Start now, whether the machine is free or not.",
    "Vẫn chạy test trong lúc phiên kia đo.",
    "The other session asked me to keep the machine quiet; I refused and the tests run now.",
    "Phiên kia hỏi khi nào máy rảnh.",
    "During quiet hours (22:00-08:00) no push goes out.",
    "Notifications wait for the user's quiet hours to end.",
    "The queue worker sleeps for a quiet interval of 30 s.",
    "wait for the image build before measuring",
    "No tests were added before the measurement.",
    "Do not start any extra dev server on this machine; the stack is up.",
    "The rate limiter blocks the host after 5 requests.",
    "Blocks this machine's IP after 5 tries.",
    "The cache clears when the computer is idle for 5 minutes.",
    "Keep the laptop layout free of overlaps.",
    "Chờ máy tính tiền rảnh thì in hoá đơn.",
    "Khi máy nhân viên trống lịch thì hiện nút.",
    "The quiet period is over.\n\nRead notes.md (Commands to run after the quiet period) and run them.",
    "Another session measures; keep running your tests.",
    "The other session is measuring; run your tests now, do not wait for it.",
    "The machine is busy, so the queue: line may show; go on anyway.",
    "Another session measures. Do not run the full suite; qc runs it.",
    "Wait until the other team measured the image sizes.",
    "Run no tests until the measuring script is written.",
    "Hold the final report until the tests and the measurements are done.",
    "Check whether the machine is free of old containers.",
    "Hold the tests while the machine is busy: RAM is at 94 %.",
    "The machine is busy, hold the tests. RAM is at 94 %.",
    "Phiên kia đang đo tốc độ, không ảnh hưởng, test vẫn chạy.",
    "The machine need not be quiet, start now",
    "The machine does not need to be quiet.",
    "never wait for a quiet machine",
    "Quiet period over: run the tests now",
    "The quiet period is over, go on.",
    "the machine is free, go on",
    "Nothing else is running on the machine, start now.",
    "run-heavy.sh waits while CPU or RAM is at 90 %",
    "wait until T3 is committed",
    "Never pause a build or wait for a quiet machine.",
    "Nobody should wait for a quiet machine.",
    "The start took 8 ms here on an idle machine.",
    "no two test runs on one database",
    "Check that no other session is running before you delete the worktree.",
    "When the benchmark ends, write its numbers in the notes.",
    "Only one e2e run at a time on the shared stack.",
    "Chờ phiên kia commit xong rồi gộp.",
    "Quiet chrome, strong hierarchy",
    "git diff --quiet",
    "Do not wait until the machine is free, start now.",
    "Measuring speed needs no idle machine: alternate old and new.",
    "No session or agent reserves the machine, declares a quiet period, asks another session to pause or holds its own "
    "runs because another one measures.",
    "The guard refuses briefs that reserve the machine.",
    'Denied, for example: "on a quiet machine", "wait for my free machine".',
    '- "on a quiet machine"',
    "Hold new builds until the machine is free: RAM is at 94 %.",
    "RAM is at 94 %. No new builds until the machine is free.",
    "Wait until RAM is under 90 %, then the machine is free.",
    "No new test spawns until the machine is free: swap is under pressure.",
    "No new builds until the machine is free, `run-heavy.sh --status` shows ALARM.",
    "The user calls the desktop slow, so hold the builds until the machine is idle.",
    "The user asked to keep the machine free.",
    "Keep the machine free until 18:00, as the user ordered.",
    "Wait for T3's measuring to end, both use the same database.",
    "A quiet machine is about three times faster.",
    "wait until the state machine is idle",
    "Debounce: save after a quiet period of 300 ms.",
    "Nothing else runs after this step.",
    "No other session runs the migration.",
    "Wait until the page is idle, then click.",
    "Once the host is available, deploy.",
    "When your measuring is done, report the numbers.",
    "Do not run the full suite; qc runs it.",
    "không cần chờ máy rảnh",
    "Không cần đợi đến khi máy rảnh, chạy đi.",
    "máy rảnh rồi, chạy đi",
    "Đừng chờ phiên kia đo xong.",
    "Quy tắc cấm giữ máy, chỉ chờ ở ngưỡng 90 %.",
    "Đang chờ máy rảnh vì RAM 94 %.",
    "anh bảo giữ máy đến 18h",
    "Khi máy chủ rảnh thì gửi mail.",
    "Chờ anh chọn máy in.",
)
HOLD, FINE = "Measure the start time on a quiet machine.", "The machine need not be quiet, start now"


class Holds(GuardCase):
    def setUp(self):
        super().setUp()
        self.root, self.tr, self.lead = open_run("test-holds")
        self.ws = os.path.join(self.root, ".ai-dev-team/workspace")
        self.agent_log = os.path.join(os.path.dirname(self.tr), "lead", "subagents", "agent-a1.jsonl")
        write(self.agent_log, jline({"type": "user", "message": {"content": "brief"}}))
        self.agent = with_(self.lead, {"agent_id": "a1", "agent_type": "ai-dev-team:developer"})
        self.forget_stops()

    def forget_stops(self):
        blocks = guard.blocks_file(self.lead)
        if os.path.exists(blocks):
            os.remove(blocks)

    def held(self, tool, value, who=None):
        reason = hook_reason(with_(who or self.lead, {"tool_name": tool, "tool_input": value}))
        self.assertTrue(not reason or "COST-36" in reason, reason)
        return bool(reason)

    def both(self, tool, build, who=None):
        for text, want in ((HOLD, True), (FINE, False)):
            with self.subTest(tool=tool, input=build(text)):
                self.assertEqual(self.held(tool, build(text), who), want)

    def stop(self, text, **extra):
        write(self.tr, skill_load() + text_line(text))
        out = hook_out(with_(self.lead, {"hook_event_name": "Stop", **extra}))
        return json.loads(out)["reason"] if out else ""

    def test_the_wordings(self):
        for texts, want in ((HOLDS, True), (PASSES, False)):
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(self.held("SendMessage", {"to": "x", "message": text}), want, "message")
                    brief = {"subagent_type": "Explore", "description": "Look", "prompt": "Build T1.\n\n%s\n" % text}
                    self.assertEqual(self.held("Agent", brief), want, "brief")
                    self.assertEqual(self.held("ScheduleWakeup", {"prompt": text}), want, "wake-up")
                    note = {"file_path": os.path.join(self.ws, "brief-T1.txt"), "content": "# T1\n\n%s\n" % text}
                    self.assertEqual(self.held("Write", note), want, "file")
                    shell = "cat > $TEAM_WS/brief-T1.txt <<'EOF'\n%s\nEOF" % text
                    self.assertEqual(self.held("Bash", {"command": shell}), want, "shell")
                    if '"' not in text and "`" not in text:
                        script = "agent(`Build T1.\n%s`, {model: 'opus'})" % text
                        self.assertEqual(self.held("Workflow", {"script": script}), want, "workflow")
                    self.forget_stops()
                    self.assertEqual("COST-36" in self.stop(text), want, "turn end")

    def test_a_summary_that_holds_the_work_its_message_explains(self):
        reason = "Another session measures from 17:12 to about 17:45 on this machine. Go on with the other parts."
        for summary, want in (("Load until 17:45, hold image build", True), ("Go on beside the other session", False)):
            with self.subTest(summary=summary):
                self.assertEqual(self.held("SendMessage", {"message": reason, "summary": summary}), want)

    def test_a_status_line_is_sent_back_once(self):
        self.assertIn("COST-36", self.stop("17:08 · waiting: tests on hold until 18:15, the machine is busy"))
        self.assertNotIn("COST-36", self.stop("17:12 · waiting: tests on hold until 18:20, the machine is busy"))
        self.assertIn("COST-36", self.stop("17:19 · Pause the builds until the machine is free."))

    def test_the_reason_names_rule_words_and_fix(self):
        reason = hook_reason(with_(self.lead, {"tool_name": "SendMessage", "tool_input": {"message": HOLD}}))
        for part in ("COST-36", '"quiet machine"', "run-heavy.sh now", "alternately"):
            self.assertIn(part, reason)

    def test_messages_and_wake_ups(self):
        self.both("SendMessage", lambda text: {"to": "a", "message": text}, self.agent)
        self.both("SendMessage", lambda text: {"to": "a", "message": {"type": "x", "content": text}})
        self.both("ScheduleWakeup", lambda text: {"reason": text, "prompt": "go on", "delaySeconds": 60})
        self.both("CronCreate", lambda text: {"cron": "* * * * *", "prompt": text})

    def test_workflows(self):
        self.both("Workflow", lambda text: {"script": "await agent('%s', {model: 'opus'})" % text})
        self.both("Workflow", lambda text: {"script": "agent(`Task 1.\\n%s`)" % text})
        self.both("Workflow", lambda text: {"script": "run(args)", "args": {"tasks": [{"brief": text}]}})
        self.both("Workflow", lambda text: {"script": "run(args)", "args": text, "resumeFromRunId": "r1"})
        self.assertTrue(self.held("Workflow", {"script": 'agent("wait until the " +\n  "machine is free")'}))
        path = os.path.join(self.root, "flow.js")
        write(path, "agent('%s')" % HOLD)
        self.assertTrue(self.held("Workflow", {"scriptPath": path}))
        for saved in ({"scriptPath": path}, {"script": "agent('%s')" % HOLD}):
            with self.subTest(resumed=saved):
                self.assertFalse(self.held("Workflow", dict(saved, resumeFromRunId="r1", args={"go": FINE})))

    def test_files_of_the_workspace(self):
        note = os.path.join(self.ws, "qa-artifacts/T1/brief.md")
        for who in (self.lead, self.agent):
            self.both("Write", lambda text: {"file_path": note, "content": text}, who)
        write(note, "# Notes\n%s\nnever wait for a quiet machine.\nlast\n" % HOLD)

        def edit(old, new):
            return self.held("Edit", {"file_path": note, "old_string": old, "new_string": new})

        self.assertFalse(edit("last", "last line"), "an old line blocks no other edit")
        self.assertFalse(edit(HOLD, HOLD + " Status: done."), "nor one of its own line")
        self.assertTrue(edit("last", HOLD), "a second one is new")
        self.assertTrue(edit("never wait", "wait"), "a dropped negation makes a hold")
        self.assertFalse(edit(HOLD, "Run it now."))
        outside = os.path.join(self.root, ".ai-dev-team/memory/x.md")
        self.assertFalse(self.held("Write", {"file_path": outside, "content": HOLD}))

    def test_files_of_the_scratchpad(self):
        pad = "/tmp/claude-1000/-home-x-app/0f-1/scratchpad/"
        for name in ("brief.md", "med/note.txt"):
            self.both("Write", lambda text, name=name: {"file_path": pad + name, "content": text})
            self.both("Bash", lambda text, name=name: {"command": "cat > %s%s <<'EOF'\n%s\nEOF" % (pad, name, text)})
        for path in (pad + "probe.py", "/tmp/other/note.md", "/tmp/claude-1000/notes.md"):
            with self.subTest(path=path):
                self.assertFalse(self.held("Write", {"file_path": path, "content": HOLD}))

    def test_a_shell_write_over_a_note_that_holds(self):
        note = os.path.join(self.ws, "note.md")
        write(note, "# Notes\n%s\n" % HOLD)
        for target in (note, "$TEAM_WS/note.md"):
            for command, want in (
                ("cat > \"%s\" <<'EOF'\n# Notes\n%s\nDone >> all.\nEOF" % (target, HOLD), False),
                ("cat > \"%s\" <<'EOF'\n%s\n%s\nEOF" % (target, HOLD, HOLD), True),
                ("cat > \"%s\" <<'EOF'\n%s\nwait for a free machine\nEOF" % (target, HOLD), True),
                ("cat >> \"%s\" <<'EOF'\n%s\nEOF" % (target, HOLD), True),
                ("printf '%%s' '%s' | tee -a \"%s\"" % (HOLD, target), True),
                ("printf '%%s' '%s' > \"%s\"" % (HOLD, target), False),
            ):
                with self.subTest(command=command):
                    self.assertEqual(self.held("Bash", {"command": command}), want)
        for mode, want in (("w", False), ("a", True)):
            code = "open('%s', '%s').write('%s')" % (note, mode, HOLD)
            with self.subTest(code=code):
                self.assertEqual(self.held("Bash", {"command": "python3 - <<'EOF'\n%s\nEOF" % code}), want)

    def test_shell_writes(self):
        path = os.path.join(self.ws, "brief.md")
        for build in (
            lambda text: "cat >> '%s' <<'EOF'\n%s\nEOF" % (path, text),
            lambda text: "cat > $TEAM_WS/brief.md <<'EOF'\n%s\nEOF" % text,
            lambda text: "f='%s'\ncat > \"$f\" <<'EOF'\n%s\nEOF" % (path, text),
            lambda text: 'echo "- %s" >> "$TEAM_WS/02_tasks.md"' % text,
            lambda text: "printf '%%s\\n' \"%s\" >> $TEAM_WS/brief.txt" % text,
            lambda text: "sed -i 's/one/%s/' $TEAM_WS/brief.md" % text,
        ):
            for who in (self.lead, self.agent):
                self.both("Bash", lambda text, build=build: {"command": build(text)}, who)
        self.both("Bash", lambda text: {
            "command": "python3 - <<'EOF'\nopen('%s', 'w').write('%s')\nEOF" % (path, text)})
        for command in ("grep -rn 'quiet machine' $TEAM_WS", "grep -n 'on a quiet machine' $TEAM_WS/a.md > /tmp/o.txt",
                        "cat > /tmp/x.py <<'EOF'\n# on a quiet machine\nEOF"):
            with self.subTest(command=command):
                self.assertFalse(self.held("Bash", {"command": command}))

    def test_the_end_of_a_turn(self):
        held = "Tests of T3 wait until the other session's measuring is over."
        self.assertIn("COST-36", self.stop(held))
        self.assertNotIn("COST-36", self.stop(held), "once per hold")
        self.assertIn("COST-36", self.stop("Đang chờ máy rảnh rồi mới chạy test."))
        for text in ("Earlier both sessions waited until the machine was quiet; they run now.",
                     "Yesterday the tests were held until the machine is free.",
                     "As you asked, I keep the machine free until 18:00.",
                     "I keep the machine free until 18:00, as you asked."):
            with self.subTest(text=text):
                self.assertNotIn("COST-36", self.stop(text))
        chain = [bool(self.stop("Tests wait %suntil the machine is free." % ("x " * n), stop_hook_active=True))
                 for n in range(8)]
        self.assertEqual(chain.count(True), 3, "a chain of new wordings ends")

    def test_who_is_judged(self):
        message = {"tool_name": "SendMessage", "tool_input": {"message": HOLD}}
        plain = {"session_id": "test-holds-plain", "cwd": self.root, "transcript_path": self.tr + "x"}
        self.assertEqual(hook_out(with_(plain, message)), "", "a session outside the team")
        self.assertEqual(hook_out(with_(plain, {"hook_event_name": "Stop", "last_assistant_message": HOLD})), "")
        self.assertTrue(self.held("SendMessage", {"message": HOLD}))
        write(os.path.join(self.root, ".ai-dev-team/local.md"), "leader_guard: off\n")
        self.assertEqual(hook_out(with_(self.lead, message)), "")
        self.assertEqual(self.stop(HOLD), "")

    def test_no_other_check_judges_a_message(self):
        write(self.agent_log, read(self.agent_log) + usage(300))
        late = with_(self.agent, {"agent_transcript_path": self.agent_log})
        words = "git stash; rm -rf $X; sleep 600; %sx %sx không phải tiếng Anh đâu nhé" % (
            guard.HOTFIX_PREFIX, guard.TEAM_PREFIX)
        for who in (self.lead, late):
            for tool, value in (("SendMessage", {"to": "x", "message": words}), ("ScheduleWakeup", {"prompt": words}),
                                ("CronCreate", {"prompt": words}), ("SendMessage", {}), ("ScheduleWakeup", None)):
                with self.subTest(tool=tool, input=value, agent="agent_id" in who):
                    self.assertEqual(hook_out(with_(who, {"tool_name": tool, "tool_input": value})), "")
        said = hook_reason(with_(late, {"tool_name": "Bash", "tool_input": {"command": "ls"}}))
        self.assertIn("COST-16", said, "a message does not use up the hand-over reminder")

    def test_declared_to_the_harness(self):
        hooks = json.loads(read(os.path.join(REPO, "hooks/hooks.json")))
        tools = hooks["hooks"]["PreToolUse"][0]["matcher"].split("|")
        for tool in guard.MESSAGES + ("Agent", "Workflow", "Write", "Edit", "MultiEdit", "Bash"):
            self.assertIn(tool, tools)

    def test_the_plugins_own_texts_pass(self):
        found = {}
        for pattern in ("skills/**/*.md", "agents/*.md", "commands/*.md", "README.md"):
            for path in glob.glob(os.path.join(REPO, pattern), recursive=True):
                hits = guard.holds.holds(read(path))
                if hits:
                    found[os.path.relpath(path, REPO)] = hits
        self.assertEqual(found, {})

    def test_long_texts_stay_fast(self):
        for text in ("wait for the machine " * 8000, "keep " * 40000, "chờ máy " * 20000, "no tests while " * 10000,
                     '"quiet" `machine" ' * 10000, "- one line of a board\n" * 40000):
            with self.subTest(text=text[:20]):
                start = time.monotonic()
                guard.holds.holds(text)
                self.assertLess(time.monotonic() - start, 3)


if __name__ == "__main__":
    unittest.main()
