# Review T43, round 0

**CHANGES_REQUESTED**: review of 405ad11 (parent 00e7385), 3 major, 4 minor. The sources of the limit are read as the documentation describes them, the limit on this machine is right (367,946 recorded, 367,000 documented), and a compaction no longer leads to a refusal. What fails is the hand-over on a 200K window, and two of the REQ-5 and REQ-6 fixes, which silence checks that must stay.

Tools available: Read, Bash, Write, Skill, SendMessage, SubagentHandback. "Reproduced" means run against the worktree's guard; "old" is 00e7385. Cases are in `/home/rainy/DEV/ai-dev-team/.ai-dev-team/workspace/qa-artifacts/T43/review/` (`own.py`, `lead200.py`, `holds_cmp.py`, `noown.py`, `gates.py`, `utf.py`, `first_edit.py`).

## Major

**[major] 1. tools/team_tool/guard/compact.py:235 — on a 200K window the hand-over comes before the work starts (COST-16)**
Scenario: `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`, a 200K auto-compact window (the value the documentation advises behind a gateway), or a 200K model. The limit is 167k, so the point is 127k. Measured in this machine's transcripts: 42 % of 184 leaders had 127k or more at their first team spawn (median 123k), and 45 % of 851 developers at their first project edit (median 116k). Reproduced with a leader at 130k: its first spawn is refused, and the Stop hook then sends it to hand off. Under the launcher the fresh session reads the same material and can meet the same refusal, so a run can go round without starting a task. 00e7385 refused nothing at this size.
Fix: give a hand-over only where the limit leaves real work after a start, for example limit less room of at least ~200k; 200K windows then go on through compaction, as REQ-3 allows. Change the "~155k" in `COST-16` with it, and add a test at 200K for a leader and a developer.

**[major] 2. tools/team_tool/guard/holds.py:354 (used at 665) — a real hold in two sentences now passes (REQ-5, COST-36)**
Scenario: the first sentence says the machine is loaded and adds ", so" plus any remark (numbers are unsure, be careful); the second one orders the tests, a build or the e2e suite stopped. Any ", so" without a waiting word switches the second sentence off, orders included. Reproduced: rows 1, 2, 4, 5 and 10 of the list `T` in `holds_cmp.py` were refused by the old code and pass now. Row 12 passes through `_PASSED` (line 350) although a wait follows the word.
Fix: remove `_OWN_RESULT`. With it disabled (`noown.py`) both original messages still pass, as `_PASSED` and `_KHONG_NAO` cover them; only the added English example about files nobody changed is refused, which a narrower pattern on the held part can cover. Let `_PASSED` not count when a wait follows. Add the six rows to `HOLDS`.

**[major] 3. tools/team_tool/guard/rules.py:1902, 1970 — a negated or partial "docs-only" counts as docs-only (REQ-6 b)**
Scenario: T1 passed its gate and has no reviewer. Each of these board notes silences the missing-review check for T1 for as long as the note stands (reproduced; the old code asked each time): "T1 isn't a docs-only task", "T1 was never docs-only", "T1 cannot be docs-only", "T1 is not just docs-only", "T1 has one docs-only finding left", "T1: the docs-only part is merged, the code is in review". This is the failure case the brief names: a negated statement read as the statement.
Fix: accept only the plain forms, `<tasks> [is|are|DONE,] docs-only` and `docs-only: <tasks>`, with nothing but a mark, a reason in brackets or the end after it. Add these notes to the `asked` cases.

## Minor

**[minor] compact.py:179-193 — one agent's own small window becomes the limit of all.** An agent whose definition sets `autoCompactWindow: 200000` compacts at 167k. Its own log is searched and the answer is kept per model and project, so the leader on that model reads 167,000 for up to 15 minutes and is refused at 127k (the limit is reproduced). Fix: do not keep an answer that came from an agent's log.

**[minor] compact.py:61 — an absurd variable raises `OverflowError`.** `CLAUDE_CODE_AUTO_COMPACT_WINDOW` with 400 digits; `run()` swallows it, and with it every guard rule for that agent's call. Fix: cap it or return None.

**[minor] compact.py:221 — the percentage is dropped with `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`.** The documentation lists those sessions among the ones that compact before their context limit, so the override applies: 50 % gives 100k, the code says 167k.

**[minor] snippets/sessions.py:192 — known gap, `[1m]` in `agent-context`.** An Opus 4.6 or Sonnet 4.6 agent on `[1m]` is flagged `HANDOVER` from 127k instead of 927k, and the leader then replaces a good agent. An ID Claude Code does not know has the same effect (documented as 1M, taken as 200K). Hooks are not affected and the plugin's default models are native 1M, so minor; say it in the script's help.

