# Review T40, round 0

**CHANGES_REQUESTED**: review of fc53257, 4 major, 5 minor. The main gap is that a finished half held for its sibling still passes in ordinary wordings.

Tools available: Read, Bash, Write, Skill, SendMessage, SubagentHandback. "Reproduced" means I ran the case through `guard_support.turn_end` or `handle` from scratch. I edited nothing in the repository. Line numbers are in `tools/team_tool/guard/rules.py` at fc53257.

## Major

**[major] rules.py:1946 and 1916 — one review word anywhere in a note silences the check, even about another task or the future**
Scenario: `REVIEW_SURE` searches the whole note and never ties the word to the task. All of these gave no refusal (reproduced):
- `T1a DONE gate ok; reviewed together with T1b`
- `T1a DONE gate ok; will be reviewed once T1b is done`
- status `review` plus `T1a is reviewed after T1b`
- `T1 DONE, DONE gate ok. T2 re-check: APPROVED, T2 done`
- `T2 review (opus): APPROVED, T1 still waits`

The first three are the hold for a sibling that the brief targets. The last two are normal when a leader records two events in one line. Existing boards on this machine hold such lines ("… DONE gate ✓; review and qc due. 2. … its reviewer re-checks now").
Fix:
- Judge per clause or sentence. A clause that names other board tasks but not this one does not count.
- Apply `QC_LATER` and `REVIEW_HELD` to `reviewed`, `re-checks` and `qc in Verify mode` too. Keep only the verdict tokens unconditional.
- Add these lines as denied cases.

**[major] rules.py:2045 — a running developer whose description mentions the finished half counts as building it**
Scenario: T1a passed its gate and T1b is still being built. A developer described as `Build T1b, second half of T1a`, `Build T1b (joins T1a)` or `Build T2, uses the kit of T1` gives no refusal for the finished row (reproduced). `built_tasks` only knows mentions such as `after` and `from`. The two-halves test puts T1a in the brief, not the description, so it misses this.
Fix: for a running developer, count only the first task of the description, plus tasks joined to it by `ID_JOIN`. Alternatively, ignore a developer whose log began after the gate under another task's ID. Add the description case to the test.

**[major] rules.py:2012 — any later line that names the task turns the check off while the status is still `in progress`**
Scenario: that branch needs the task's last mention to be its gate. These lines after the gate all gave no refusal (reproduced):
- `eta: ~… (T1 …, T2 …)`
- `running: T2 (developer), T1 built`
- `T2 spawn: developer, after T1`
- `T1b at 60%, T1a joins it later`

A board whose `eta:` line stands below the notes names every open task, so the branch never fires there. The status usually becomes `review` only when the reviewer starts, so this is the branch a held row needs.
Fix:
- Skip keyed lines (`eta`, `running`, `resume`, `presence`; `snippets/board.py` has `KEYED`).
- Let only a note that says the task is blocked, sent back or already in review cancel the gate.

**[major] rules.py:2013 and 2061 — a row ID with a space is refused at every turn end, without limit**
Scenario: an ID cell such as `T1 [security]` with status `review` gives row ID `T1 [security]`. The `may_block` key then contains a space, and `stored.split().count(check)` never finds it. Four turn ends in a row were all refused (reproduced); a plain `T1` was refused once. No board note can quiet it, because `named_tasks` never yields that ID. This breaks "once per task and round" and REQ-3.
Fix: skip rows whose ID is not a full `TASK_WORD` match, or reduce the ID to its leading word. Add a case.

## Minor

**[minor] rules.py:1937 — wrong tasks or failed gates read as passed** (reproduced, one wrong refusal each)
- `T5 can start, T4 DONE gate ok` and `T5 waits for T4; T4 DONE, DONE gate ok` ask for a review of T5, which is `todo` and never built.
- `T1 DONE gate failed: guard ✓, rule table missing`, `DONE gate sent back, guard ✓ …` and `DONE gate T1: guard ✓, table ✗` count as passed.

Fix: take the task nearest before "DONE gate" plus those joined to it, drop `todo` rows without developer notes, and refuse a match with `failed`, `sent back` or `✗` in the same sentence.

**[minor] rules.py:1909 and 1912 — passed gates and rows that are missed**
- `DONE gate: accepted`, used several times in this repository's own board log, is not recognised.
- Status `in review` matches neither pattern, even with a passed gate.
- An ID that also stands in a second table without a status column (a coverage table) removes the row from the check. Count only rows with `row.task`.

