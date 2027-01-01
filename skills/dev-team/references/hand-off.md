# Hand-off note and light start

Read §1 when handing off or pausing, and §2 at the start of a session on a board with a `resume:` note. The guard refuses every spawn past the hand-over point (`COST-16`): what a start reads leaves less room for the work.

## 1. The `resume:` note
Open fix rounds finish first, with their agents (past the hand-over point, not one needing a new agent).

One note under the board's `## Notes`, opening with `- HH:MM resume: hand-off on <hostname>` (or `pause on …`), its other lines indented, no blank line and no `|` in it, at most ~6,000 characters. The next leader must be able to act on it without opening another file:
- **Run**: the next step, open questions and what waits on the user, uncommitted work, worktrees and branches that hold work, whether commits are approved, the state of the stack.
- **Each open task**: ID and state; the agent role and model, and what it waits for; the next step; its next brief — the path when it is already written (`$TEAM_WS/qa-artifacts/T{id}/brief-<role>.md`), else its packs and rule IDs, `USER-n`, `D…` and `REQ-n` included.
- **Only in this context**: rulings given to agents, causes already ruled out, why a task waits.
- **Where to look**: file and heading for whatever was left out.

Write it as the last note, then run `$TEAM_BIN/rule-checks.sh board-open $TEAM_WS` and read its output as the next leader would: add the fact or the place for each next step that cannot be done from it.

## 2. Light start
1. **Phase 0 steps**: after a hand-off on this machine, resolve the paths (`team-paths.md` §2), do only `caps`, `upstream`, `plugin` and `stack` (their items in `phase0-identity.md` → **Step details**). After a pause, on another machine, or when newer timeline notes follow the `resume:` note, run Phase 0 as written; items 2–4 still apply.
2. **Read first**: the output of `$TEAM_BIN/rule-checks.sh board-open $TEAM_WS`, then `$TEAM_STATE/user-rules.md`.
3. **Before each step, only its section** (`sed -n` or `grep` on the heading or item number): of `gates.md` the parts its opening line names; `COST-33`–`COST-35` of `leader-budget.md`, its other parts when their step comes (§1 before the first brief and sign-off, `COST-12` at a new small request, `COST-32` at a `DONE`, `COST-14` before a push, `COST-22` at `done`, a merge and the end, `COST-29` before sign-off, `COST-36` at a checkpoint, `COST-40` for the report); of `rule-packs.md` the §2 rows and check lines of the brief's rule IDs; of the plan, spec and UI spec the task's sections. Look up the brief's other inputs too — the profile's commands, ledger warnings, a `grep` of `decisions.md` and `history.md` for the task's area and files; `none` is never written unread. A reference this skill loads on a condition (`hang-up.md`, `plan-phases.md`, `worktrees.md`, `fable.md`, …) is still read when its condition holds.
4. **Leave unread**: any other reference as a whole, finished rows, `02_tasks-log.md`, old notes and verdict files, logs, and the diff or notes that the briefed agent reads itself.
5. **Target**: the first brief within ~30k tokens after this skill loaded.

**When the note is silent or wrong** (it contradicts the board or git, or newer timeline notes follow it), open the place it names, else the `## Hand-over` of that task's notes, else (`none`, missing or out of date) their last progress lines; never fill the gap with a guess. Every gate and check still applies.