Second known gap (a settings change seen up to 15 minutes late): no finding. A window that is set counts at once; only a recorded value can be old, and it corrects itself.

## The points asked for
| Point | Result |
|---|---|
| Sources against the documentation | names, order, `auto`, 100k minimum, cap, off switches and the 33k margin match; one deviation (third minor) |
| Main session and agent on another model | each judged by the hook's `model` and window |
| Missing, broken, large source | bad UTF-8, BOM, odd types and odd records fall back; exception: second minor |
| Around a compaction | the next turn passes; in real transcripts ~800 KB without a usage entry follow the record, which reads as size 0 and passes |
| Refused for good, never asked | no refusal for good (the Stop reminder lifts it); repeated hand-offs on 200K: major 1 |
| Time | first search 87 to 220 ms on the real transcripts, kept answer 0.3 to 0.5 ms |
| Texts, agents, `hooks.json` | say the same; no old number or `NOTES` flag left |
| REQ-6 a and c | hold in the cases tried |

Own test run at 405ad11: the seven named test files pass (rc 0 each), logs beside the cases.

## Files read
| File | State |
|---|---|
| .claude/CLAUDE.md | read |
| agents/developer.md | read |
| agents/qc.md | read |
| hooks/hooks.json | read |
| skills/dev-team/SKILL.md | read |
| skills/dev-team/references/hand-off.md | read |
| skills/dev-team/references/resource-budget.md | read |
| skills/dev-team/references/test-scenarios.md | read |
| skills/project-profiling/references/rule-checks.sh | read |
| tools/team_tool/guard/__init__.py | read |
| tools/team_tool/guard/compact.py | read |
| tools/team_tool/guard/holds.py | read |
| tools/team_tool/guard/rules.py | read |
| tools/team_tool/guard/session.py | read |
| tools/team_tool/snippets/review.py | read |
| tools/team_tool/snippets/sessions.py | read |
| tools/tests/guard_support.py | read |
| tools/tests/test_guard3_context.py | read |
| tools/tests/test_guard3_hook.py | read |
| tools/tests/test_guard3_speed.py | read |
| tools/tests/test_guard_holds.py | read |
| tools/tests/test_guard_team.py | read |
| tools/tests/test_scripts2_misc.py | read |
| tools/tests/test_scripts_clean.py | read |

## Rule check T43
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | 24 files, all traced to REQ-1 to REQ-6 or to a removed constant |
| BASE-6 | pass | the added comments read: English, at most 3 lines, no history |
| BASE-7 | pass | commit message imperative, no AI attribution |
| BASE-16 | pass | one `last_turn` for guard and `agent-context` |
| BASE-20 | pass | own grep: no reader of a removed name or number left |
| BASE-21 | pass | the kept file in the temp folder holds one number |
| BASE-32 | pass | no fixed size left but the room and its multiple (major 1 is about that multiple) |
| BASE-42 | pass | no runner setting changed |
| BASE-46 | pass | own run on the real transcripts at 405ad11 |
| BASE-47 | pass | every reader of the limit goes through `hand_over_at` |
| BASE-52 | fail | REQ-5 "must still be refused" and REQ-6 b: majors 2 and 3 |
| BASE-56 | pass | one constant, no option |
| COST-16 | fail | major 1 |
| COST-23 | pass | no proof scripts in this task |
| COST-26 | pass | only the named test files were run |
| COST-31 | fail | the listed failure case "negated statement" was hunted in `holds.py` but not in the docs-only check: major 3 |
| COST-1..11, 13, 15, 17..21, 24, 25, 27, 28, 30, 37..39 | n-o | self-attested or not touched by this diff |
| BASE-2, 8, 9, 10, 12, 22, 23, 25..28, 30, 33, 35..39, 44, 45, 48, 53, 55 | n-o | nothing in this diff they apply to |

## Round 1

**CHANGES_REQUESTED**: re-check of 89464b0 against 405ad11 (10 files, all read). All 7 findings are fixed; 1 major opened by the fix of major 1, 1 minor left. Cases: `qa-artifacts/T43/review/r1/` and the round 0 scripts.