**[minor] rules.py:1913 and 2080 — finished wordings read as open**
- `review ✓`, `review r1: passed` and `review 2/3, approved` are asked for a review.
- `✅`, `finished`, `complete` and `committed` count as overdue. They are outside the board template, but older boards may use them.
- A per-task note `T1 route: light tier` with a qc described as `QC T1` is asked for a reviewer.

**[minor] rules.py:1955 — an answered hold exempts the task for good**
`T1 blocked: needs user`, then `user answered T1, goes on`, then a passed gate and a past due time gave neither refusal (reproduced). `held for user: push of T1` also silences T1's review. Fix: honour only a hold in the row, or one that is the task's newest note.

**[minor, uncertain] rules.py:2540 — neither check runs while `stop_hook_active` is on**
The docstring of `final_checks` says a hang-up send-back keeps that flag on "for the rest of the work". If so, both checks are off after the first send-back while the user is away. I confirmed the silence with the flag set, but not how long the harness keeps it on. Each key is already capped at one by `may_block`, so both checks could run there without looping once the spaced-ID finding is fixed. This is the leader's decision, since the tests currently fix the opposite.

## Checked without a finding
- Midnight, a gate of an earlier day and the newest-`eta:` choice work, including a dated line edited in place.
- Workflow run, hand-off, drain, leftover, docs, batch and slot limits behave as described. So do a second turn end and a reviewer resumed by message.
- Cost: 0.02 to 0.25 s per turn end on 8 real boards up to 344 KB, with no refusals. The agent scan adds about 0.9 s on 40 to 46 MB transcripts, and only when a row qualifies.
- `test_guard3_speed.py`: 9 of 9 OK. `check_plugin`: ok.
- Comments (BASE-6), wording, project names, the `.claude/CLAUDE.md` clause and the COST-34 text: nothing to report. README needs no change.

## Files read
- The commit diff, `brief-T40.md` and `04_dev_T40.md`
- `/home/rainy/DEV/ai-dev-team/tools/team_tool/guard/rules.py` (1465–2130, 2420–2590)
- `/home/rainy/DEV/ai-dev-team/tools/team_tool/guard/session.py` (the helpers the diff calls)
- `/home/rainy/DEV/ai-dev-team/tools/team_tool/snippets/board.py` (1–90, 243–290)
- `/home/rainy/DEV/ai-dev-team/tools/tests/guard_support.py` (`turn_end`, `batch_run`)
- `/home/rainy/DEV/ai-dev-team/tools/tests/test_guard3_speed.py`
- `/home/rainy/DEV/ai-dev-team/skills/dev-team/SKILL.md` (routing, Phase 4)
- `/home/rainy/DEV/ai-dev-team/skills/dev-team/references/leader-budget.md`
- Gate and `eta:` lines of the boards on this machine, read only


# Review T40, round 1

**CHANGES_REQUESTED**: T40 round 1, commit 9497c2b. All four majors are fixed, but the rewrite adds one new major: verdicts, tasks and holds written in brackets are no longer read.

I replayed every case through `guard_support.turn_end` or `handle` on a copy of HEAD. I also compared how the old and new code assign the gate and verdict notes of the real boards on this machine. Line numbers are in `tools/team_tool/guard/rules.py` at 9497c2b.

## Earlier findings

| # | Finding | Result |
|---|---|---|
| 1 | Review word about another task or the future | fixed, all lines replayed |
| 2 | Developer description that mentions the finished half | fixed, 3 descriptions |
| 3 | Later lines that turn the check off | fixed, `eta:` line below the notes included |
| 4 | Row ID with a space | fixed: `T1 [security]` refused once in 6 turn ends, `T1 security` never |
| 5 | Wrong task or failed gate | fixed |
| 6 | `accepted`, `in review`, second table | fixed |
| 7 | Finished wordings | partly fixed, see minor 1 |
| 8 | Answered hold | fixed, with side effects, see minor 2 |
| 9 | `stop_hook_active` | fixed as ruled. No loop: 6 turn ends with the flag alternating gave one refusal. Quiet for 🏁, 🔄, ⏳ and a leader past the drain limit |

## New major

