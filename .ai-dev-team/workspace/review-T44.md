# Review T44 (round 0)

Commit `adb2de8` (parent `4afcc22`), branch `task/t44`. Paths are relative to the worktree root.

## Findings

[major] skills/dev-team/references/resource-budget.md:83-85 (also :68, `COST-20`; gates.md:34) - a part that is first tested in a re-check loses its majors and its sweep (`COST-30`, `BASE-32` "no check is lost")
Scenario: a screen part fails the code review, or waits for a failing part, so nothing of it was run in the first verification. Its tests first run in the re-check. There `COST-30` judges "only the round's diff", and only a blocker, `high` security, a fix-caused defect or a failing `AC-n`/listed finding reopens the task. `COST-20` allows the full sweep only on the first verification. An overflow, a missing state, a contract or `USER-n` mismatch found then goes to the leftover batch, or after round 3 the row becomes `done` with the defect open. The Flow per part (qa-verification SKILL.md:24-26) says the opposite: such a defect sets the part to `fix`. Before the merge, qc ran everything in round 0, so this could not happen.
Fix: in `COST-30`, a part tested for the first time in a re-check counts as a first verification: all its checks, the sweep of its screens included, and any major opens the round. Point `COST-20` and gates item 11 to it.

[major] skills/dev-team/SKILL.md:159, :163-164; skills/dev-team/references/gates.md:15 - with two verifiers on one task, one verifier's list starts edits under the other's running test
Scenario: T9 has verifiers A and B. A sends `PARTS` (only A has made its own copy safe), or ends with `CHANGES_REQUESTED` without `PARTS`. Line 159 sends the findings to the developer "in that turn", and line 164 exempts the round's own fix. B is still testing the shared tree or stack and was never told to isolate, so it reports false defects, or a pass on code that no commit holds. Line 163 then waits for "the verifier's final line", one, so the re-check can start while B still runs.
Fix: in **One verifier per task**: both test a fixed commit or their own copy from the start, else the first fix request waits for both final lines; a re-check starts after both final lines and the `DONE`.

[major] skills/qa-verification/SKILL.md:26 against skills/dev-team/references/rule-packs.md:103 (`BASE-46`) - the retest rule for a passed part misses what it depends on at run time
Scenario: the file's own example. P3 (`src/screens/Export.vue`, "needs P2") passed in round 1; a round 2 fix changes P2 (`src/export/**`, server code). The screen does not import it, so by Flow item 6 "its evidence stands", and `APPROVED` covers a screen flow never run on the final server code. `BASE-46` (evidence newer than "the runtime code it ran") and gates item 19 call the same evidence stale. Either a regression is approved or the leader sends back a verdict that followed its text.
Fix: Flow item 6: retest where the fix touches code the part's evidence ran: its files, what they import, the parts it needs, an API, schema or data it uses (`BASE-46`).

[major] skills/dev-team/references/rule-packs.md:35 with gates.md:17, :55 and skills/qa-verification/references/e2e-quality.md:43, :48 - the `E2E` checks have an owner, but no place for the result and a narrower check
Scenario: a screen task with specs. §2 gives `E2E` to the plan's reviewer, who "writes no file"; the verifier therefore returns no `E2E` rows, while §7 (:151) asks it for "every rule ID of the task", gates item 1 for "every pack of the task" and **Coverage** for `pass` "from its verifier". The leader sends back a correct verdict, or lists `E2E-1`, `2`, `4`, `6` to `9` as unverified on every screen task. The draft check at `PREPARED` also shrank to `e2e-lint` plus a `grep` of titles and `expect` lines, which cannot show page health, isolation or evidence on failure (`E2E-6`, `E2E-8`, `E2E-9`); the former reviewer read the drafts in the task review.
Fix: the plan's reviewer judges the plan and expected results (`E2E-1`, `E2E-2`, `E2E-4`), its result in the plan's Review log, and the verifier's table cites that row; the verifier returns `E2E-6` to `E2E-9` itself. Or the plan's reviewer reads the drafts in full and its rows are copied into the verdict file. Name the exception in gates item 1, **Coverage** and §7.

[minor] skills/dev-team/references/resource-budget.md:94-95 - batch mode: `PARTS T{id}: 0 fix, <n> testing` is the whole report, but SKILL.md:159 and gates item 25 say a `PARTS` message opens a round, and gates.md:16 applies only item 3 to it. An incomplete `## Files read` is therefore seen only after the merge into the integration branch and its gate run.
Fix: say that `0 fix` opens no round, and that items 1 and 2 are checked on the verdict file before the batch merges.

[minor] skills/dev-team/references/gates.md:18 - two verifiers: `review-coverage T{id} <verdict file>` prints the other group's files as missing for each of them, and that output "decides this item". For a split by criteria no text says who reads which files.
Fix: run it per file with `-- <its group's files>`; a split by criteria still divides the files to read.

[minor] skills/dev-team/SKILL.md:127 - a fresh verifier after a crash or pause reads "those notes and the task diff"; only the old run's files are named, not `05_verify_T{id}.md` with its `## Parts`. It repeats the walks of passed parts.
Fix: name the file; it goes on from the States and keeps the findings.

