# T32: heavy work waits only on the 90 % gate

Mode: implement, side be. Work in /home/vu-dev/DEV/ai-dev-team. Load `ai-dev-team:implementation`. Read .claude/CLAUDE.md first; its conventions hold.

## What went wrong
In a real run one leader briefed its measuring agent "quiet machine, nothing else runs". A leader of another session saw that, held all its own tests, builds and lint ("quiet period") and told its agents to wait. Then they traded "the machine is free" messages for about two hours. The machine was never shown to be near its limit. The rule that heavy work waits only at 90 % CPU or RAM already exists (SKILL.md Resource budget, resource-budget.md section 2).

## Expected
1. Rule text, rewritten in place under its existing ID, short, no new check number:
   - COST-36 in leader-budget.md: the run-heavy.sh gate is the only reason to hold heavy work for the machine's sake. No session or agent reserves the machine, declares a quiet period, asks another session to pause or holds its own runs because another one measures. The leader queues the command; run-heavy.sh decides.
   - Measuring speed needs no idle machine: old and new version run alternately under the same load, several runs each, the load noted beside the numbers, and the comparison is judged, not one absolute value.
   - A short pointer in SKILL.md's Heavy commands line and in resource-budget.md section 4 (agents read that one). Do not repeat the sentences; check_plugin finds repeats.
   - Unchanged: real conflicts over one stack, database or shared data still run one after another; COST-36's pause when RAM is over the gate, swap is under pressure or the user calls the desktop slow.
2. Guard (COST-36), dev-team leader and team agents only, new content only:
   - Agent (prompt), Workflow (script/args) and SendMessage (message) that reserve the machine or hold work until it is free are denied. SendMessage is not in the PreToolUse matcher of hooks/hooks.json yet: add it, and make sure no other check starts to deny a SendMessage because of that.
   - Deny text: rule ID, the matched words, the fix (send the command through run-heavy.sh now; to measure, alternate old and new and note the load).
   - Denied, for example: "on a quiet machine", "Nothing else runs on this machine meanwhile", "tests wait for \"quiet period over\"", "I need one more quiet stretch, about 35 minutes", "wait for my \"machine is free\" message", "I start nothing heavy until you answer that the machine is free", "tell me when your measuring no longer needs a quiet machine".
   - Allowed, for example: "The machine need not be quiet, start now", "never wait for a quiet machine", "Quiet period over: run the tests now", "the machine is free, go on", "run-heavy.sh waits while CPU or RAM is at 90 %", "wait until T3 is committed", "no two test runs on one database", "Quiet chrome, strong hierarchy", "git diff --quiet". A brief that quotes or explains this rule passes.
   - The user wants this strict: close every channel a hold can go through, not only messages. The same check also covers:
     a. brief files and team notes written with Write, Edit or Bash under .ai-dev-team/workspace (briefs in qa-artifacts included; the board, decisions.md): new text only, so old lines in a file never block an edit;
     b. ScheduleWakeup prompts of the leader (add the tool to the matcher), for example "check whether the other session's measuring is over, then start the test runs";
     c. the Stop check: a leader's turn that ends with a message saying heavy work is held for a quiet or free machine or for another session's measuring is sent back once per such hold, with the fix "queue it through run-heavy.sh now". Use the existing may_block limit so it can never loop.
   - Vietnamese wordings count too, as leaders write to the user in Vietnamese: "chờ máy rảnh", "đợi phiên kia đo xong rồi chạy test", "cần máy yên", "giữ máy". Allowed: "không cần chờ máy rảnh", "máy rảnh rồi, chạy đi", an explanation of the rule.
   - The one legitimate hold passes everywhere: text that names the gate itself (CPU or RAM at or over 90 %, the `queue:` line or ALARM of run-heavy.sh --status, swap pressure, or the user calling the desktop slow).
   - The user's own order to wait ("the user asked to keep the machine free") passes only when the text says the user ordered it.
   - Strict on meaning, still no wrong denials: test both sides for every channel.
3. Tests first (red, then green) in tools/tests/test_guard_team.py (or the test_guard file that fits), the denied and allowed cases above, plus: a session outside the team is never denied, leader_guard: off lifts it.
4. .claude/CLAUDE.md's list of what the guard denies, README.md and the hooks.json description where they list the guard's checks: name the new one in a clause. `rule-checks.sh` counterpart: none, say so in the notes (messages leave no file to check).
5. Do not bump the version, commit or push. Edit nothing under .ai-dev-team except your notes.

## Commands
Related: `python3 -m unittest discover -s tools/tests -p 'test_guard*.py'` through run-heavy.sh; `python3 tools/check_plugin`; `claude plugin validate .`. The leader runs the rest.

## Limits
Small change: aim to finish in about 20 minutes. No named projects in plugin files, all text in English, comments only where the code hides a trap (BASE-6).

## Report
Notes in .ai-dev-team/workspace/04_dev_T32.md (short: files, red and green output, edge cases, `## Self-review`). Final message: `DONE T32` or `BLOCKED T32`, the final rule wording, the patterns, the test counts.
