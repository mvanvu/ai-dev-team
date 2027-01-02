# T50
Checked on the uncommitted working tree over 81058f5, 2027-01-02 18:04.

## Parts
| Part | Files | Criteria | State |
|---|---|---|---|
| P1 | run-heavy.sh, test_scripts2_heavy.py | flutter queues at the gate; dart and others keep the lane; small RAM need kept | passed |
| P2 | resource-budget.md, implementation, pwa-headless-ui, project-profiling (and phase0-identity.md, not in the diff) | every rule text treats `flutter test` as heavy | passed |

## Findings
[major] [fixed] P2 skills/dev-team/references/phase0-identity.md:28 — Phase 0 unwraps the Flutter one-file command
Scenario: the profile holds `$TEAM_BIN/run-heavy.sh flutter test <file>`; the next resume follows "a wrapped one-file test command is unwrapped (not in compiled stacks)", and resource-budget.md section 2 says Flutter is no compiled stack -> the profile goes back to bare `flutter test <file>`, agents copy it, and the run never reaches the load gate.
Fix: "a wrapped one-file test command is unwrapped, and a bare one wrapped, as `references/resource-budget.md` section 2 classes its runner". That also repairs existing profiles that hold the bare command.

[major] [fixed] P2 skills/project-profiling/SKILL.md:31 — the profiling step still records the Flutter one-file command unwrapped
Scenario: profiling a Flutter project follows "Record the light command for a single test file too, unwrapped outside compiled stacks" -> bare `flutter test <file>` in the Commands table. The changed template row (line 87, "heavy runners wrapped") now contradicts this step.
Fix: "Record the single-test-file command too, wrapped only where `COST-1` makes it heavy (compiled stacks, `flutter test`)".

[minor] [fixed] P2 skills/pwa-headless-ui/references/mobile-options.md:27 — only one of the heavy commands in the line is wrapped
`flutter analyze` (whole project) and `flutter build apk` are heavy too and stand bare beside the wrapped one, which reads as if they were light. Older text, made misleading by this edit.
Fix: "Verify through `$TEAM_BIN/run-heavy.sh` (`COST-1`) with `flutter analyze`, `flutter test`, `flutter build apk --debug`".

Notes, no change asked:
- `fvm flutter test <file>` queues, but is not recognised as a small run, so without a record it needs `build_gb` instead of at most 1.5 GB. Same before the change.
- With no slot held, a flutter run starts at once even at 90 % CPU or RAM (the general start rule in the script header); live fast-lane runs of other runners do not count as running there. Same as every heavy command.
- Without flock (macOS) small flutter runs now go one at a time and no CPU gate exists there, as for every heavy command.

## Files read
run-heavy.sh (usage header, fast_lane to end), the whole diff, resource-budget.md sections 2 and 7, phase0-identity.md:28, project-profiling/SKILL.md:25-100; text search for flutter, light, one test file, run-heavy, unwrapped over skills, agents, hooks, tools, README.md and .claude/CLAUDE.md.

## Criteria
| AC | Status | Evidence |
|---|---|---|
| flutter test, one file included, waits at the CPU gate | pass | probe_forms: bare, absolute path, fvm, env, bash -c, npx all exit 75 at CPU 95 %; developer's new test |
| RAM gate | pass | by reading: same gates_open path as every heavy command |
| Small RAM need kept | pass | `needs 1536 MB` with build_gb 8 |
| dart test and others keep the lane | pass | dart by name and path exits 3 at CPU 95 %; other runners in heavy-test.log |
| Queue order, start gap, slots | pass | "queued behind 1 earlier caller(s)"; "started less than 6s ago"; AI_DEV_TEAM_SLOTS=1 refuses; idle machine starts at once |
| No /proc | pass | waits on the slot ceiling; without flock: by reading |
| Log lane | pass | lane `slot`, 7 s waited, exit 0 |
| Rule text calls no flutter run light | pass | round 1: both majors fixed |
| Shortened wording of section 2 keeps its meaning | pass | compared phrase by phrase |

## Rule check T50
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | diff holds only the task's files; T51's are separate |
| BASE-3 | pass | red proof in the notes |
| BASE-4 | pass | heavy-test.log: 37 tests ok |
| BASE-6 | pass | only usage text in the script header |
| BASE-16 | pass | test reuses the harness helpers |
| BASE-50, BASE-54 | pass | probes only under qa-artifacts/T50/verify |
| COST-1 | pass | round 1: the texts now follow it |
| COST-26 | pass | only the related test file was run |
| CLAUDE.md: one source per rule | pass | round 1: both lines point to section 2 or COST-1 |
| CLAUDE.md: no project names, plain wording | pass | diff read |
| BASE-2, other COST | n-a | no contract, UI or data |

## Contract checks
n-a

## Commands
`python3 -B qa-artifacts/T50/verify/probe_t50.py`: 4 probes ok in 15 s (probe.log); own lock, fake runners. The developer's tests were not rerun.

First verdict: changes requested (two majors).

## Round 1 re-check (18:06, working tree, the three changed lines only)
| Finding | Result | Evidence |
|---|---|---|
| phase0-identity.md:28 | closed | "wrapped or unwrapped as `references/resource-budget.md` section 2 classes its runner": a bare Flutter command in an old profile gets wrapped; compiled stacks stay wrapped, other runners unwrapped |
| project-profiling/SKILL.md:31 | closed | "wrapped only where `COST-1` makes it heavy (compiled stacks, `flutter test`)"; agrees with the template row at line 87 |
| mobile-options.md:27 | closed | analyze, test and both builds each go through run-heavy.sh |

No new conflict: a search for "unwrapped" and "one-file" in skills and agents finds no other text with the old split. The script and its tests were not part of this round; their evidence stands.

APPROVED T50 (round 1)
