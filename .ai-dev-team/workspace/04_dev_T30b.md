# T30b leader-only COST items apart; five files shorter; audit fixes
- 10:52 started: brief, rule files and resource-budget.md read.
- 10:53 audit message received: three points on ui-ux-design SKILL, REAL-12, COMPACT-6 join the build.
- 10:54 guard words done (red, green); leader-budget.md created, pointers next.
- 10:57 four files shortened, audit edits done; final checks next.

## Items moved (who follows each, read from its text)
| ID | Followed by | Place |
|---|---|---|
| COST-12, 29, 32, 33, 34, 35, 36, 40 | leader only (batching, sign-off count, stack for qc, checkpoints, alarm, ETA, load, cost table); the agents' part of COST-35 is in their own agent files | leader-budget.md §2 |
| COST-14 | leader only, though it has no mark: only the leader pushes and waits on CI; an agent's own waits are BASE-14 | leader-budget.md §2 |
| COST-22 | leader only: clean-task, disk, end-clean, archives; an agent's own folder is BASE-54 | leader-budget.md §2 |
| old §6 leader rules | leader only | leader-budget.md §1 |
| COST-27 | stays although marked leader: the merge check (worktrees.md item 29), which qc runs, takes its package list from it | resource-budget.md §7 |
| COST-37 | stays, marked leader, developer, qc | resource-budget.md §7 |
| COST-18, 28, 30, 38, 39 | stay: the leader has a part, but developer, reviewer or qc follow the rest | resource-budget.md §7 |
| all others | stay: developer, reviewer or qc | resource-budget.md §7 |

Moved text is word for word; only the section pointers in COST-29 and COST-36 gained their file name. The trigger: dev-team SKILL.md, Resource budget (before the first brief, after a context summary), and hand-off.md §2 by section.
An agent's COST range is now in resource-budget.md §6, so the leader-only IDs leave the developer's compliance table.

## Bytes
| File | Before | After |
|---|---|---|
| resource-budget.md | 33578 | 26378 |
| leader-budget.md | 0 | 7753 |
| team-paths.md | 14321 | 12682 |
| device-preview.md | 4417 | 3649 |
| fable.md | 2576 | 2231 |
| request-research.md | 4951 | 4432 |
| test-scenarios.md | 5920 | 5920 (already terse, and read only when the skill is changed) |
| rule-packs.md | 37131 | 37348 |
| hand-off.md | 3128 | 3337 |
| dev-team SKILL.md | 50662 | 50997 |

By role: a developer or qc reads resource-budget.md, 7200 bytes less (21 %). The leader reads 7753 bytes of leader-budget.md, and resource-budget.md by section.
Removed with a code span or number: the `## Contents` lists; in team-paths.md the repeated export line and PLAYWRIGHT_DIR (dev-team Brief skeleton line 1), a `git status` remark, a second example path.

## Other changes
- check_plugin: a pack split over files is counted over all of them, and each number must occur once; limits of 28000 and 8500 bytes for the two files.
- rules.py RUN_WORD: migration(s), delete, deleting, commit(s).
- Audit 1: design QA severities in ui-ux-design SKILL.md. Audit 2: REAL-12, differences a user notices are major, smaller ones minor. Audit 3: COMPACT-6 takes the sweep's sheet, or a test render, in place of a separate screenshot.

## For the leader
- The brief says "The export format is up to you" passes today. It is sent back, before and after this change ("up to you" is a clear offer in LEFT_OFFER). Left as it was.
- The audit message says the checklist text on wasted space does not exist. It does: skills/code-review-checklist/SKILL.md line 15 ("`COMPACT` is ... `minor` when it only wastes space"). REAL-12 keeps measured checks at major as ordered, so the two now disagree; not changed.
- The new words also catch product lines such as "Delete button: you have to confirm first" in a final report.

## Commands run
```output
test_guard_hangup before the change: Ran 3 tests, FAILED (failures=4), the four new lines; after: Ran 3 tests, OK
all 13 test_guard*.py, test_units, test_scripts_clean: Ran 150 tests in 105.051s, OK (skipped=1)
python3 tools/check_plugin: ok: 58 files, 22 rule packs (BASE:56, COST:40, SWEEP:5, ...)
claude plugin validate .: Validation passed
mutation, item 40 dropped: "rule COST-40 does not exist (pack has 39 checks)"
mutation, item 33 dropped: "pack COST: its files together do not hold each of 1..40 once"
cmp of leader-budget.md with its copy after the mutations: same
```

## Reuse
| Needed | Looked in | Result |
|---|---|---|
| token comparison of old and new text | qa-artifacts/T29b2/cmp.py | reused |
| count of a split pack | check_plugin/docs.py | extended `numbered_items` (now `item_numbers`) and `check_packs` |

## Hand-over
none

## Failure cases
- moved rule without a trigger: dev-team SKILL.md and hand-off.md §2 name when to read it
- rule lost or weakened: cmp.py per file, line comparison of the moved items
- pointer to a missing section or file: check_plugin; no pointer to the old §6 as leader rules is left
- check that stops counting: the two mutations above
- test test_guard_hangup.py::test_hang_up_mode (four sent back, one kept)

