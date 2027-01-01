# Dev Team orchestrator — test scenarios

Expected behavior of the `ai-dev-team:dev-team` skill, used when changing or evaluating the orchestrator.

## Normal flow — feature
1. User: "Add password reset by email." Profile exists (Symfony + React); `superpowers` is installed.
2. Leader runs `superpowers:brainstorming`: one question at a time, token TTL defaults to 30 min, spec approved; leader adds `has_ui=true`, `security_sensitive=true`, `AC-1…AC-5`.
3. Phase 3: developer (UI design) and verifier (threat model, `SEC-1…SEC-3`) run in parallel while the leader writes the plan with `superpowers:writing-plans`, stopping before its execution handoff; board: 4 tasks, 2 tagged `security`, 1 `ui`.
4. Build loop: T2's `DONE` is accepted only with its `## Rule compliance` table; its verifier passes the mail template and fails the token endpoint (`high`: not single-use) → `PARTS T2: 1 fix, 1 testing`, round 1 opens with the same developer. The template's tests find a wrong link → `CHANGES_REQUESTED T2`, same round. Both fixed → `Re-check T2` → `APPROVED T2`.
5. One sign-off: full suite once. Final review workflow: `correctness` + `security` + `ui`, all `verifier` agents, 1 minor finding. Report lists 4 tasks done, all ACs pass.

## Normal flow — small change
1. User: "Quick fix: the CSV export date is off by one." Profile exists.
2. Leader writes a one-row board (Rules: `QUERY` not needed; `BASE` implied) and briefs a developer; the developer adds a failing test, fixes, reports `DONE` with `BASE-1/2/3/4/9` rows.
3. One verifier, no Prepare: `APPROVED` (one part; diff read, related tests run); no Phase 5. Report in a few lines.

## Normal flow — new template pack
1. User: "Add a 'corporate' template." Profile: Vue 3 + reka-ui, PWA, Capacitor.
2. Developer (UI design) specs tokens + per-component recipe changes; a developer copies `src/templates/default/` → `corporate/`, edits only tokens/recipes/shells, sweeps the changed screens at every `ui_widths` × `ui_themes`.
3. The verifier confirms `git diff` touches nothing under `src/ui/core/` or `src/features/`, judges the contact sheets and runs component tests against both templates without re-sweeping the same build id.

## Error flow — Phase 5 dimension fails
1. The `ui` dimension agent fails twice → returns null.
2. Workflow logs "1 review dimension(s) failed"; `missingDimensions: 1`.
3. Leader reports the missing UI review and offers to resume it via `resumeFromRunId`.

## Edge flow — large final review
1. `review-groups main HEAD` prints 3 groups for 540 KB of diff and a `cost:` estimate of 1.4M per dimension; the leader notes 6 agents and 2.8M on the board and passes them as `groups` with the two endpoints that cross them as `contracts`.
2. `correctness` and `security` run as 6 agents, `max_verifiers` at a time. One passes its hand-over point (`COST-16`): the guard refuses one call, and it returns its findings with 4 files in `notReviewed`.
3. The script sends the 4 files to one further verifier. A file that one leaves too comes back in the result's `notReviewed`, and the leader has it reviewed or names it in the report.

## Edge flow — developer whose task does not fit
1. T5's developer passes its hand-over point with the API done and the import job not begun; the guard refuses one call. It proves the API, writes `## Hand-over` for the rest and returns `SPLIT T5`, the job and its files named as the part left.
2. The API goes to review as T5. The leader adds `T5b` with `own row: split`, moves the job's criteria and files to it, and briefs it with the next step, files with line ranges and the note headings to read.

## Edge flow — leader past its hand-over point
1. Under the launcher, with T4 in review and T5 in a fix round, the context passes the hand-over point; T6 is ready.
2. The guard refuses every spawn. T4's prepared verifier and T5's developer go on by `SendMessage`; a verification that needs a new agent goes first in the `resume:` note.
3. No agent runs any more: board, `resume:` note (T6: `todo`, sonnet developer, its packs, `Prove first`, where to look), last message `🔄 …`. The fresh session runs `light-start`, then reads the sections T6's brief needs, and starts T6 within the target of `hand-off.md` §2.
4. A note written by `/pause`, or read on another machine, gets Phase 0 as written instead.
5. In a plain `claude` session the user types `/clear` instead. Had Claude Code compacted the conversation before that turn end, the leader would go on after Phase 0 step 6.

## Edge flow — findings after the build started
1. `Planned: T1, T2, T3`. T1's verifier and developer report defects: one fix round on T1, `SendMessage` to its developer.
2. The re-check finds a major the fix did not cause, in a part tested before: approved, listed `- leftover:`; T1 is `done`.
3. A developer spawn for a new row `FR-1` without `own row:` is refused.
4. After T3 the list becomes `POLISH-<area>` rows, then sign-off.

## Edge flow — a due time passes
1. T4 is briefed at 13:20 with `report by 14:05` and `Prove first: the export library streams 100k rows`; the `eta:` line names T4 14:05, and the checkpoint is armed for 14:05 at the latest.
2. The proof holds, so no message. At 14:05 T4 is not done: the developer sends one line (two criteria left, ~15 min) and works on.
3. In that turn the leader applies `COST-34`, rewrites T4's due time and tells the user the new ETA with the reason; T4's verification still runs in full.

## Error flow — missing compliance report
1. Developer reports `DONE T3`; the notes have no `## Rule compliance` rows for `COMPACT`.
2. Leader returns the task with the missing rule IDs (not a fix round); the developer finds `COMPACT-3` failing (two buttons stacked), fixes it, reports again.
3. The verifier marks `COMPACT-2` `fail` (a long name overflows at 360px on the contact sheet) → fix request, ledger entry; after the fix it re-checks → `pass` → task `done`.

## Error flow — interrupted run
1. A usage limit hits while T4 is in fix round 1. Leader writes `$TEAM_WS/gaps.md`; the board shows T4 `fix`, Rounds 1.
2. User: "continue". Phase 0 sees unfinished tasks and no `resume:` note, reads the last progress lines of `04_dev_T4.md` (it has no `## Hand-over`), reads `gates.md` **Fix rounds**, briefs a fresh developer "continue T4 from these notes"; the round cap stays at 3 with 2 rounds left.

## Error flow — verification blocked
1. The verifier returns `BLOCKED T2`: the test database container is down.
2. Leader starts it with the profile's command (or asks the user), then sends the verifier the same request again; T2 is not marked `done` meanwhile.
