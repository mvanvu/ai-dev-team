# T52
## Parts
| Part | Files | Criteria | State |
|---|---|---|---|
| P1 | guard/rules.py `stop_denial`, `background_command`, `agent_denial`; session.py; hooks.json; tests | a stop past the point is refused once; legitimate stops, leader, other sessions, guard off untouched; fails open | passed |
| P2 | guard texts (`CONTEXT_REASON`, `CONTEXT_WORKFLOW_REASON`), COST-16, agents/*.md, CLAUDE.md | an agent that reads only the text lets runs end, then hands over | passed |

## Findings
[major] [fixed] tools/team_tool/guard/rules.py:493 (`CONTEXT_REASON`) — with a server or watcher running, the notice tells the agent to wait for an end that never comes
Scenario: an agent passes the point with a dev server, watcher or emulator in the background. The notice said to let background commands run to their end, not to stop them, and to hand over when none is left. It ends its turn, no end is announced, and no HANDOVER comes until the leader's stuck-agent check. This contradicted COST-5. COST-16, agents/developer.md:40, agents/verifier.md:41 and `CONTEXT_WORKFLOW_REASON` had the same gap.
Fix: tests and builds run to their end; servers, watchers and emulators are stopped (COST-5) before `HANDOVER`.

[minor] [fixed] skills/dev-team/references/resource-budget.md:64 (COST-16) — order differs from the guard and agents/developer.md
Scenario: notes left for last can be overtaken by the compaction.
Fix: full notes, let runs end, add their results, then `HANDOVER T{id}`.

[minor] tools/team_tool/guard/rules.py (`stop_denial`) — a task that already ended is refused once too
Scenario: the refusal costs one needless call. Kept as a known cost.
Fix: pass when the log holds a notification with that task id.

[minor] [fixed] tools/team_tool/guard/rules.py:507 — "Only this call was refused; the next ones go through" was not exact: a later `TaskStop` is refused once.
Fix: both notices now name that refusal.

## Files read
| File | State |
|---|---|
| tools/team_tool/guard/rules.py | read |
| tools/team_tool/guard/session.py | read |
| hooks/hooks.json | read |
| tools/tests/test_guard3_context.py | read |
| skills/dev-team/references/resource-budget.md | read |
| agents/developer.md | read |
| agents/verifier.md | read |
| .claude/CLAUDE.md | read |

## Criteria
Evidence: the real entry `bin/run guard`, working tree on 1dcf82f, driven by `qa-artifacts/T52/drive.py`.
| Criterion | Status | Evidence |
|---|---|---|
| A stop of an own running command past the point is refused, once per task | pass | first call denied, repeat passes |
| The hand-over notice still comes after a refused stop | pass | next Bash call denied once, then passes |
| Under the point, leader, no team session, no task id | pass | all pass through |
| Fails open | pass | broken line, unreadable log: pass, exit 0, empty stderr |
| `leader_guard: off`, marker not writable, monitor or unknown id | pass | test_other_stops_pass |
| Cost | pass | about 0.1 s per `TaskStop` only; 0.2 to 0.3 s with a 40 MB log |
| The texts let an agent finish its runs, then hand over | pass | round 1: both notices, COST-16 and the agent lines, read in full |

## Rule check T52
| Rule | Result | Evidence |
|---|---|---|
| BASE-3 | pass | 4 tests cover refusal, passes, text, matcher |
| BASE-6 | pass | one comment, names a trap |
| BASE-14, BASE-15 | pass | texts agree with the new lines |
| COST-5 | pass | round 1: servers, watchers and emulators are stopped before `HANDOVER` |
| COST-16 | pass | round 1: same order in the rule, the guard and the agent files |
| Files that change together | pass | CLAUDE.md, hooks.json, agents, tests; README does not describe this rule |
| check_plugin | pass | ok |

## Commands
- `run_tests.py test_guard3_context.py`: 36 tests ok, again after round 1
- `tools/check_plugin`: ok, again after round 1

## Re-check, round 1
Only the round's changes were judged: no regression, no new finding. The server clause is asserted for both notices; the real hook entry decides as before the round.

APPROVED T52 (round 1)
