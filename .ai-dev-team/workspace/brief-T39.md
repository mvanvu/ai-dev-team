# T39 — rule text: kit split from the start, wide runs once, finished rows never held
Repository /home/rainy/DEV/ai-dev-team (the plugin itself). Conventions: .claude/CLAUDE.md, "Working on the plugin": generic wording, no project names, compact, rewrite rules in place under their ID, no duplicates. No commit, no version bump. The user wants this fast: small diff, no extras.

Seen in a real run (UI restyle, 10 rows, 7 h 40 min for the first two): the component kit was built as one task and split only after nearly 3 hours; seven rows waited for the whole kit; the leader repeated runs of whole test directories while the CPU was 94 to 99 % busy, and three parts were cut by the 30 minute limit; one finished half waited 43 minutes for its sibling before its review.

Requirements
- REQ-1 skills/technical-design/SKILL.md step 6: the "component family or rebuilt bundle are one task" sentence contradicts the foundation-task bullet below it ("split it by what the dependants need"). Foundation tasks several later tasks wait on are exempt from the merge rule and split by file group at plan time, tokens and shared styles first. Step 6n names kit tasks too. `Depends` cells name the kit rows whose parts the screen renders, not the whole kit.
- REQ-2 skills/dev-team/SKILL.md, "Kit and shell tasks": a screen task waits for the kit tasks that it renders, and starts when those are `done`. Never on an unreviewed kit part. App shell, theme and tokens still concern every screen.
- REQ-3 skills/dev-team/SKILL.md Phase 4 step 2: a row that passed its DONE gate gets its verifiers in the same turn and is never held for a sibling row; after the join only the joining diff is checked. Rows that share a costly build (COST-32, COST-38) keep one qc walk. A reason to wait is the board note `- HH:MM T{id} review waits: <reason>` (T40 builds the guard check that reads exactly this form).
- REQ-4 skills/dev-team/references/resource-budget.md section 1 gets a leader row (and COST-26 if it needs a word): related tests only between rows; a wide run once per group of rows on the joined commit, in consecutive parts that each stay under AI_DEV_TEAM_TIMEOUT, not repeated for the same code. It must agree with item 29 of skills/dev-team/references/worktrees.md (merge check, "or once on the integration branch"); point to it, do not restate it.
Files: those named above, and skills/dev-team/references/test-scenarios.md only if a flow there contradicts the change. Not yours: tools/**, .claude/CLAUDE.md, leader-budget.md (T40 edits them now).
Size budgets: SKILL.md 51,998 of 52,000 bytes, resource-budget.md 27,987 of 28,000. Shorten in the same place, never lose a rule, never raise a budget.

Checks: `python3 tools/check_plugin`, `claude plugin validate .`.
Notes: .ai-dev-team/workspace/04_dev_T39.md, short. Report under 15 lines: files, REQ-1 to REQ-4 with evidence, any sentence removed to make room, DONE T39 or BLOCKED T39.
