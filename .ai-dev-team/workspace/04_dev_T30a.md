# T30a: product lines in a final report, bare numbers on the Planned line
- 10:44 started.
- 10:48 both points done, tests red first, version 1.0.112.

## Changes
1. rules.py `offers_work` replaces `waits_on_user` on a final report. Clear offers and waits ("waiting for your approval", "chờ bạn duyệt", "you have to decide") go back on any line. Phrases that also describe the product (`LEFT_MAYBE`: "waiting for the user's confirmation", "you have to confirm", "để bạn chọn") go back only in a heading, at the start of a sentence, or beside or under a heading with a word of the run (`RUN_WORD`: proposal, option, push, release, đề xuất, phương án). Quoted labels are left out. Messages in the middle of a run are checked as before.
2. rules.py `whole_ids`: a bare number in a list after an ID takes its letters, also with ranges (`T1, 9–12, 13`); `T1, 2 screens` names no T2.
3. test_guard_hangup.py: the kept lines ran past the ten-block cap, after which nothing is sent back, so later cases proved nothing; the counter is now reset per case.

## What the guard misses
- "You have to confirm the e-mail text" as a plain sentence passes, even when it is meant for the user.
- An unquoted label ("the tab Waiting for your confirmation") is still sent back.

## Commands run
- Red first: 28 cases (15 of point 2, 13 of point 1), then 2 more for headings; green after.
- `python3 -m unittest` over all test_guard*.py: Ran 110 tests, OK; after a last comment edit test_guard_team and test_guard_hangup again: OK.
- probe.py and left.py of the T28 review: same answers as after round 1; no planned row refused on nine real boards.
- `python3 tools/check_plugin`: ok.

## Reuse
| Needed | Looked in | Result |
|---|---|---|
| negation, heading end, ranges | guard/rules.py | `says`, `HEAD_END`, the separators of `ID_RANGE` |

## Hand-over
none

## Failure cases
- test test_guard_hangup.py::test_hang_up_mode (product lines, offers, headings)
- test test_guard_team.py::test_a_range_of_planned_rows
- n-a: concurrent writes, since both checks only read

## Self-review
- correctness: ok; every case of T28 findings 3 and 4 keeps its answer
- tests: fixed, the masked kept cases now run
- slow patterns: ok, at most 0.01 s on 4000 repeats (qa-artifacts/T30a/slow.py)

## Proof results
n-a: no proof scripts

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | only the files the brief names |
| BASE-2 | pass | section Changes |
| BASE-3 | pass | section Commands run, red then green |
| BASE-4 | pass | section Commands run |
| BASE-5 | pass | light test modules only |
| BASE-6 | pass | tools/check_plugin ok |
| BASE-14 | pass | no wait loop, no background job |
| BASE-16 | pass | section Reuse |
| BASE-19 | fail | created at the start, but no progress line until the end |
| BASE-24 | pass | git diff --cached is empty |
| BASE-25 | pass | tools/check_plugin ok on the final code |
| BASE-32 | pass | brief of T30a, both points |
| BASE-34 | pass | no step refused |
| BASE-46 | pass | touched modules rerun after the last edit |
| BASE-51 | pass | copy in qa-artifacts/T30a, no mutation needed |
| BASE-54 | pass | qa-artifacts/T30a only |
| BASE-56 | pass | no setting or option added |
| COST-5 | pass | nothing left running |
| COST-8 | pass | edits applied as unified diffs |
| COST-10 | pass | all guard modules |
| COST-26 | pass | the modules the brief names |
| COST-31 | pass | sections Failure cases and Self-review |
n-a: BASE-7, BASE-8, BASE-9, BASE-10, BASE-11, BASE-12, BASE-13, BASE-15, BASE-17, BASE-18, BASE-21, BASE-22, BASE-23, BASE-26, BASE-27, BASE-28, BASE-29, BASE-30 (no commit, dependency, input boundary, deletion, other system or screen)
n-a: BASE-31, BASE-33, BASE-35, BASE-36, BASE-37, BASE-38, BASE-39, BASE-40, BASE-41, BASE-42, BASE-43, BASE-44, BASE-45, BASE-47, BASE-48, BASE-49, BASE-50, BASE-52, BASE-53, BASE-55 (no app, schema, formatter, e2e or leader step)
n-a: COST-1, COST-2, COST-3, COST-4, COST-6, COST-7, COST-9, COST-11, COST-12, COST-13, COST-14, COST-15, COST-16, COST-17, COST-18, COST-19, COST-20, COST-21, COST-22, COST-23, COST-24, COST-25 (no heavy run, UI, goldens, qc or proof script; the rest is the leader's)
n-a: COST-27, COST-28, COST-29, COST-30, COST-32, COST-33, COST-34, COST-35, COST-36, COST-37, COST-38, COST-39, COST-40 (leader steps, compiled stacks or batch builds)
n-a: BASE-20 (nothing removed or renamed)