| Finding of round 0 | Result | Evidence |
|---|---|---|
| major 1, 200K window | fixed | `lead200.py`: leader at 130k spawns and ends its turn, in both ways to a 200K window |
| major 2, holds in two sentences | fixed | `holds_cmp.py`: all six rows refused again; both original messages pass |
| major 3, docs-only | fixed | `gates.py`: all eight negated or partial notes ask again, the plain form is quiet |
| minor, an agent's own window | fixed | `own.py`: agent 167,000, the leader 367,000 |
| minor, absurd variable | fixed | reads as no value, the other rules stay on |
| minor, percentage at 200K | fixed | 50 % gives 100,000 |
| minor, `[1m]` in `agent-context` | fixed | no flag at 160k and 340k, flag at 930k |

**[major] 1. tools/team_tool/guard/compact.py:246-250 — with automatic compaction off on a 200K window nobody is asked to hand over (REQ-1, COST-16)**
Scenario: `DISABLE_AUTO_COMPACT=1`, `DISABLE_COMPACT=1` or `autoCompactEnabled: false`, with a 200K window. The limit is 200,000, the point 160,000, so `FIRST_POINT` turns it off. Reproduced: a developer at 165k, 190k and 199k gets no refusal, a leader at 190k may spawn and gets no reminder at its turn end; 405ad11 asked each of them at 160k (`offhook.py`). The reason for no hand-over, "goes on through its compactions", does not hold here: the documentation says the session stops at 200K with the context-limit error. An agent then ends in the middle of a step without its final notes, and a leader without its `resume:` note. By the developer's own figures (edit from 116k, 53k more) the median task ends at about 169k, so many tasks get there. REQ-1 names compaction switched off as a source, and `COST-16` now tells such a session to go on.
Fix: apply `FIRST_POINT` only while automatic compaction is on; without it the point stays at the window less the room (160k). Say so in the `COST-16` sentence and add a 200K case with compaction off for an agent and a leader. A leader that starts past 160k is not stuck, as the Stop reminder lifts the refusal.

- leftover: [minor] holds.py:356 `_HOLDS_REST` sees only a sentence that opens with the verb. A green-tests sentence between the reason and "The builds wait too." or "Everything else waits." passes, where 00e7385 refused (last rows of `holds2.py`). Fix: take a held load or "everything else" as the subject too.

**`FIRST_POINT` = 250k**: sound. It agrees with my own figures from round 0, and its point is where the work starts plus the median rest. A window of 322,999 gives no hand-over, 323k gives 250,000, 330k gives 257,000. The usual limit behaves as before: 327,000 documented, 328,000 from a record of 368k. An agent's own record costs 2 ms a call on a 52 MB log.

Own test run at 89464b0: test_guard3_context, test_guard3_speed, test_guard_holds, test_scripts_clean, test_guard_team, test_guard3_hook, rc 0 each.

| Rule | Result | Evidence |
|---|---|---|
| BASE-6 | pass | added comments read: at most 3 lines, no history |
| BASE-52 | fail | REQ-1, compaction switched off: major 1 |
| BASE-56 | pass | one more constant, with its measured reason |
| COST-16 | fail | major 1 |
| COST-31 | pass | the three failure cases of round 0 are in the notes with tests |

## Round 2

**CHANGES_REQUESTED**: re-check of 4552b2d against 89464b0 (6 files, all read). The major of round 1 is fixed. The fix of its leftover minor opened 1 major: the wide words refuse harmless messages. Cases: `qa-artifacts/T43/review2/` (`cases.py`, `proto.py`, `orig.py`, source copies in `src/`).

| Finding of round 1 | Result | Evidence |
|---|---|---|
| major 1, compaction off on a 200K window | fixed | `offhook.py`: agent quiet at 150k, asked at 165k, 190k and 199k; leader at 190k refused a spawn and reminded at its turn end. `off.py`: 160,000 for the off switches, 250,000 from a 323k window, usual limit 327,000 and 328,000 as before. `lead200.py`: with compaction on, a leader at 130k still goes on |
| minor, `_HOLDS_REST` only at the opening | fixed for the rows named | both English rows and the Vietnamese ones are refused |

