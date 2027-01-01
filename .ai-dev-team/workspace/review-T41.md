# Review T41: leader and agent starts, texts

First review, whole task diff `c70b1bd..task/t41` (commit c8697b5). Paths are relative to the worktree; `R/` is `skills/dev-team/references/`.

Method: old and new texts compared block by block, plus a scripted list of every old sentence that no longer occurs in the tree. The moved blocks kept their wording. The findings are about triggers and read-lists, not about deleted rules.

## Findings

[major] 1. skills/dev-team/SKILL.md:28, R/routing.md:3 — A resume is told to skip the file that holds the resume rules (`BASE-32`, D42)
Scenario: any resume. The line says "A resume of planned tasks goes on without it". The row "Continue / resume / follow-up" (R/routing.md:17) is now the only place that says a resume shows the Fable policy in its first board line, and that a task the leader would add on its own is proposed first while the user is present. Neither rule is seen. The row of the run's own route is also unseen: "rerun 1" after the scaffold task (R/routing.md:12; else only in project-profiling, which that step would load), "no core component edits" (:15) and "include `security`" in Phase 5 for a mobile run (:16; plan-phases.md:41 asks for it only when flagged or tagged).
Fix: move the two resume rules into R/phase0-identity.md Steps 5 and R/hand-off.md §2, and let a resume read the row of its own route plus the open light-tier or docs-only bullet. Change both sentences.

[major] 2. skills/dev-team/SKILL.md:88 and :110, R/gates.md:3 — After a context summary, or on a resume with an open round, the moved rules are not read again (`BASE-32`, D42)
Scenario A: Claude Code compacts the leader during fix round 2. Step 6 re-reads SKILL.md, the user rules, the board and the decisions (and leader-budget.md, :43). The fix rules used to come back with SKILL.md. Now they sit behind "at a session's **first** message with findings" and "before its first use in a session", which have already passed. The leader goes on without the re-check conditions, "what, not how", the oracle rule and the escalation. R/worktrees.md §10 and an open light-tier bullet of R/routing.md are lost the same way.
Scenario B: a new session finds T4 in `fix`, Rounds 1 (the case of R/test-scenarios.md, "interrupted run"). Its first event is the brief of a replacement developer, then a `DONE`. No message with findings arrives, so **Fix rounds** is not read before the brief or the re-check.
Fix: in step 6 add "a reference section read before the summary counts as unread: read it again before its next use". Change the trigger at SKILL.md:110 and R/gates.md:3 to "before the first step on a fix round in this session (findings, a row in `fix`, a re-check), a `BLOCKED` verdict or a `not mine` failure".

[major] 3. R/hand-off.md:20 — After a pause or on another machine the user rules are no longer read (`BASE-32`, D42)
Scenario: `resume: pause on …`, or a second machine. The old text kept "items 2–4", and item 2 was the `board-open` output and `user-rules.md`. The new text keeps "items 3–5"; reading the board and the user rules is now in item 1, which is left out. R/phase0-identity.md never names `user-rules.md`, so a literal reader of a full Phase 0 briefs without the `USER-n` texts.
Fix: "items 1 and 3–5 still apply", or name `board-open` and `user-rules.md` in Steps 5.

[major] 4. R/rule-packs.md:8 with R/resource-budget.md:37 — Agents no longer see the rule not to hold heavy work back (D44, `BASE-32`)
Scenario: agents are told to read resource-budget.md §4 only "when a heavy command waits". Its second bullet is the only agent-facing text of D44 ("Never hold a run back yourself, or ask anyone to, because the machine looks busy or someone measures: queue it", and how to take speed figures). `COST-36` is leader-only. An agent that decides to wait before queueing has no waiting command, so it never opens §4. The guard sees only what such an agent writes, once in its final report, not that it waits.
Fix: move that bullet to §2 (**Heavy**), which every agent reads, or put §4 in the always-read list (828 bytes).

[minor] 5. R/rule-packs.md:8 — The verifier's read-list leaves out what it needs for its table
§7 wants a row for every rule "except self-attested ones", and code-review-checklist/SKILL.md:15 sends the verifier to §2; the list of self-attested `BASE` rules is only there. The new line names §3, §7 and §9 rows and says never more. The `TOOL` severities (§4) are missing for a scaffold task too.
Fix: add "the `BASE` row of §2, and §4 with pack `TOOL`" for the verifier.

