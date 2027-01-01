# Review T46 — round 0, commit 656826c

Probes: `qa-artifacts/T46/review/probe.py` (Stop check, in the harness of the changed tests), `gateprobe.sh` (verdict-gate, review-coverage), `more.py`, `wf.mjs`, `real.py` and `live.py` (real agent logs, read only).

## Findings

[major] [fixed] tools/team_tool/guard/rules.py:2082 — F1: an ended verifier is not counted on real agent logs
Scenario: the spawn's time comes from `session_began(log)`, the first line that holds `"user"`. The first line of a real agent log is an attachment (`renderedRole: "user"`) with the time of the leader's own prompt: in 116 of the last 144 logs of this project the time is off by more than a minute, in those looked at by 3 to 64 minutes (every agent of the current session "began" when the user typed the first prompt). Developer done 12 minutes ago, a fresh `Verify T1` ran from minute 10 to minute 3: the turn is sent back as "no verifier was started". The same case with an old reviewer passes. The tests miss it because they write a log whose first line is the brief.
The same first line makes `agent_brief` return '' for 128 of the 144, so the mode and task in the first words of a brief are never read; only the description is.
Fix: read time and brief from the first line whose `type` is `user`, in one helper used by both, and give `turn_end` and `run_of` a log with the real first line.

[major] [fixed] tools/team_tool/guard/rules.py:2084 — F2: a message about another task changes what a verifier is counted for
Scenario: `built_tasks(text)` takes every task the message mentions. (a) T1 and T2 are built, only T2 has a verifier; "Verify T2: commit abc1234. T1 is built too, its files are not yours", or "T1 is committed at abc1234, take it in" to T2's verifier: T1 counts as verified and its missing verification is never asked. `tasks_without_prepare` reads the same field. (b) T1's verifier still runs, the fix is in, and its last message was "T2 is committed at abc1234, go on": T1 is sent back.
Fix: take the message's task only when it opens with a mode word and a task (`own_tasks` of that opening), else keep the agent's own tasks.

[major] [fixed] tools/team_tool/guard/rules.py:2150 — F3: a running verifier that got `PLAN_PASS` is counted as not verifying
Scenario: the flow of e2e-quality §2 for a task without Prepare: `Verify T1` starts, the leader sends "PLAN_PASS T1: write the specs" while it tests, it sends `PARTS`, the fix passes the DONE gate while it still tests. Its last turn has mode `plan`, so the turn is sent back though the verifier is at work. `PLAN_FAIL` does the same.
Fix: a `PLAN_PASS` / `PLAN_FAIL` message keeps the mode of the turn before it (`prepar` stays `prepar`, a Verify stays a Verify).

[major] [fixed] skills/project-profiling/references/rule-checks.sh:1466 — F4: an approval that names the old verdict passes the gate unchecked
Scenario: last line `APPROVED T1 (round 1 was CHANGES_REQUESTED)` with a part in `fix`, or with an open `[major]`: `final` becomes "changes", exit 0 and "verdict-gate ok". The contract says the word that opens the line is the verdict. Narrow, but the gate is what should catch it.
Fix: test the opening word only: `/^[^A-Z]*CHANGES_REQUESTED/ ? "changes" : /^[^A-Z]*APPROVED/ ? …`, with this line as a test case.

[minor] [fixed] tools/team_tool/guard/rules.py:936 — F5: two verifiers block each other's project-file edits
The contract and the T44 text of BASE-50 say "guard: while a developer runs"; the guard also refuses beside any running verifier. A verifier told to put approved drafts into the suite is refused with Write while another task is being verified (`cp` passes). Align one with the other.

[minor] [fixed] tools/team_tool/guard/rules.py:1892 — F6: the send-back advises what Phase 4 forbids
"after a fix `Re-check T1`, also when it still tests other parts": the T44 text sends Re-check only once the final line is in. Drop the clause.

[minor] [fixed] skills/project-profiling/references/rule-checks.sh:1471 — F7: `[fixed]` counts anywhere in the line
`[major] src/a.ts:3 - the label [fixed] is never shown` passes as closed; the contract places the mark right after the severity.