**[major] 1. tools/team_tool/guard/holds.py:357 (used at 714): one everyday word such as "later", "keep", "chờ" or "giữ" in the next sentence turns a harmless message into a hold (REQ-5, COST-36)**
Scenario: the harmless text on passed tests (`EN` in `cases.py`) followed by "I will report later." is refused; 89464b0 let it pass. The same happens with "T41 follows later.", "The Stop hook is fixed.", "Nothing stops.", and after the original Vietnamese sentence of REQ-5 with "T43 đang chờ review." or "Tôi giữ nguyên kế hoạch.". Of 35 harmless messages 21 are refused, 18 of them new since 89464b0. 00e7385 refused all 35, so this is the false refusal REQ-5 was written for, back once an ordinary sentence on what comes next follows. Nothing in that sentence has to name held work.
Fix: ask for a subject. Such a word counts only when it opens the sentence, or when a load (`_LOAD`, `_NANG`) or "rest", "else", "other", "everything", "khác", "còn lại" stands in the same sentence. Tried in `proto.py`: 2 of 35 harmless messages refused instead of 21, every row of `HOLDS` still refused; the negated row in `PASSES` ("The builds do not …") needs care, as the prototype refuses it. Add the sentences above to `PASSES`.

- leftover: [minor] holds.py:714 only one sentence after the one on passed tests is read, and some wordings are not known: a hold two sentences on, "Same for the builds.", "Build chạy sau." pass (`H` in `cases.py`). 00e7385 refused them.
- leftover: [minor] rules.py:493, 502 with compaction switched off the refusal still says "Claude Code soon compacts it into a summary"; there the session stops. The order that follows is right.

**The two original messages** pass in full, as do all 50 leader texts of that transcript (`orig.py`).

Own test run at 4552b2d: test_guard_holds, test_guard3_context, test_guard3_speed, test_guard_team, rc 0 each.

| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | every change traces to a finding of round 1 |
| BASE-3 | pass | the four test files named, run at 4552b2d, rc 0 |
| BASE-6 | pass | the added comment and docstring: English, no history, at most 3 lines |
| COST-16 | pass | `offhook.py`, `off.py`, `lead200.py`; the rule text matches the code |
| COST-31 | fail | harmless wording read as a hold is not covered by the new cases: major 1 |
| COST-36 | fail | major 1 |

## Round 3

**CHANGES_REQUESTED**: re-check of f647a57 against 4552b2d (4 files, all read), judged by the rule that each sentence stands by itself. Round 2's major is fixed; 1 major is new. Cases: `qa-artifacts/T43/review2/r3/c3.py` (lists `H` and `N`, compared with 00e7385) and `proto3.py`.

| Point | Result |
|---|---|
| the 35 harmless messages | all pass |
| 28 new harmless messages | 26 pass; one is the semicolon text of the notes, one names the user's order before a colon and was refused by 00e7385 too |
| the 49 moved rows | each is a hold only across sentences: none of their sentences alone was refused by 00e7385; no row was dropped |
| negation | holds in the cases tried, both languages |
| the two originals | pass, as do all 50 leader texts of that transcript |
| COST-16 texts | both name the stop where automatic compaction is off |

**[major] 1. tools/team_tool/guard/holds.py:342 `_OWN_REASON` (used in `_held_work`): the bare word "review" or "duyệt" after the held work excuses a hold said in one sentence (COST-36)**
Scenario: one sentence gives the busy machine or another session's measuring as the reason, stops the builds or tests, and ends with "and go on with the review". It passes; 00e7385 refused it. 8 such rows of `H` pass now, in both languages ("… và làm review trước", "… cứ review tiếp"). Reading goes on while heavy work stops is the usual form of such a message, so the check misses its main case. The pattern was written for a neighbouring sentence and is now asked inside the same one. The third alternative does the same in 3 rows, such as work held "until the build there is done", which names another session's build.
Fix: drop the two bare alternatives `\breview\b` and `\bduyệt\b`; the third one still covers a wait for a review. Tried in `proto3.py`: 6 of its 7 rows are refused again and no row of the four test lists changes. For the seventh, let the third alternative need a task (`t\d+`) or a word of our own before "build" or "tests". Add the rows to `HOLDS`.

- leftover: [minor] holds.py `_HELD`: a one-sentence hold that names only "the rest", "everything else" or "mọi việc khác" passes. 00e7385 passed it too, and nothing it names is a command.
- leftover: [minor] holds.py:520 the semicolon no longer ends a sentence, so "T9 measures the start time; the final review and the build follow later" is refused; 00e7385 passed it. One refused call, cured by a full stop.

Own test run at f647a57: test_guard_holds, test_guard3_context, test_guard3_speed, rc 0 each.

| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | every change traces to round 2 or to the rule made precise |
| BASE-3 | pass | the three test files, run at f647a57, rc 0 |
| BASE-6 | pass | added comments and docstrings: English, no history |
| COST-16 | pass | both texts and their test |
| COST-31 | fail | a one-sentence hold let through by the wording beside it: major 1 |
| COST-36 | fail | major 1 |

## Hand-over
none