[minor] 6. R/rule-packs.md:108 against skills/dev-team/SKILL.md:70 and e2e-quality.md:57 — Two wordings of one rule (`BASE-32`)
The fixed brief line and e2e-quality.md now say "while a developer runs" and cite `BASE-50`, which still says "while another agent works on it (guard: while a developer runs)". A verifier beside a second verifier reads both. The guard's own test allows that case.
Fix: reword `BASE-50` to "while a developer runs (guard)".

[minor] 7. R/hand-off.md:21 — `COST-33` is read "at the first checkpoint", but its interval is needed when the checkpoint is armed
SKILL.md:77 points to `COST-33` for the interval, so it can be found. Fix: "`COST-33` before the first checkpoint is armed".

[minor] 8. R/hand-off.md:19 — The fallback when `light-start` fails does not resolve the paths
It names `board-open $TEAM_WS`, `user-rules.md` and three items, but not the export line; only `TEAM_BIN` is pointed to. Fix: start it with "resolve the paths (`team-paths.md` §2)".

[minor] 9. agents/developer.md:49 — Pointer to a heading that is not there
"blocks it at the round limit (→ Rounds)" means a dev-team section that is now in R/gates.md **Fix rounds**.

[minor, leader's file] 10. .claude/CLAUDE.md:12 — "New agent → also update the team table, routing and build loop in `skills/dev-team/SKILL.md`": routing is now in `references/routing.md`. README.md needs no change.

Budget: SKILL.md is 32,580 of 33,000 bytes, so put the fixes for 1 to 3 mainly in the references.

## Bytes
Recounted from the two trees: SKILL.md 50,391 → 32,580; developer 83,568 before (four whole files), about 62.7 KB after, with the named sections. Both match the notes. The notes do not say whether the leader's start counts rule-packs.md §1 (1,047 bytes, now needed for brief line 5); it would not change the result. The fixes of 1 to 4 cost under about 1.5 KB. The gain holds.

## Files read
| File | State |
|---|---|
| agents/developer.md | read |
| agents/verifier.md | read |
| skills/dev-team/SKILL.md | read |
| skills/dev-team/references/fable.md | read |
| skills/dev-team/references/gates.md | read |
| skills/dev-team/references/hand-off.md | read |
| skills/dev-team/references/leader-budget.md | read |
| skills/dev-team/references/phase0-identity.md | read |
| skills/dev-team/references/plan-phases.md | read |
| skills/dev-team/references/resource-budget.md | read |
| skills/dev-team/references/routing.md | read |
| skills/dev-team/references/rule-packs.md | read |
| skills/dev-team/references/test-environment.md | read |
| skills/dev-team/references/test-scenarios.md | read |
| skills/dev-team/references/worktrees.md | read |
| skills/implementation/SKILL.md | read |
| skills/qa-verification/references/e2e-quality.md | read |
| skills/technical-design/SKILL.md | read |
| tools/check_plugin/docs.py | read |

For long references with a small change, "read" means every changed line and the sections it touches.

## Rule check T41
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | 19 files, all within the board row; `docs.py` changes three budgets only |
| BASE-2 | pass | hand-off.md:19 names `light-start <repo>` with the content agreed in brief-T41.md |
| BASE-6 | pass | English; no code comment added; no history in the texts |
| BASE-7 | pass | one commit, c8697b5, imperative English, no attribution, no team files |
| BASE-16 | pass | moved blocks went to the owning reference; `routing.md` is new and its reason holds |
| BASE-20 | pass | search for old headings and pointers: one left in the task's files (finding 9) |
| BASE-25 | pass | `python3 tools/check_plugin`: ok, 58 files, 22 rule packs |
| BASE-32 | fail | D42 and D44: findings 1 to 4; two wordings: finding 6; D41 and D45 texts unchanged |
| BASE-35 | pass | rules rewritten under their own ID; no check renumbered |
| BASE-45 | pass | REQ-1 text, REQ-3, REQ-4 and both wording leftovers have their text in the diff |
| BASE-46 | pass | the check was rerun on c8697b5 |
| BASE-52 | pass | the notes quote no user words |
| BASE-56 | pass | no option or step beyond the brief |

n-a: BASE-8 (no dependency) · BASE-9, BASE-21, BASE-22, BASE-23 (no input, secret, name or entry path) · BASE-10 (merged) · BASE-12, BASE-28, BASE-30, BASE-33, BASE-48 (no other system or machine state) · BASE-26, BASE-27, BASE-36, BASE-37, BASE-38, BASE-39, BASE-42, BASE-44, BASE-47, BASE-53, BASE-55 (no app code, test, schema, formatter run or screen)

`COST-8`, `COST-16` and `COST-31` in resource-budget.md are word for word as before. The developer's own table has `COST-8` as `fail` (first edit at about 150k tokens): for the ledger, not a finding.

CHANGES_REQUESTED T41

## Round 1
Re-check of findings 1 to 9 on `c8697b5..b53574b` only. Finding 10 stays with the leader.

| Finding | Result | Evidence |
|---|---|---|
| 1 | fixed | skills/dev-team/SKILL.md:28 and R/routing.md:3: every resume reads the Continue row, the row of its own route and an open light-tier or docs-only bullet; reached from R/hand-off.md:21 and R/phase0-identity.md:14 |
| 2 | fixed | SKILL.md:88: reading triggers start over after a summary, for every section read earlier; SKILL.md:110, R/gates.md:3 and :61 also fire on a row in `fix` and a re-check |
| 3 | fixed | R/hand-off.md:20 keeps the open board and `user-rules.md`; R/phase0-identity.md:14 names `user-rules.md` |
| 4 | fixed | R/resource-budget.md:20: the bullet stands word for word in §2, which every agent reads; gone from §4. The pointer to §4 in qa-verification/SKILL.md:38 is about the 429 text, still there |
| 5 | fixed | R/rule-packs.md:8: the verifier also reads the `BASE` and `COST` rows of §2, and §4 with pack `TOOL` |
| 6 | fixed | R/rule-packs.md:108: `BASE-50` says "while a developer runs (guard)"; no "another agent works" left in skills or agents |
| 7 | fixed | R/hand-off.md:21: `COST-33` before the first checkpoint is armed |
| 8 | fixed | R/hand-off.md:19: the fallback starts with the paths |
| 9 | fixed | agents/developer.md:49 names `references/gates.md` **Fix rounds** |

Scenarios replayed on the new texts:
- Resume after a hand-off: §2 item 1, then item 3 sends the leader to the three parts of routing.md. The Fable line and "proposed first" are seen.
- Context summary during fix round 2: step 6 makes **Fix rounds**, worktrees.md §10 and the routing bullets unread again, before the next spawn, decision or message.
- Session that opens on a row in `fix`: **Fix rounds** comes before the developer's brief; the scenario in R/test-scenarios.md:61 says the same.
- Pause or another machine: the board and the user rules are read by both ways (hand-off.md item 2, Steps 5).
- Agent before its first heavy command: §2 holds the rule.

New faults from the round: none found. SKILL.md is 32,783 of 33,000 bytes: 217 left for later edits.

### Files read
| File | State |
|---|---|
| agents/developer.md | read |
| skills/dev-team/SKILL.md | read |
| skills/dev-team/references/gates.md | read |
| skills/dev-team/references/hand-off.md | read |
| skills/dev-team/references/phase0-identity.md | read |
| skills/dev-team/references/resource-budget.md | read |
| skills/dev-team/references/routing.md | read |
| skills/dev-team/references/rule-packs.md | read |
| skills/dev-team/references/test-scenarios.md | read |

### Rule check T41, round 1
| Rule | Result | Evidence |
|---|---|---|
| BASE-1 | pass | nine files, each line traces to a finding |
| BASE-7 | pass | commit b53574b: imperative English, no attribution, no team files |
| BASE-20 | pass | pointers to moved text searched again; none left over |
| BASE-25 | pass | `python3 tools/check_plugin` ok on b53574b |
| BASE-32 | pass | D42: every moved rule has a trigger that fires in the five scenarios; D44: resource-budget.md §2; `BASE-50` has one wording; D41 and D45 untouched |
| BASE-35 | pass | rules rewritten under their own ID |
| BASE-46 | pass | the check ran on the round's commit |

APPROVED T41