[minor] [fixed] tools/team_tool/guard/rules.py:2080 — F8: a verifier messaged by name
A `SendMessage` to a name has no turn; the log's own time no longer helps an ended verifier, as it did for a reviewer. The notes call this "as before". No such message in this project's transcripts (147 by id).

[minor] [fixed] tools/team_tool/guard/rules.py:2600 — F9: an unwrapped docstring line of about 140 characters.

Leftovers, older than this task: `### [major] …` and `[Major] …` are not seen as open findings; `review-coverage` can never cover a file with a non-ASCII name (git prints it quoted).

## Checked and right
- One or two verifiers, old reviewer or qc alone or beside a new one: one satisfies the check; none counted as two missing.
- A missing verifier is asked once per round and not again; an interim list alone is no verdict for the gate; `[fixed]` marks, a `fixed` cell, `BLOCKED`, a group file, CRLF and the old reviewer and qc forms are read as the contract says.
- review-coverage: two files, a file name with a space, `--` scope, a missing file (64).
- Workflow script with the default and the empty prefix: agent types, models and skill names right.
- Time: `agents_by_task` 0.17 s on a 70 MB transcript, 0.04 s on real ones.
- Tests: test_guard2_rows 17, test_guard3_context 32, test_guard3_speed 24, test_scripts2_misc 9, all OK; `tools/check_plugin` ok.
- BLOCKED-STEP: a merged copy of task/t44 and task/t46 in the scratch folder, denied by the guard (BASE-11) at the branch change. The two halves were compared by reading; `check_plugin` on the merged tree is open.

## Files read
| File | Status |
|---|---|
| skills/dev-team/references/final-review.workflow.js | read |
| skills/project-profiling/references/rule-checks.sh | read |
| skills/project-profiling/references/run-heavy.sh | read |
| tools/check_plugin/base6.py | read |
| tools/check_plugin/shell.py | read |
| tools/team_tool/golden.py | read |
| tools/team_tool/guard/notes.py | read |
| tools/team_tool/guard/rules.py | read |
| tools/team_tool/guard/session.py | read |
| tools/team_tool/snippets/board.py | read |
| tools/team_tool/snippets/close.py | read |
| tools/team_tool/snippets/review.py | read |
| tools/tests/guard_support.py | read |
| tools/tests/test_guard2_rows.py | read |
| tools/tests/test_guard3_context.py | read |
| tools/tests/test_guard3_speed.py | read |
| tools/tests/test_scripts2_misc.py | read |

## Rule check T46
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | 17 files, all in the task's file line; each change serves the new role or its old names |
| BASE-2 | fail | F4 (the opening word is the verdict); F5 (guard wider than the contract) |
| BASE-6 | pass | added comments read one by one: constraints only, none over 3 lines, none tells history |
| BASE-7 | pass | commit 656826c: imperative English, no attribution |
| BASE-8 | pass | no dependency added; `namedtuple` is standard library |
| BASE-9 | pass | no new input boundary; file arguments stay quoted in review_coverage and verdict_gate |
| BASE-16 | pass | `belongs`, `session_began`, `report_events` reused; no second reader of group names found |
| BASE-20 | pass | no reader left of `prepare_qc_missing`, `qc_accounted`, `SIGN_OFF`, `VERIFY_BRIEF` in tools |
| BASE-22 | pass | new names follow their neighbours (`verifier_write_denied`, `prepare_accounted`) |
| BASE-25 | pass | `check_plugin` ok here on the commit; `plugin validate` in the notes |
| BASE-32 | fail | "checks decide by agents and states" is broken by F1 to F3; "no check is lost" holds for the gate forms, old types are still read |
| BASE-47 | fail | F1: `session_began` was taken to agent logs, whose first line differs; the notes name only the reuse |
| BASE-56 | pass | no option or setting beyond the brief |
| COST-19 | fail | F2: a mention of T1 in a message to T2's verifier also answers the Prepare check |
| COST-23 | pass | no proof scripts; two mutations in the notes |
| COST-30 | n-o | rule for the round, no fix round yet |
| COST-31 | fail | the listed cases "wording where it should read agents and states" and "sent back wrongly" are present (F1 to F3) |

