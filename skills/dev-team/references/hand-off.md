# Hand-off note and light start

Leader: §1 when handing off or pausing, §2 at the start of a session on a board with a `resume:` note (what a start reads leaves less room for the work). An agent that takes over a task: §3.

## 1. The `resume:` note
- Open fix rounds finish first, with their agents (past the hand-over point, not one needing a new agent). Hand off at the first turn end with no agent running: board updated, work committed where allowed, the note below written.
- A Workflow run can be resumed (`resumeFromRunId`) only in this session, also past the hand-over point.
- The launcher starts the fresh session when the last message opens with `🔄`, hang-up mode too. Otherwise the user types `/clear`, then `/ai-dev-team:on continue`; an away user is not asked: compaction follows, then dev-team Phase 0 step 6. The new session keeps the `phase0:` line.

One note under the board's `## Notes`, opening with `- HH:MM resume: hand-off on <hostname>` (or `pause on …`), its other lines indented, no blank line and no `|` in it, at most ~6,000 characters. The next leader must be able to act on it without opening another file:
- **Run**: the next step, open questions and what waits on the user, uncommitted work, worktrees and branches that hold work, whether commits are approved, the state of the stack.
- **Each open task**: ID and state; the agent role and model, and what it waits for; the next step; its next brief — the path when it is already written (`$TEAM_WS/qa-artifacts/T{id}/brief-<role>.md`), else its packs and rule IDs, `USER-n`, `D…` and `REQ-n` included.
- **Only in this context**: rulings given to agents, causes already ruled out, why a task waits.
- **Where to look**: file and heading for whatever was left out.

Write it as the last note, then run `$TEAM_BIN/rule-checks.sh board-open $TEAM_WS` and read its output as the next leader would: add the fact or the place for each next step that cannot be done from it.

## 2. Light start
1. **One call**: `$TEAM_BIN/rule-checks.sh light-start <repo>` (`TEAM_BIN`: `team-paths.md` §2) prints the export line of the paths, caps, upstream, plugin version, open rows, the newest `resume:` note, the user rules, the next step and, on a light start, `read before the first brief:` (the commands of item 3 and the brief files of the open rows). Make no other call for these; if it fails, resolve the paths (`team-paths.md` §2), run `board-open $TEAM_WS`, read `user-rules.md` and do the `caps`, `upstream` and `plugin` items by hand. A line that asks for an action (behind the upstream, a plugin update): that item of `phase0-identity.md` → **Step details**. The `stack` item there still runs, in the background.
2. **Phase 0 in full**, as written in `phase0-identity.md`, runs after a pause, on another machine, or when newer timeline notes follow the `resume:` note; the open board and `user-rules.md` are still read (item 1), and items 3–5 apply. Each unfinished task gets its agent as **Steps** 5 there says.
3. **Before each step, only its section** (`sed -n` or `grep` on the heading or item number; before the first brief, run the printed commands instead of opening those files): of `gates.md` the parts its opening line names; `COST-35` and §1 of `leader-budget.md`, its other parts when their step comes (§1 again before sign-off, `COST-33` before the first checkpoint is armed, `COST-34` at a checkpoint, `COST-12` at a new small request, `COST-32` at a `DONE`, `COST-14` before a push, `COST-22` at `done`, a merge and the end, `COST-29` before sign-off, `COST-36` at a checkpoint, `COST-40` for the report); of `rule-packs.md` the §2 rows and check lines of the brief's rule IDs; of `routing.md` the parts a resume reads (dev-team **Routing by request type**); of the plan, spec and UI spec the task's sections. Look up the brief's other inputs too — the profile's commands, ledger warnings, a `grep` of `decisions.md` and `history.md` for the task's area and files; `none` is never written unread. A reference this skill loads on a condition (`hang-up.md`, `plan-phases.md`, `worktrees.md`, `fable.md`, …) is still read when its condition holds.
4. **Leave unread**: any other reference as a whole, finished rows, `02_tasks-log.md`, old notes and verdict files, logs, and the diff or notes that the briefed agent reads itself.
5. **Target**: the first brief within ~30k tokens after this skill loaded.

**When the note is silent or wrong** (it contradicts the board or git, or newer timeline notes follow it), open the place it names, else the `## Hand-over` of that task's notes, else (`none`, missing or out of date) their last progress lines; never fill the gap with a guess. Every gate and check still applies.

## 3. Taking over a task (developer, verifier)
For a hand-over, a resume, a fix round given to a new agent: read the notes' `## Hand-over` first, then only the headings and line ranges the brief names (none named: `## Failure cases`, `## Rule compliance`, `## Proof results`); after a pause also `## Paused`; for a fix round also `## New states` and the brief's findings. A `## Paused` line, progress line or round newer than `## Hand-over` counts over it.
- **The task's own change**, part of which may be committed: with a task base in the brief, `$TEAM_BIN/rule-checks.sh task-diff T{id} --stat -- <task files>` (commits and new files included). With `committed per task`, or when `task-diff` finds no base: `git diff --stat <the commit before the task's first, which the brief names> -- <task files>`, in a worktree from `$(git merge-base <main> HEAD)` instead, unless the brief names a `<merge commit>^1`, and `git status --short -- <task files>` for new files. Plain `git diff` misses what is committed; without `-- <task files>` a shared tree shows parallel tasks' files too.
- Then read that diff for the files you will touch. Open older notes only where `## Hand-over` is missing, `none`, out of date or silent, or the tree contradicts it.
