---
name: implementation
description: "How the developer implements a task: read plan, UI spec and threat model, TDD red-green-refactor, run the profile's commands, write task notes, apply review feedback, fix bugs reproduce-first. Used by the developer agent. Not for planning or reviewing."
---

# Implementation

Your rules arrive as the brief's rule list (`ai-dev-team:dev-team` → `references/rule-packs.md` §1); this skill is the procedure.

## Before coding
1. Read the task row in `$TEAM_WS/02_tasks.md`, the related plan contract, the UI spec section (tag `ui`) and threat-model requirements (tag `security`).
2. Read the rule list and the `BASE` and `COST` files once; open another pack's reference file only for the section behind a rule this task exercises.
3. Read the code you will touch and its existing tests **by section** (reading budget: `COST-8`): find the heading or symbol with `grep -n` (`grep -n '^#' <file>` lists the headings) and read that range; never a rule file or a long source file whole up front. Match local conventions from the project profile. Check data or pages with the lightest tool (`COST-7`).
4. **Reuse first** (`BASE-16`), with the brief's reuse notes.
5. **Notes from the start** (`BASE-19`): `$TEAM_WS/04_dev_T{id}.md`, a line per case group in a long verification run (`COST-23`). In a worktree, notes and capability-index lines go to the main tree's `$TEAM_WS` / `$TEAM_STATE` by the absolute paths the brief gives, never under the worktree's `.ai-dev-team/`; only when that write is denied, follow the notes fallback of `ai-dev-team:dev-team` → `references/worktrees.md` §3.
6. **Fakes cover the case being fixed and match the real answer**: a fake of another system (CRM, identity, payments) can return the edge case the task handles (a masked field, a 429, a 500, an empty block). A fake adapter of a running API is built from recorded real responses (types, nulls, a decimal sent as a string), and one contract test compares its answer shapes with a recorded real one; before the server exists, from the plan's contract.
7. **Removing things**: `BASE-20`.
8. **Two readings**: a criterion or brief line with two readings that change the code → `BLOCKED` with both and the one you propose; never pick one silently.
9. **Prove first**: test the brief's `Prove first:` unknown before anything else, with the smallest check that decides it (a probe, one red test, one real call), result in the notes. It holds → go on without a message. It fails → `SendMessage` the leader the evidence and the way you propose, and until the answer go on only with parts that do not depend on it; none left → `BLOCKED`.

**Taking over** a task (a hand-over, a resume, a fix round given to a new agent): read the notes' `## Hand-over` first, then only the headings and line ranges the brief names (none named: `## Failure cases`, `## Rule compliance`, `## Proof results`); after a pause also `## Paused`; for a fix round also `## New states` and the brief's findings. A `## Paused` line, progress line or round newer than `## Hand-over` counts over it.
- **The task's own change**, part of which may be committed: with a task base in the brief, `$TEAM_BIN/rule-checks.sh task-diff T{id} --stat -- <task files>` (commits and new files included). With `committed per task`, or when `task-diff` finds no base: `git diff --stat <the commit before the task's first, which the brief names> -- <task files>`, in a worktree from `$(git merge-base <main> HEAD)` instead, unless the brief names a `<merge commit>^1`, and `git status --short -- <task files>` for new files. Plain `git diff` misses what is committed; without `-- <task files>` a shared tree shows parallel tasks' files too.
- Then read that diff for the files you will touch. Open older notes only where `## Hand-over` is missing, `none`, out of date or silent, or the tree contradicts it.

Work in few turns (`COST-8`).

## Failure cases first (`COST-31`)
Before the first line of code, write `## Failure cases` in the notes: every case below that applies to what the task builds, plus each item of the brief's `Failure cases:` line, one line each: `test <file>::<name>` or `n-a: <why it cannot happen here>`. Write those tests in the red phase with the acceptance tests.
- **Client screen or state**: the app goes to the background and back (a held or pending write survives; stale data reloads); a call or notifier after the screen is disposed; network lost and back (reload; queued writes sent once); answers out of order (an older answer never replaces a newer one, and the time shown belongs to the data shown); sign-out then sign-in as another user (no data, held write, cache, toast or notice of the first reaches the second); a double tap or repeated submit (one write); queues and lists that grow are capped.
- **Server or API**: ownership checked on every path that reads or changes a record by ID (each entry path and flag, `BASE-23`); an error inside an auth, session or permission check denies (fail closed); size limits on input and on answers read from other systems; a time limit on every outward call and job.
- **Files and shared data**: another writer between the check and the write (no lost or overwritten write); a crash halfway (temp file and rename, never a half-written file).