n-a for this task (no screen, shared data, schema, container, other repository or outside system): BASE-10, BASE-12, BASE-21, BASE-23, BASE-26, BASE-27, BASE-28, BASE-30, BASE-33, BASE-35, BASE-36, BASE-37, BASE-38, BASE-39, BASE-42, BASE-44, BASE-45, BASE-46, BASE-48, BASE-52, BASE-53, BASE-55, and the COST items on browsers, builds, goldens and merges.

CHANGES_REQUESTED T46

## Round 1 — diff 7a6bc80..550b7de

F1 to F9 are fixed, each checked with my probes, not by the notes: `probe.py` 10 of 10, `gateprobe.sh` right but for the two older forms, drafts beside another verifier allowed, `agent_start` right on all 145 real agent logs of this project (`real.py`).
The holds.py part: 32 report fixtures of the repository with the other party named as qc, verifier and developer, as hand-back and as last message: no result differs from the version before the change.

The texts and the guard fit (`flow.py`, one run played step by step): Prepare, `PLAN_PASS`, DONE, `Verify T1`, `PARTS` with the fix beside the running verifier, fix in while it tests on, final line, `review waits:`, five wordings of the re-check, two verifiers, a hand-over, the notes `T1 verifiers:`, `no prepare:`, `route: light tier`. Sent back only where a verifier was really missing.

Open, none holds approval:

[minor] tools/team_tool/guard/rules.py:2048 — R1: a mode behind the export line of a brief is not read
Scenario: description "T1 check set", brief `export TEAM_BIN=…`, then "Prepare T1": a running one counts as verifying, so a `Verify T1` the leader forgot is not asked for until it ends. The same brief without the export line is read right, and so is a description "Prepare T1".
Fix: skip `export` lines in `OPENING`, or one sentence in Phase 4: the description opens with mode and task.

[minor] tools/team_tool/guard/rules.py:2088 — R2: a plan's reviewer told "Read the drafts of T1 against the plan" counts as verifying T1
Scenario: e2e-quality §2 has it read the drafts at `PREPARED` and gives no words for that message. Without a mode word the turn gets mode '', so a missing verifier of T1 is not asked for. "Plan review T1: round 2" is read right.
Fix: a message without a mode word keeps `plan`, `threat`, `final`, `full` and `sign` of the turn before it.

The two limits the developer names, both minor and accepted:
- "Verify T1 list and T2 form" counts for T1 only: one needless send-back at most. "Verify T1, T2" and "T1 and T2" count for both.
- A verifier moved from T1 to T2 in one run counts for T1 until the run ends: the texts give each task its own verifier, and the question comes at the next turn end.

Leftover, older than this task: a report that holds tests because qc or the verifier measures passes COST-36; the same words about a developer are refused.

Tests: test_guard3_speed 30, test_guard3_context 32, test_guard_holds 23, test_guard_team 14, test_scripts2_misc 9, test_guard2_rows 17, test_guard3_hook 13, test_guard3_final 11, all OK; `tools/check_plugin` ok on the tree with both halves, which closes the open step of round 0.

Files of the round, all read: rule-checks.sh, guard/holds.py, guard/rules.py, guard/session.py, guard_support.py, test_guard3_context.py, test_guard3_speed.py, test_guard_holds.py, test_guard_team.py, test_scripts2_misc.py.

| Rule | Result | Evidence |
|---|---|---|
| BASE-2 | pass | F4, F5: gateprobe.sh, more.py |
| BASE-6 | pass | added comments read: constraints only |
| BASE-32 | pass | F1 to F3: probe.py, flow.py |
| BASE-47 | pass | `agent_start` in all three readers of an agent's first line; no reader of `agent_brief` left |
| COST-19 | pass | flow.py, prepare check |
| COST-30 | pass | all findings in this round, on the same row |
| COST-31 | pass | real log shape in `gs.agent_log`; the listed cases have tests |

APPROVED T46
