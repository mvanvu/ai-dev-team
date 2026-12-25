---
name: implementation
description: "How the developer implements a task: read plan, UI spec and threat model, TDD red-green-refactor, run the profile's commands, write task notes, apply review feedback, fix bugs reproduce-first. Used by the developer agent. Not for planning or reviewing."
---

# Implementation

Your rules arrive as the brief's rule list (`BASE`, `COST`, the task's packs — index in `ai-dev-team:dev-team` → `references/rule-packs.md` §2). This skill is the procedure; the rule IDs below point to the checks you report on.

## Before coding
1. Read the task row in `$TEAM_WS/02_tasks.md`, the related plan contract, the UI spec section (tag `ui`) and threat-model requirements (tag `security`).
2. Read the rule list. Open a pack's reference file only for the section behind a rule this task exercises.
3. Read the code you will touch and its existing tests **by section**: in a project rule file, a file the brief names, older notes or a long source file, find the heading or symbol with `grep -n` (`grep -n '^#' <file>` lists the headings) and read that section or range; never a rule file or a long source file whole up front. Match local conventions from the project profile. Check data or pages with the lightest tool (`COST-7`).
4. **Reuse first** (`BASE-16`): `$TEAM_STATE/capabilities.md`, the brief's reuse notes, then a bounded search by name; record what you looked for in the notes' `## Reuse` table and add what you build that others can reuse to `capabilities.md`.
5. **Notes from the start** (`BASE-19`): create `$TEAM_WS/04_dev_T{id}.md` before the first change and add a progress line after each step (and per case group in a long verification run, `COST-23`). In a worktree, notes and capability-index lines go to the main tree's `$TEAM_WS` / `$TEAM_STATE` by the absolute paths the brief gives, never under the worktree's `.ai-dev-team/` (`ai-dev-team:dev-team` → `references/worktrees.md`, **Team files stay off task branches**); only when that write is denied, follow its notes fallback (notes at the same path in the worktree, `notes: worktree copy <path>` in the hand-off).
6. **Fakes cover the case being fixed and match the real answer**: a fake of another system (CRM, identity, payments) must be able to return the edge case the task handles (a masked field, a 429, a 500, an empty block); add that mode to the fake rather than leaving the case to manual testing. A fake adapter of an API that already runs is built from recorded real responses (types, nulls, a decimal sent as a string), and one contract test compares the fake's answer shapes with a recorded real one; before the server exists, from the plan's contract.
7. **Removing things**: search every reference first, dynamically built names included (`BASE-20`).
8. **Two readings**: a criterion or brief line that can be read two ways which change the code → `BLOCKED` with both readings and the one you propose; never pick one silently.
9. **Prove first**: the brief's `Prove first:` unknown is tested before anything else is built, with the smallest check that decides it (a probe, one red test, one real call), its result in the notes. It holds → go on without a message. It fails → `SendMessage` the leader the evidence and the way you propose, and until the answer go on only with parts that do not depend on it; none left → `BLOCKED`.

**Taking over** a task (a hand-over, a resume, a fix round given to a new agent): read the notes' `## Hand-over`, `## Failure cases`, `## Rule compliance` and `## Proof results`; after a pause also `## Paused`; for a fix round also `## New states` and the brief's findings. `## Hand-over` is out of date once a `## Paused` line, a progress line or a round is newer than its time: the newer one counts.
- **The task's own change**, part of which may be committed already: with a task base in the brief, `$TEAM_BIN/rule-checks.sh task-diff T{id} --stat -- <task files>` (from the task's start to the tree now, commits and new files included). With `committed per task`, or when `task-diff` finds no base: `git diff --stat <the commit before the task's first, which the brief names> -- <task files>`, in a worktree from `$(git merge-base <main> HEAD)` instead, unless the brief names a `<merge commit>^1`, and `git status --short -- <task files>` for new files. Plain `git diff` misses what is committed; without `-- <task files>` a shared tree shows parallel tasks' files too.
- Then read that diff for the files you will touch. Open older notes only where `## Hand-over` is missing, `none`, out of date or silent, or the tree contradicts it.

Work in few turns (`COST-8`).

## Failure cases first (`COST-31`)
Before the first line of code, write `## Failure cases` in the notes: every case below that applies to what the task builds, plus each item of the brief's `Failure cases:` line, one line each — `test <file>::<name>` or `n-a: <why it cannot happen here>`. Write those tests in the red phase with the acceptance tests; most fix rounds come from these cases, found by review after qc passed.
- **Client screen or state**: the app goes to the background and back (a held or pending write survives; the screen reloads data that went stale); a call or notifier after the screen is disposed; network lost and back (reload; queued writes sent once); answers out of order (an older answer never replaces a newer one, and the time shown belongs to the data shown); sign-out then sign-in as another user (no data, held write, cache, toast or notice of the first user reaches the second); a double tap or repeated submit (one write); queues and lists that grow (toasts, retries, pending items) are capped.
- **Server or API**: ownership checked on every path that reads or changes a record by ID (each entry path and flag, `BASE-23`); an error inside an auth, session or permission check denies (fail closed); size limits on input and on answers read from other systems; a time limit on every outward call and job.
- **Files and shared data**: another writer between the check and the write (no lost or overwritten write); a crash halfway (temp file and rename, never a half-written file).

## TDD loop
1. **Red**: write a test for the first acceptance behavior and for each `## Failure cases` line marked `test`; run them; confirm each fails for the right reason (`BASE-3`).
2. **Green**: write the minimal code to pass — nothing the brief does not ask for (`BASE-56`).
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

## Hand-over
## Failure cases
## Self-review
## Proof results
## Rule compliance
```
`## Hand-over`, written when the task passes to another agent (`COST-16`), is replaced each time, never appended to, and set to `none` before `DONE` (what still holds of its decisions and ruled-out causes moves to the lines above it): the time (`date`) and the round; done; left, the next step first, with files and symbols; what fails; causes ruled out; decisions; whether the tree compiles (TDD loop item 7); the headings of the project rules that apply.
`## Failure cases` and `## Self-review`: `COST-31`. `## Proof results` (`n-a: no proof scripts` when the task has none): `COST-23`, checked from the task's tree with `$TEAM_BIN/rule-checks.sh proof-table <absolute notes path>`. `## Rule compliance`: the table and `n-a:` lines of `ai-dev-team:dev-team` → `references/rule-packs.md` §6, checked with `$TEAM_BIN/rule-checks.sh notes-table <notes> <expected IDs>` until it prints `ok` before `DONE`.

## Applying feedback
Fix each listed finding; reply per finding `fixed` / `disagree: <reason>`; update the `## Rule compliance` rows the fix touches; rerun only the related tests of the files changed in this round (and rebuild once if built output changed); report `DONE T{id}` again.
A fix that adds a state, thread, background job, branch or cached value (a progress mode, a worker, a preview kept for later, a retry path) lists it under `## New states (round n)` in the notes, with how each of these behaves there — quit, cancel / `Esc`, an error halfway, the input changing, a second request, a concurrent writer, a call that never returns (a hung network file system, a FIFO or device in place of a file) — and one test per case that can lose or corrupt data or leave the app stuck.
