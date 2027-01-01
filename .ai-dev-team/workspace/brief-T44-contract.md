# T44 and T46 — what both halves of the merge build on
The requirements are in brief-T44.md (REQ-1 to REQ-5). The task is split into disjoint files; the names below are fixed, so neither half waits for the other. A name that turns out wrong is reported to the leader (BLOCKED with the proposal), never changed by one half alone.

## Files
- **T44, text**: agents/**, skills/** except the scripts below, README.md, .claude/CLAUDE.md, .claude-plugin/*.json, hooks/hooks.json, the icon source if it names the roles.
- **T46, code**: tools/** (guard, snippets, check_plugin, tests), skills/project-profiling/references/rule-checks.sh and run-heavy.sh, skills/dev-team/references/final-review.workflow.js, hooks/*.tsx.

## Names
| What | New | Still read for a run in progress |
|---|---|---|
| agent type | `ai-dev-team:verifier`, also `verifier` without prefix | `reviewer`, `qc`, with and without prefix |
| modes, first words of a brief | `Prepare T{id}`, `Verify T{id}`, `Re-check T{id}`, `Plan review T{id}`, `Threat model`, `Final review <dimension>`, `Full audit`, `Sign-off` | `Review T{id}`, `QC T{id}` |
| verdict file | `$TEAM_WS/05_verify_T{id}.md`; two verifiers on one task: `05_verify_T{id}-<group>.md` | `05_review_*`, `05_qc_*`, `review-T{id}.md` |
| sign-off report | `$TEAM_WS/05_sign-off.md` | `05_qc_report.md` |
| parts table, at the top of the verdict file | `## Parts`, columns Part, Files, Criteria, State; states `review`, `testing`, `passed`, `fix` | none |
| interim message | first line `PARTS T{id}: <n> fix, <n> testing`, then the findings of the failing parts | none |
| final line | `APPROVED T{id}`, `CHANGES_REQUESTED T{id}`, `BLOCKED T{id}` | `QC_PASS`, `QC_FAIL`, `QC_BLOCKED` |
| e2e test plan | `PLAN_READY T{id}`, `PLAN_PASS T{id}`, `PLAN_FAIL T{id}` stay as they are | |
| script call | `rule-checks.sh verdict-gate verifier <file>`: what the reviewer and the qc forms check today, plus: every part `passed` under an `APPROVED` | `verdict-gate reviewer`, `verdict-gate qc` |
| board note, no Prepare beside the build | `T{id} no prepare: <reason>` | `T{id} single-verifier:`, `T{id} no qc slot:` |
| board note, review later | `T{id} review waits: <reason>` stays | |

## Behaviour the guard holds
- While a developer builds a board task, a verifier slot is free and no verifier was spawned for it: the turn goes back once per task (as COST-19 today), unless the check set or the note exists.
- A row past its DONE gate without a verifier started or resumed since: the turn goes back once per task and round (as today). One verifier satisfies it; an old reviewer or qc does too.
- An interim `PARTS` message with parts to fix is no final verdict: the task keeps its state, and a developer may be resumed while the verifier runs. That verifier tests a fixed commit or its own copy.
- What the guard forbids a qc today (project-file edits while a developer runs, tabs, browsers) holds for the verifier, which writes tests as qc does.

## Verdict file, as `verdict-gate verifier` reads it
- A finding fixed later stays in the file, marked `[fixed]` after its severity (`[major] [fixed] file:line - x`), or with a `fixed` cell in a table row. An unmarked blocker, major, critical or high under `APPROVED` fails the gate.
- The last line that opens with `APPROVED`, `CHANGES_REQUESTED` or `BLOCKED` is the verdict. A State cell holds exactly one of `review`, `testing`, `passed`, `fix`.
- `05_sign-off.md` has the same form with `## Rule check`, and needs neither `## Parts` nor `## Files read`.
