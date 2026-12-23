# Hand-off note and light start

Read by the leader that hands off or pauses (§1) and by a session that starts on a board with a `resume:` note (§2). New tasks stop at ~250k tokens, so everything a start reads is taken from the run's work.

## 1. The `resume:` note (outgoing leader)
One note under the board's `## Notes`: it opens with `- resume:`, its other lines are indented under it, none holds a `|`; at most ~6,000 characters. The next leader must be able to act on it without opening another file:
- **Run**: the next step, open questions and what waits on the user, uncommitted work, worktrees and branches that hold work, whether commits are approved, the state of the stack.
- **Each open task**, one entry: ID and state; the agent role and model, and what it waits for; the next step; its next brief — the path when the leader already wrote it (`$TEAM_WS/qa-artifacts/T{id}/brief-<role>.md`), else the packs and rule IDs it needs, `USER-n`, `D…` and `REQ-n` included.
- **Only in this context**: rulings given to agents, causes already ruled out, why a task waits.
- **Where to look**: file and heading for whatever was left out (`04_dev_T4.md` → `## Paused`, the verdict's round heading).

Then run `$TEAM_BIN/rule-checks.sh compact-board $TEAM_WS`, which moves older `resume:` notes to the log, and read the note once as the next leader: a next step that cannot be done from it lacks a fact or a place.

## 2. Light start (new leader)
1. Resolve the paths and size the caps (Phase 0 step 1, `## Resource budget`), then run the Phase 0 items that step 5 or step 7 leaves to a resume.
2. Read these three, nothing else yet:
   - the board's standing notes: `awk '/^## /{n=($0=="## Notes")} /^[^ \t]/{p=($0 ~ /^- ([0-9:]+ )?(resume|eta|phase0|presence|hand-off|parallel|known-red|pre-run changes|archive|waiting on user|held for|Needs your decision)/)} n&&p' $TEAM_WS/02_tasks.md`;
   - the open rows and table headers: `grep '^|' $TEAM_WS/02_tasks.md | grep -vE '\| *(done|cancelled|dropped|merged)( \([^)]*\))? *\|'`;
   - `$TEAM_STATE/user-rules.md`.
3. Before each step, read only the section it needs, with `sed -n` or `grep` on its heading or item number: `team-paths.md` §2 to resolve the paths; `COST-33`–`COST-35` before the first brief; the parts of `gates.md` its opening line names; of `rule-packs.md` the §2 rows and the check lines of the rule IDs in the brief, §6 or §7 only to answer a question about a report's format; of the plan, spec and UI spec the sections of the task being briefed.
4. Leave unread: a whole reference file, finished rows, `02_tasks-log.md`, old notes and QC reports, logs, and a diff or notes file that the agent being briefed reads itself.
5. **Target**: the first brief goes out within ~30k tokens after this skill loaded, and no output is longer than ~8,000 characters.

**Risk: a fact the note left out.** When the note is silent on the next step, or contradicts the board or git, open the place it names, else the last section of that task's notes and a `grep` of `decisions.md` for its ID; never fill the gap with a guess. No `resume:` note, or timeline notes newer than it (a run cut short): for each open task read the last section of its notes first. The light start shortens reading only: every gate and check still applies.