[minor] agents/verifier.md:14 and skills/qa-verification/SKILL.md:31 - a task without Prepare (light tier, `no prepare:`) still needs "the reviewed test plan", and the former self-check is gone, but Verify mode names no step for `PLAN_READY`. The verifier does not know whether to end its turn or to go on.
Fix: in mode 2: with specs to write and no approved plan, test the other criteria, then end the turn with `PLAN_READY T{id}`.

[minor] skills/dev-team/SKILL.md:163 - dropped duty: the case of a defect found in behaviour that testing had passed joined the brief of every later task that reads the same data. **Recurring defect classes** needs two tasks, so it does not cover this.
Fix: keep that half sentence.

[minor] skills/dev-team/references/other-systems.md:46 - still names "the QA report", which no longer exists (`BASE-20`).
Fix: "the verdict file".

[minor] skills/dev-team/references/rule-packs.md:164 "- a `fail`" (lower case at the start) and worktrees.md:17 "the verifier's brief, which always name" (names).

Checks: `python3 tools/check_plugin` ok (57 files, 22 packs), `claude plugin validate .` passed. Names, files, modes and final lines agree with brief-T44-contract.md. Single-verifier flow played through (failing part, waiting part, defect from tests, late finding after `DONE`, shared stack without a copy, `BLOCKED`): no step where two sides wait for each other.

## Files read
| File | Read |
|---|---|
| .claude-plugin/marketplace.json | read |
| .claude-plugin/plugin.json | read |
| .claude/CLAUDE.md | read |
| README.md | read |
| agents/developer.md | read |
| agents/qc.md (deleted, from the parent commit) | read |
| agents/reviewer.md (deleted, from the parent commit) | read |
| agents/verifier.md | read |
| hooks/hooks.json | read |
| scripts/icon-source.svg | read |
| skills/code-review-checklist/SKILL.md | read |
| skills/code-review-checklist/references/golden-review.md | read |
| skills/dev-team/SKILL.md | read |
| skills/dev-team/references/gates.md | read |
| skills/dev-team/references/hand-off.md | read |
| skills/dev-team/references/hang-up.md | read |
| skills/dev-team/references/leader-budget.md | read |
| skills/dev-team/references/other-systems.md | read |
| skills/dev-team/references/phase0-identity.md | read |
| skills/dev-team/references/plan-phases.md | read |
| skills/dev-team/references/request-research.md | read |
| skills/dev-team/references/resource-budget.md | read |
| skills/dev-team/references/rule-packs.md | read |
| skills/dev-team/references/team-paths.md | read |
| skills/dev-team/references/test-environment.md | read |
| skills/dev-team/references/test-scenarios.md | read |
| skills/dev-team/references/worktrees.md | read |
| skills/implementation/SKILL.md | read |
| skills/off/SKILL.md | read |
| skills/project-profiling/SKILL.md | read |
| skills/pwa-headless-ui/references/connectivity.md | read |
| skills/pwa-headless-ui/references/native-feel.md | read |
| skills/qa-verification/SKILL.md | read |
| skills/qa-verification/references/browser-testing.md | read |
| skills/qa-verification/references/e2e-quality.md | read |
| skills/security-review-checklist/SKILL.md | read |
| skills/security-review-checklist/references/full-audit.md | read |
| skills/technical-design/SKILL.md | read |
| skills/ui-ux-design/SKILL.md | read |
| skills/ui-ux-design/references/design-gate.md | read |
| skills/ui-ux-design/references/ease-of-use.md | read |

Read as diff hunks for every file; in full: the three agent files, qa-verification SKILL.md (old and new) and e2e-quality.md; the unchanged parts of the others only where a changed rule points to them.

## Rule check T44
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | `git show HEAD --name-status`: 41 files, all in the board row's scope or the contract's T44 list |
| BASE-2 | pass | agent type, modes, files, `PARTS` line, states, final lines and the `no prepare:` note compared with brief-T44-contract.md |
| BASE-6 | pass | the only changed code comment is scripts/icon-source.svg:9, one line; texts are in English |
| BASE-7 | pass | `rule-checks.sh commits HEAD~`: ok; message without attribution |
| BASE-16 | pass | `BASE-46`, `COST-30` and gates items rewritten in place, no new rule ID |
| BASE-20 | fail | other-systems.md:46 "the QA report" (minor); the other old names left are the resume line (SKILL.md:127) and "plan's reviewer" |
| BASE-25 | pass | both guard commands run again here: ok |
| BASE-32 | fail | the user's decision "no check is lost": findings 1 and 4; flow per part in the user's order: pass |
| BASE-45 | pass | REQ-1 to REQ-5 read in brief-T44.md, each with text in the diff |
| BASE-52 | pass | no quoted user words, no project names in the added lines |
| BASE-56 | pass | no option or rule the brief does not ask for |
| COST-2 | pass | own run: no suite, only the two commands of the brief |
| COST-30 | fail | finding 1: the rewritten text contradicts the Flow per part |
| COST-31 | fail | notes, Failure cases: "a rule whose verifier is named nowhere" is marked n-a, yet the `E2E` rows have no place (finding 4) |