## Self-review
- correctness: fixed, "are" in REAL-12 had lost its severity word
- tests: ok, red first
- pointers and IDs: ok, check_plugin
- slow patterns: ok, the new words are plain alternatives

## Proof results
n-a: no proof scripts

## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | git status: only files of the scope |
| BASE-2 | pass | COST IDs and numbers unchanged, check_plugin COST:40 |
| BASE-3 | pass | section Commands run, red then green |
| BASE-4 | pass | section Commands run |
| BASE-5 | pass | test run through run-heavy.sh, log qa-artifacts/T30b/tests.log |
| BASE-6 | pass | one new comment, on the split count; check_plugin ok |
| BASE-11 | pass | no git command that changes the tree but git apply of own diffs |
| BASE-14 | pass | foreground runs only |
| BASE-16 | pass | section Reuse |
| BASE-18 | pass | no agent started |
| BASE-19 | pass | progress lines at the top |
| BASE-24 | pass | nothing staged or committed |
| BASE-25 | pass | `python3 tools/check_plugin` as written, ok |
| BASE-32 | pass | D41, D42, D43 kept |
| BASE-46 | pass | checks run on the final code; one table cell of rule-packs.md changed later, check_plugin run again |
| BASE-51 | pass | cmp of leader-budget.md: same |
| BASE-54 | pass | qa-artifacts/T30b only |
| BASE-56 | pass | nothing beyond the brief but the two size limits it asks to hold |
| COST-1 | pass | run-heavy.sh for the 15 modules |
| COST-5 | pass | nothing left running |
| COST-8 | pass | edits by unified diff and perl, whole rewrites of four files |
| COST-13 | pass | scratch in qa-artifacts/T30b |
| COST-16 | pass | test log read by its summary lines |
| COST-26 | pass | the modules the brief names, plus test_units and test_scripts_clean, which cover check_plugin and team-paths.md |
| COST-31 | pass | sections Failure cases and Self-review |

n-a: BASE-7, BASE-8, BASE-9, BASE-10, BASE-12, BASE-13, BASE-15, BASE-17, BASE-20, BASE-21, BASE-22, BASE-23, BASE-26, BASE-27, BASE-28, BASE-29, BASE-30, BASE-31 (no commit, dependency, input boundary, deletion, secret, other system or container)
n-a: BASE-33, BASE-34, BASE-35, BASE-36, BASE-37, BASE-38, BASE-39, BASE-40, BASE-41, BASE-42, BASE-43, BASE-44, BASE-45, BASE-47, BASE-48, BASE-49, BASE-50, BASE-52, BASE-53, BASE-55 (no app, schema, formatter, refused step, e2e or leader step)
n-a: COST-2, COST-3, COST-4, COST-6, COST-7, COST-9, COST-10, COST-11, COST-15, COST-17, COST-18, COST-19, COST-20, COST-21, COST-23, COST-24, COST-25, COST-27, COST-28, COST-30, COST-37, COST-38, COST-39 (no wait, UI, golden, qc, proof script, merge, flake, round or compiled stack)

## Round 1
- 11:04 started: seven findings read.
- 11:07 all seven fixed; tests red first (13 failures), then green.

| # | Result |
|---|---|
| 1 | fixed: REAL-12, a broken user rule is always major; only a measured check for wasted space is minor |
| 2 | fixed: the new words are in LINE_WORD, matched on the line only, and `commit` followed by a hash (plain or in backticks) does not count |
| 3 | fixed: deletion, removing, removal, dropping, xoá, xóa |
| 4 | fixed: the e2e sentence is in COST-11, which every agent that runs e2e reads; leader-budget.md §1 keeps only the leader's own commands |
| 5 | fixed: hand-off.md §2 names §1, COST-12 and COST-32 |
| 6 | fixed: Brief skeleton line 5, leader-only BASE items on the `n-a:` line |
| 7 | fixed: check_split in docs.py; unit cases for a gap, a duplicate, and three wrong or missing agent ranges |

Known limits of 2 and 3, still sent back as product text: "Delete button: you have to confirm first", "The commit list has five colours for you to choose from", and a line on a delete feature that also says the user has to confirm. "drop" alone and "remove" do not count (drop-down, a remove button).

This replaces two lines under `## For the leader`: the wasted-space conflict is settled by item 1, and the guard limit is the one above.

```output
red: Ran 30 tests, FAILED (failures=13, skipped=1): 5 lines not sent back, 5 product lines sent back, 3 agent ranges
green: test_guard_hangup + test_units: Ran 30 tests, OK (skipped=1)
mutation (the gap and duplicate check switched off): test_a_split_pack_holds_each_number_once FAIL; undone with cp, cmp same
reviewer's left.py: all 9 of the first group sent back; of the 7 product lines only the two limits above
python3 tools/check_plugin: ok, COST:40 · claude plugin validate .: Validation passed
```

## New states (round 1)
none: no state, thread, job or cached value added
