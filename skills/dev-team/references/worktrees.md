# Worktrees, merges and branch moves

Read by the leader before the first task that runs in its own git worktree, before merging one back, and before a branch move, an install for the user or a revert while tasks run. The numbered rules named here live in `rule-packs.md` and `resource-budget.md`.

## Contents
1. When a task gets a worktree
2. Preparing a worktree
3. Notes and team files
4. Merge route for shared files
5. Taking the main branch in and merging back
6. Branch moves while tasks run
7. Installs for the user from the reviewed commit
8. Revert

## 1. When a task gets a worktree
Tasks that are not isolated (dev-team Phase 4 **Isolated**) run one after the other, or each in its own worktree:
- Two tasks of one app (frontend or backend) that touch the same module, entity or test directory.
- **Compile unit**: tasks in one package whose tests compile the whole package (Dart / Flutter, Swift, a Kotlin or Gradle module, a Rust crate, TypeScript checked by `tsc`) each get a worktree from the start, even with disjoint files: a half-edited file of one breaks the other's test run.
- **Repository-wide guard**: concurrent tasks whose profile guard reads the whole repository (a workspace-wide format or lint step, a CI script over every package) each get a worktree from the start, even in separate packages, since the guard is never narrowed (`BASE-25`). When they already share the tree, a guard that fails only on another running task's files is written in the board notes as `guard-foreign: <files> — T{n}` and rerun before commit, after that task hands back.
- A worktree isolates only what its own commands read: with `test_isolation: shared-tree` in the profile (tests run against the main tree mounted into a container, or one shared database), concurrent tasks of that side cannot run their tests at the same time whatever their files. The plan orders them by the critical path (the task its clients wait on first); their code-writing steps may still overlap while only the test runs take turns.

## 2. Preparing a worktree
The leader prepares each worktree before its agent starts: created from the main branch's current HEAD and checked with `rule-checks.sh worktree-base` (verdict gate item 27), submodules initialised (`git submodule update --init`), dependencies installed or linked once, the shared build cache or build output set (`COST-37`), free disk checked (`COST-22`). An agent never copies `.git` files or repairs submodules itself. A submodule or sibling checkout the worktree cannot fetch (remote unreachable, private) is linked from the main tree's checkout (`ln -s <main tree>/<path> <worktree>/<path>`, read only); when that is not possible, the tests that need it are written once in the board notes as `env-red: <test files> — <reason>`, every brief of that worktree names them, and no developer reruns or investigates them.

## 3. Notes and team files
**Team files stay off task branches** (verdict gate item 28): a worktree agent writes its notes, review and QA files and capability-index lines only in the main tree's `$TEAM_WS` / `$TEAM_STATE`, by the absolute paths of its brief.
**Worktrees fallback**: when a worktree agent cannot write to `$TEAM_WS` (the write is denied by isolation or the permission system), it writes its task notes at the same relative path inside its worktree (`<worktree>/.ai-dev-team/workspace/04_dev_T{id}.md`), does not retry or work around the denial, and names that path in its hand-off as `notes: worktree copy <path>`. The leader moves them (never copies) into `$TEAM_WS` in one step before the review and qc briefs, which always name the `$TEAM_WS` path.

## 4. Merge route for shared files
Before two worktree tasks of one app start, the board notes name the route for every file all of them would add to — language and string files, generated key files, a contract snapshot, a module-registration file whose lines the setup task did not add: `merge route: strings → each task writes its keys to <its own fragment or list>; <task or the leader> merges them into the shared files at each merge` (dev-team Phase 3 step 3). For a module-registration file the route is: the second merger merges the main branch into its worktree first, a `sonnet` developer resolves only the registration lines there, and the merge into the main branch follows once that is clean (verdict gate item 32). Without a route they do not start together. A merge that still conflicts in such a file is written in the board notes as `merge miss: <file> — <tasks>`, and the route is fixed before the next worktree task starts; two misses in one run go into the Phase 6 report as a planning defect. Shared files every worktree copies (a test helper, a contract snapshot) are made identical before merging so they do not conflict.

## 5. Taking the main branch in and merging back
- **When**: a task branch takes the main branch in per `COST-27`. The leader commits the worktree's state on its branch (`wip` while the task is not done) and runs `git merge <main>` there; a task whose earlier merge was reverted follows verdict gate item 33 first. The merge check of item 29 follows, read as 0 failed (item 34).
- **Conflicts** are resolved only in the worktree, never on the main tree and never by the leader. Conflicts only in generated golden or snapshot images are regenerated once by a `sonnet` developer (`COST-17`), who opens a few diff images to confirm and reports the files like any resolution. Any other conflict goes to that task's developer (a `sonnet` developer when the task's own one is gone), who only edits the conflicted files to remove the markers, reruns the related tests of both sides and the guard, and reports `DONE merge: <resolved files>`. The leader stages those files and commits in that worktree (`git -C <worktree> add -- <files>`, `git commit --no-edit`; `BASE-24`) and checks `git diff --name-only --diff-filter=U` is empty. The task's reviewer re-checks the resolved files only. A developer never copies files from the main tree or another worktree by hand unless the leader names the file.
- **Merging back**: once the task is `done`, the leader commits it on the worktree's branch (named files, as for any task commit) and merges that branch into the main branch with `git merge --no-ff`, one task at a time in the order the board notes give, in a separate call after the worktree merge exited clean and its merge check passed (item 32). A merge into the main branch that still conflicts is aborted (`git merge --abort`) and goes back to the worktree the same way. Right after the merge the leader deletes that worktree's build output (`COST-22`).

## 6. Branch moves while tasks run
A task the user wants on another base branch, or a rebase the user asks for, while other tasks have uncommitted work on the shared tree, is done without touching the tree or the real index: commit with a temporary index (`GIT_INDEX_FILE=<scratch>; git read-tree <base>; git update-index --add <task files>; git commit-tree $(git write-tree) -p <base>`, then `git update-ref refs/heads/<new branch>`), rebase with `git merge-tree --write-tree` + `git commit-tree` per commit and one `git update-ref` of the branch, then `git read-tree HEAD` only when nothing is staged. This plumbing is the leader's alone; agents never touch the index (`BASE-24`). Compare the committed files with the tested ones (`git show <branch>:<file> | cmp - <file>`). Never `stash`, `switch`, `checkout` or `rebase --autostash` while an agent works on the tree; a conflict in the plumbing stops and waits until the tasks are committed.

## 7. Installs for the user from the reviewed commit
An install or local release the user will run (`cargo install`, `npm i -g`, a packaged app, `./install.sh` on the user's machine) is built from the commit that passed review and qc, in a clean checkout (`git worktree add --detach <tmp> <commit>`, removed afterwards), never from the shared working tree while tasks are open there; the message names the commit it was built from.

## 8. Revert
Undoing committed work runs `git revert` of the named commits by the leader (no hand edits), then one reviewer on the revert; any further change goes to a developer as a quick pass, and the developer runs the tests. A reverted task re-opened for a fix round follows verdict gate item 33 before its branch takes the main branch in.