n-a: BASE-8 (no dependency) · BASE-9, BASE-21 (no code, no secret) · BASE-10 (merged) · BASE-12, BASE-28, BASE-33 (no other system) · BASE-22, BASE-23, BASE-26, BASE-27, BASE-30, BASE-36, BASE-37, BASE-38, BASE-39, BASE-42, BASE-44, BASE-46, BASE-47, BASE-48, BASE-53, BASE-55 (rule text only: no product feature, test, data, schema or screen) · BASE-35 (leader)
Self-attested, not checked: the `BASE` IDs rule-packs.md §2 lists and the other `COST` items.

CHANGES_REQUESTED T44 (round 0)

## Round 1

Scope: `adb2de8..85f6a18` (10 files, diff read in full, with the passages it points to). Another reviewer than round 0. The round 0 list above keeps its wording; its four majors and seven minors are closed as follows.

| # | Finding of round 0 | State | Where |
|---|---|---|---|
| 1 | part first tested in a re-check | closed | resource-budget.md:68, :83-85; qa-verification SKILL.md:26; gates.md:28, :33 |
| 2 | two verifiers, edits under a running test | closed | gates.md:15; qa-verification SKILL.md:23; dev-team SKILL.md:159, :163 |
| 3 | retest of a passed part | closed | rule-packs.md:103, pointed to by qa-verification SKILL.md:26 and gates.md:42; one wording gap left, below |
| 4 | `E2E` rows without a place, narrower draft check | closed | e2e-quality.md:48; rule-packs.md:35 |
| 5 | batch mode `0 fix` | closed | resource-budget.md:94; gates.md:16, :49 |
| 6 | coverage with two verdict files | closed | gates.md:15, :18; the usage in T46's rule-checks.sh takes several files |
| 7 | fresh verifier after a crash | closed | dev-team SKILL.md:127 |
| 8 | no step for `PLAN_READY` without Prepare | closed | verifier.md:14; e2e-quality.md:50 |
| 9 | dropped duty | closed | dev-team SKILL.md:163 |
| 10 | "the QA report" | closed | other-systems.md:46 |
| 11 | two typos | closed | rule-packs.md:164; worktrees.md:17 |

Flows played through the changed texts:
- First tested in round 2, with a defect: the part goes to `fix`, the next round opens (COST-30), same developer. First tested in the re-check of round 3: round 4 (gates item 11), then `blocked`, never `done` with the defect open.
- Two verifiers, one cannot isolate: the other may still send `PARTS`; the leader holds every finding until both final lines. Neither verifier waits for the other, so no standstill.
- Server fix behind a passed screen: the screen is tested again (BASE-46); gates item 19 uses the same rule.
- E2e drafts: the leader reads them on an ordinary task, a second verifier on a high-risk one; the rows stand in the verdict file, where gates item 1 and Coverage look. `verdict-gate` itself only proves that the table exists; the leader's item 1 finds missing `E2E` rows.

### Findings
- minor: skills/dev-team/references/rule-packs.md:103 - `BASE-46` names a server part "whose answers it shows", which fits a screen only. Scenario: P1 is a background job that posts to the endpoint of P2 and passed in round 1; the round 2 fix changes P2. The job shows nothing and imports nothing of P2, so read literally its evidence stands. Fix: "a server part, schema or data it uses".

### Files read
| File | Read |
|---|---|
| agents/verifier.md | read |
| skills/dev-team/SKILL.md | read |
| skills/dev-team/references/gates.md | read |
| skills/dev-team/references/other-systems.md | read |
| skills/dev-team/references/resource-budget.md | read |
| skills/dev-team/references/rule-packs.md | read |
| skills/dev-team/references/test-scenarios.md | read |
| skills/dev-team/references/worktrees.md | read |
| skills/qa-verification/SKILL.md | read |
| skills/qa-verification/references/e2e-quality.md | read |

(the round's diff and the passages it points to, not each file from start to end)

### Rule check, round 1
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | `git diff --stat`: 10 files, each hunk belongs to one of the 11 findings |
| BASE-20 | pass | other-systems.md:46; the old names left are the resume line (SKILL.md:127) |
| BASE-32 | pass | flow per part in the user's order; findings 1 and 4 closed, so no check is lost |
| BASE-46 | pass | one source, two pointers; wording gap listed as a minor |
| COST-20 | pass | resource-budget.md:68 speaks of a part's first verification |
| COST-30 | pass | resource-budget.md:83-85 agrees with qa-verification SKILL.md:26 and gates.md:28, :33 |
| COST-31 | pass | 04_dev_T44.md, Failure cases: the owner, two-files and lost-check cases answered with their places |

Checks: `python3 tools/check_plugin` ok (57 files, 22 packs); `git diff --check` clean. Not run: the test suite, as the brief says.

APPROVED T44 (round 1)