## TDD loop
1. **Red**: write a test for the first acceptance behaviour and for each `## Failure cases` line marked `test`; confirm each fails for the right reason (`BASE-3`).
2. **Green**: the minimal code to pass (`BASE-56`).
3. **Refactor** while green. A test added after its code is made red by a temporary mutation, undone from a copy (`BASE-51`), within the cap of `COST-23`.
4. When the done-criteria are covered, run once: the profile's `test (related)` on the files you changed (`COST-10`, `COST-26`), the mapped guard tests, the `guard` command exactly as written (`BASE-25`), lint / type-check, and the build if the task changes built output. That run is the task's evidence.
5. Never the whole suite, the whole e2e target or every guard suite per task unless the leader asks or the change touches shared infrastructure (`COST-26`, `COST-11`); e2e runs `test (e2e, one spec)` on the specs the task adds or changes.
6. A test you did not touch, for code you did not change, fails: rerun that file once; still failing → `not mine: <file> — <first error line>` in the notes and the report (`COST-26`); never edit other tasks' files to make it pass.
7. On a task that touches many files, build or type-check through `$TEAM_BIN/run-heavy.sh` after each logical step. A hand-over with a tree not compiled since the last edit writes `unverified: tree not compiled since <step>` above the `## Rule compliance` table; its `pass` rows count as unverified until the next agent builds.
8. **Batch build mode** (profile `build_mode: batch`, `COST-38`): red and green runs wait for the batch gate: write tests and code, run only the profile's `check` through `$TEAM_BIN/run-heavy.sh`, and list every test you added with what it proves under `## Tests for the gate` in the notes; the gate's failures come back as your fix round. Compiled stacks: `COST-37`, `COST-39`.

Where a test is impractical (pure styling, config), state why in the notes and verify another way (build, screenshot, manual command).

## Running commands
- Heavy commands run through the profile's wrapped commands (`$TEAM_BIN/run-heavy.sh <cmd>`); a single test file and small related runs directly (`COST-1`, `ai-dev-team:dev-team` → `references/resource-budget.md` §2). Related runs name test files, never whole test directories.
- Paste the trimmed output of the final test/lint/build runs into the notes; the verifier relies on it (`COST-16`).

## While coding
- A wrong contract → `BLOCKED` with the reason (`BASE-2`). Security defaults (`BASE-9`) include output encoding.
- Data access: the number of queries (and client requests) must not grow with the number of rows (pack `QUERY`, `ai-dev-team:code-review-checklist` → `references/query-performance.md`).
- UI: use design tokens and existing components; implement every state in the UI spec; meet the accessibility checklist.
- Git: never stage or commit; a resolved conflict is reported `DONE merge: <files>` (`BASE-24`); a denied step is reported, never routed around (`BASE-34`).

## Bug fixes
1. Reproduce with a failing test (or exact command) first; a defect seen on the running app is also replayed there (`BASE-37`).
2. Find the root cause: trace data backward from the symptom; do not patch the symptom.
3. Fix, confirm the test passes, run the related set for regressions.
4. For hard bugs, use the `superpowers:systematic-debugging` skill when it is installed in this session.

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
`## Hand-over`, written when the task passes to another agent (`COST-16`), is replaced each time, never appended to, stays under ~60 lines, and is set to `none` before `DONE` (what still holds of its decisions and ruled-out causes moves to the lines above it); before `SPLIT` it is written for the parts left. The steps of a part left by a `SPLIT` or `HANDOVER` stay until that part is briefed. It holds: the time (`date`) and the round; done; left, the next step first, each step with its `file:line`; what fails; causes ruled out; decisions; whether the tree compiles (TDD loop item 7); the headings of the project rules that apply.
`## Failure cases` and `## Self-review`: `COST-31`. `## Mutations`: `COST-23`. `## Proof results` (`n-a: no proof scripts` when the task has none): `COST-23`, checked from the task's tree with `$TEAM_BIN/rule-checks.sh proof-table <absolute notes path>`. `## Rule compliance`: the table and `n-a:` lines of `ai-dev-team:dev-team` → `references/rule-packs.md` §6, checked with `$TEAM_BIN/rule-checks.sh notes-table <notes> <expected IDs>` until it prints `ok` before `DONE`.

## Applying feedback
Fix each listed finding; reply per finding `fixed` / `disagree: <reason>`; update the `## Rule compliance` rows the fix touches; rerun only the related tests of the files changed in this round (and rebuild once if built output changed); report `DONE T{id}` again.
A fix that adds a state, thread, background job, branch or cached value (a progress mode, a worker, a preview kept for later, a retry path) lists it under `## New states (round n)` in the notes, with how each of these behaves there — quit, cancel / `Esc`, an error halfway, the input changing, a second request, a concurrent writer, a call that never returns (a hung network file system, a FIFO or device in place of a file) — and one test per case that can lose or corrupt data or leave the app stuck.
