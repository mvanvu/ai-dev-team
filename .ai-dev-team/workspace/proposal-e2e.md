# Proposal: qc's e2e on one build, total run, manual retest (dropped)

Status: dropped by the user on 29 Dec; nothing built.

Part A, qc and e2e
1. E2E section 4 step 3: burn-in (counts as the final run), flows and sweep use the one build already served for the task or the shared walk (COST-32); the e2e command never builds its own or uses a dev server. The build id is recorded once when built; rebuild only on a runtime change. Red proof exempt. COST-38: the gate build is that mode's build.
2. The Verify qc (light tier) writes and runs the specs in its one pass.
3. resource-budget.md section 1 and 5: `test (e2e, all)` once on the final build, not twice when `test (full)` includes it; the light sign-off runs it instead of the smoke pass when runtime code behind a screen changed. Later fixes: touched specs only, the total again under COST-29's condition.
4. verdict-gate qc: first fix the heading (`###` against `##`), SIGNOFF_PASS and the per-task scope; then `--plan <test plan>` compares live TC ids with result rows and wants a build id. The leader decides from the E2E pack; no self-declared exit.

Part B, .env.test
5. Prepared in Phase 0 or the BASE-55 task before the first qc; committed `.env.test.example` with names only; sandbox keys only, else fake or unverified. `git ls-files` decides: a tracked .env.test keeps no secret, they go in the ignored .env.test.local, and the runner must load it. Fix env-drift (example name) and pause.sh (exempt the example). Worktrees get the file supplied.

Part C, `ai-dev-team e2e start|stop|status`
6. Logic once in tools/team_tool, both launchers dispatch. Newest passed build (batch or total), swapped in only after a pass, `.ai-dev-team/e2e-build/`, ignored, owner-only. Defaults to app_start and test_logins; e2e_start and e2e_stop only when they differ; URL in local.md.
7. Asks before running a new or changed project command (hash per project), refuses without a terminal, http(s) URL only. Own port and data store, else refuses while the team uses the stack; stop ends only what it started.
8. status: build id, commit, runtime changed since, what is faked, and "runs the current source" where the stack cannot be frozen.
9. Shipped tool: version bump, README, .claude/CLAUDE.md, Windows cases.