**[major] rules.py:1962 — everything in brackets is dropped before the verdict, the task or the hold is read**
Scenario: an earlier session gave the verdict, the status is `review`, and the gate note is older than the verdict. The leader is then told "no reviewer was started or resumed" for a review already given (reproduced):
- `verdict gate T1 review: ✓ (CHANGES_REQUESTED 0/3/3; Rule check ok). Fix round waits for T1 qc`
- `verdict gate T1 re-check fix1: ✓ (APPROVED 0/0/0). Waiting T1 qc re-run`
- `T1 review (opus: APPROVED, 2 minors)`
- `review (T1): APPROVED`, `re-check (T1, T2): APPROVED`, `review started (T1)`

The first two forms are routine on a real board here. Of 441 verdict notes that name a board task, 47 now count for no task, and many of those have the verdict in brackets. REQ-1 asks for silence when notes show a review given, "earlier session included". Within the same session the agent list covers it, so those cases stay quiet.

Brackets also hide:
- **Real holds**: `T1 (held for user: picks the design)` and `waiting on user (T1)` are refused.
- **Real gates**: `DONE gate (T1): ✓`, `DONE gate ✓ (T1)` and `T1 DONE (opus; DONE gate ✓ notes-table ok)` are missed.

Fix:
- Use the text without brackets only to split clauses and find the task. Keep each clause's bracket text, and search `VERDICT`, `HOLD` and `GATE` in both.
- When a clause names no task outside its brackets, take the tasks inside them.
- Keep the later/held tests on the text without brackets.
- Add the lines above as quiet and asked cases.

## Minor

**[minor] rules.py:1926 — finished review statuses are still refused once a gate note exists**
`review ✓`, `review r1: passed` and `review 2/3, approved` are quiet only without a gate note, and the new test passes an empty one. With a passed gate on the board, `BUILT_STATUS` still matches `review` and the row is asked for (reproduced). Fix: skip a status that opens with `review` but fails `IN_REVIEW`, unless a later gate opened a new round. `review (dev done)` and `review, guard ok` must stay asked.

**[minor] rules.py:1935 and 1989 — ordinary holds not seen**
- `T1 held for user: the merge dialog` is refused, because `OUTWARD` matches "merge" anywhere in the clause. Match it only as the thing being held, for example directly after `held for user:` or `push of`.
- `T1 on hold, the user picks the layout` and `T1 paused by the user` are refused too.

**[minor] rules.py:1978 — ordinary review wordings from an earlier session not seen**
Causes: `no` and `after` in `QC_LATER`, and `with [A-Z]+-?\d` in `REVIEW_HELD`. Refused (reproduced):
- `T1 reviewed: no findings`
- `T1: the same reviewer re-checks the new diff after the suite`
- `T1 review started with opus-5, high`
- `T1 review verdict: approved`
- `Verdict from T1's reviewer: APPROVED` (`own_tasks` finds no task after "from")

Fix: in `REVIEW_HELD`, test for a board ID instead of any word with a digit. For `re-checks` and `reviewed`, treat `after` or `once` as later only when a board task follows.

**[minor] rules.py:1924 — a passed gate lost to a mark or word in the same note**
These give no refusal:
- `T1 DONE gate ✓, red on the old code ✗`
- `T1 DONE gate passed after T2 was sent back`
- `T1 DONE gate ok. T1 is no longer blocked`

Two more are missed for other reasons: `T7 T8 DONE gate: accepted` gives only T7, and `T2 done and T1 DONE gate ok` gives T2. The log of this repository's board holds the first form. Fix: count `✗` only in the gate's own clause, and take the task nearest before "DONE gate" plus those joined to it, a space included.

## Checked without a finding
- IDs: `T1a`, `LOOK-A-3B` and `FR-terms: ✓` are read correctly, as task and as sibling.
- Real boards: no gate the old code found is lost, and 5 notes gain one. In two of these a second gate in the same note is now read.
- `test_guard3_speed.py` 13 of 13 and `test_guard3_context.py` 13 of 13 OK, from the repository.
- Comments (BASE-6), wording and project names in this diff: nothing to report.

## Files read
- `git show HEAD` in `/home/rainy/DEV/ai-dev-team` (`rules.py`, `test_guard3_speed.py`)
- `/home/rainy/DEV/ai-dev-team/.ai-dev-team/workspace/04_dev_T40.md`, `## Round 1`
- Gate and verdict lines of the boards on this machine, read only

