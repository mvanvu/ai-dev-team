# T53
## Parts
| Part | Files | Criteria | State |
|---|---|---|---|
| P1 | skills/project-profiling/references/run-heavy.sh, tools/tests/test_scripts2_heavy.py | A: fair share between directories, no starving | passed |
| P2 | skills/dev-team/references/resource-budget.md, skills/dev-team/references/worktrees.md | B: joined check once | passed |

## Findings
[major] [fixed] skills/project-profiling/references/run-heavy.sh:725 — after 20 minutes the fair share ends and the reported slow case comes back
Scenario: one directory queued 9 runs of 5 minutes at minute 0, one run at a time. Another directory queues one command at minute 21. The 5 hog runs still waiting are older than `unpassed_s`, so each gets turn -1 and all 5 start before it: about 25 minutes of waiting, close to LOCK_WAIT (30). At minute 15 the same command is first. The hog directory was served seconds ago, so it does not starve. Its callers that gave up with exit 75 keep their arrival time, so they stay in front on every rerun.
Evidence: `qa-artifacts/T53/qc/hog.py`. As written, minute 21: hog4, hog5, hog6, hog7, hog8, critical. With the fix below: critical first.
Fix: judge the age by how long the directory got nothing, not by the age of each ticket: `aged = since <= old && $5 == "fair"; if (aged) turn = -1`, where `since` is already the later of arrival and the directory's last ended run; better also count its last start (`survey` has the owner file's mtime in `t`), or several runs of one directory can start before one ends. An unmarked (older) ticket must never be promoted, and its clause becomes `if ($5 != "fair" && !later)`; otherwise it can land before an earlier arrival it waits for itself. Update the Queue comment and `test_run_heavy_waiter_past_the_age_limit_is_passed_by_nobody`, and add the case above plus one where a directory without a start for 20 minutes goes first.

[minor] [fixed] tools/tests/test_scripts2_heavy.py:708 — the comment "Names itself in the file `order` …" belongs to `UNTIL_STOPPED`; the new class was put between them
Fix: move the comment down to the constant.

## Files read
| File | Read |
|---|---|
| skills/project-profiling/references/run-heavy.sh | whole diff, queue, start, exit and no-flock paths |
| tools/tests/test_scripts2_heavy.py | whole diff |
| skills/dev-team/references/resource-budget.md | whole diff (the COST-16 line is T52's) |
| skills/dev-team/references/worktrees.md | whole diff, other mentions of the merge check |

## Criteria
Working tree on 40ff013 (T52 was committed meanwhile, only its COST-16 line left the diff; T53's own diff is unchanged since first read); own lock path.
| Check | Status | Evidence |
|---|---|---|
| Three directories, one with blanks, one at a time | pass | real callers: a0 b0 c0 a1 b1 a2 a3 a4 a5, never two at once |
| Mixed with 1.0.119 callers | pass | 8 callers, 4 of them old: all ended 0, no overlap, no deadlock |
| Two at once, old and new | pass | at most 2 ran, all ended 0 |
| Without flock | pass | same shared order, no overlap |
| Two first or none | pass | total order from shared files, asked again under the start lock; no stall or overlap in any run |
| Killed waiters, dead and stale tickets | pass | dead ticket removed, stale one not counted, the rest went on |
| Nobody starves, share kept | pass | failed first (major above); round 1 below |
| Cost of one `--status` (full survey and queue), 256 KB log | pass | 60 tickets: 1.24-1.34 s new, 1.42-1.56 s old; 20: 0.81-0.87 s against 0.83-0.89 s |
| 90 % gate, start gap, exit 75 | pass | code read: `gates_open` and `claim_arrival` unchanged |
| bash 3.2, macOS | read only | no newer syntax found; not run on either |
| Joined check text | pass | once after the last open branch, both exceptions, merge back unchanged, COST-36 named |
| Developer's last test run | pass | last line of `04_dev_T53.md`: 48 tests, ok; started after the last edit of both files |

## Rule check T53
| Rule | Result | Evidence |
|---|---|---|
| BASE-6 | pass | minor above is a misplaced comment; `check_plugin` ok |
| COST-36 | pass | item 29 says it never waits for a quiet machine |
| One source per rule, no project names | pass | COST-37 and the leader row point to item 29 |

## Commands
`qc/mix.py new3|mixed|two|noflock|killed`, `qc/cost.py`, `qc/hog.py`, `python3 tools/check_plugin` (ok)

## Round 1 re-check
Diff unchanged while checked; own lock path; `qc/r1.py`, `qc/mix.py mixed`. Checks not listed here keep their evidence from the first round.
| Check | Status | Evidence |
|---|---|---|
| Hog scenario at minutes 15, 21 and 28 | pass | the other directory's command is first each time |
| Directory with nothing for 20 minutes | pass | v0 first, then n0 h0 v1 h1: after one start it shares again |
| Two starved directories, one with a blank | pass | v0 w0 n0 v1 w1: longest without a run first, one each |
| Starved directory beside older tickets | pass | v0 n0 a0 o0 o1: no older ticket before an earlier arrival |
| Real callers mixed with 1.0.119 | pass | 8 callers, all ended 0, no overlap |
| Misplaced comment | pass | back at `UNTIL_STOPPED` |

- leftover: [minor] skills/project-profiling/references/run-heavy.sh:455 — the comment line is over 120 characters after the edit; rewrap it, within three lines.

APPROVED T53 (round 1)
