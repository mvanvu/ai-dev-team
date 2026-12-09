---
name: implementation
description: "How the developer implements a task: read plan, UI spec and threat model, TDD red-green-refactor, run the profile's commands, write task notes, apply review feedback, fix bugs reproduce-first. Used by the developer agent. Not for planning or reviewing."
---

# Implementation

Your rules arrive as the brief's rule list (`BASE`, `COST`, the task's packs — index in `ai-dev-team:dev-team` → `references/rule-packs.md` §2). This skill is the procedure; the rule IDs below point to the checks you report on.

## Before coding
1. Read the task row in `$TEAM_WS/02_tasks.md`, the related plan contract, the UI spec section (tag `ui`) and threat-model requirements (tag `security`).
2. Read the rule list. Open a pack's reference file only for the section behind a rule this task exercises.
3. Read the code you will touch and its existing tests. Match local conventions from the project profile. Check data or pages with the lightest tool (`COST-7`).
4. **Reuse first** (`BASE-16`): `$TEAM_STATE/capabilities.md`, the brief's reuse notes, then a bounded search by name; record what you looked for in the notes' `## Reuse` table and add what you build that others can reuse to `capabilities.md`.
5. **Notes from the start** (`BASE-19`): create `$TEAM_WS/04_dev_T{id}.md` before the first change and add a progress line after each step (and per case group in a long verification run, `COST-23`). In a worktree, notes and capability-index lines go to the main tree's `$TEAM_WS` / `$TEAM_STATE` by the absolute paths the brief gives, never under the worktree's `.ai-dev-team/` (`ai-dev-team:dev-team` → `references/worktrees.md`, **Team files stay off task branches**); only when that write is denied, follow its notes fallback (notes at the same path in the worktree, `notes: worktree copy <path>` in the hand-off).
6. **Fakes cover the case being fixed**: a fake of another system (CRM, identity, payments) must be able to return the edge case the task handles (a masked field, a 429, a 500, an empty block); add that mode to the fake rather than leaving the case to manual testing.
7. **Removing things**: search every reference first, dynamically built names included (`BASE-20`).

Work in few turns (`COST-8`).

## TDD loop
1. **Red**: write a test for the first acceptance behavior; run it; confirm it fails for the right reason (`BASE-3`).
2. **Green**: write the minimal code to pass.
3. **Refactor**: clean up while green.
   A test added after its code is made red by a temporary mutation, undone from a copy (`BASE-51`).
4. Repeat until the task's done-criteria are covered, then run once: the profile's `test (related)` command on the files you changed (`COST-10`, `COST-26`), the mapped guard tests, the profile's `guard` command exactly as written (`BASE-25`), lint / type-check, and the build if the task changes built output. That run is the task's evidence.
5. Never the whole suite, the whole e2e target or every guard suite per task unless the leader asks or the change touches shared infrastructure (`COST-26`, `COST-11`); e2e runs the profile's `test (e2e, one spec)` on the specs the task adds or changes.
6. A test you did not touch, for code you did not change, fails: rerun that single file once; still failing → `not mine: <file> — <first error line>` in the notes and the report (`COST-26`); never edit other tasks' files to make it pass.
7. On a task that touches many files (a rename, an API change across modules), build or type-check through `$TEAM_BIN/run-heavy.sh` after each logical step, not only at the end. A hand-over (context limit, replacement) with a tree that was not compiled since the last edit writes `unverified: tree not compiled since <step>` above the `## Rule compliance` table, and its `pass` rows count as unverified until the next agent builds.
8. **Batch build mode** (profile `build_mode: batch`, `COST-38`): red and green runs wait for the batch gate — write the tests and the code, run only the profile's `check` command through `$TEAM_BIN/run-heavy.sh`, and list every test you added with what it proves under `## Tests for the gate` in the notes; the gate's failures come back as your fix round. Compiled stacks: `COST-37`, `COST-39`.

Where a test is impractical (pure styling, config), state why in the task notes and verify another way (build, screenshot, manual command).

## Running commands
- Heavy commands (related runs over more than ~5 test files, builds, e2e, native builds, whole-project type-check) run through the profile's wrapped commands — `$TEAM_BIN/run-heavy.sh <cmd>`; the red/green loop on a single test file and small related runs run directly (`COST-1`, `ai-dev-team:dev-team` → `references/resource-budget.md` §2). Related runs name test files, never whole test directories.
- Long commands, waiting and stopping: `BASE-14`, `BASE-15`, `COST-3`, `COST-5`. Installs: `BASE-17`. Names: `BASE-22`. Secrets in output: `BASE-21`. Every entry path: `BASE-23`.
- Paste the trimmed output of the final test/lint/build runs into the task notes — reviewers rely on it instead of rerunning them (`COST-16`).

## While coding
- Scope, contracts, comments, commits, security defaults: `BASE-1`, `BASE-2`, `BASE-6`, `BASE-7`, `BASE-9` (plus output encoding). A wrong contract → `BLOCKED` with the reason.
- Data access: the number of queries (and client requests) must not grow with the number of rows — `ai-dev-team:code-review-checklist` → `references/query-performance.md` (pack `QUERY`).
- UI: use design tokens and existing components; implement every state in the UI spec; meet the accessibility checklist.
- Git: never stage or commit; a resolved conflict is reported `DONE merge: <files>` (`BASE-24`); a denied step is reported, never routed around (`BASE-34`).

## Bug fixes
1. Reproduce with a failing test (or exact command) first; a defect seen on the running app is also replayed there (`BASE-37`).
2. Find the root cause — trace data backward from the symptom; do not patch the symptom.
3. Fix, confirm the test passes, run the related set for regressions. Formatters only on your own files (`BASE-38`).
4. For hard bugs, use the `superpowers:systematic-debugging` skill when it is installed in this session; otherwise keep to steps 1–3.

## Task notes: `$TEAM_WS/04_dev_T{id}.md`
```markdown
# T{id} <title>
- Files changed:
- Tests added:
- Commands run + result (trimmed output):
- Deviations from the plan (with reason):
- Out-of-scope issues noticed:

## Reuse
| Needed | Looked in | Result |
|---|---|---|
| e.g. error card with retry | capabilities.md, `grep -rn ErrorState src` | reused `src/ui/ErrorState.tsx` |

## Self-review
## Rule compliance
```
`## Self-review`: `COST-31`. `## Rule compliance`: the table and `n-a:` lines of `ai-dev-team:dev-team` → `references/rule-packs.md` §6, checked with `$TEAM_BIN/rule-checks.sh notes-table <notes> <expected IDs>` until it prints `ok` before `DONE`.

## Applying feedback
Fix each listed finding; reply per finding `fixed` / `disagree: <reason>`; update the `## Rule compliance` rows the fix touches; rerun only the related tests of the files changed in this round (and rebuild once if built output changed); report `DONE T{id}` again.
A fix that adds a state, thread, background job, branch or cached value (a progress mode, a worker, a preview kept for later, a retry path) lists it under `## New states (round n)` in the notes, with how each of these behaves there — quit, cancel / `Esc`, an error halfway, the input changing, a second request, a concurrent writer, a call that never returns (a hung network file system, a FIFO or device in place of a file) — and one test per case that can lose or corrupt data or leave the app stuck.
