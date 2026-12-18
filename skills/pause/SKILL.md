---
name: pause
description: "Pauses the run here, locally: agents stop and the board records where each task stands; `--commit` also commits the unfinished work on the branches in use, `--push` commits and pushes them. /ai-dev-team:continue goes on from there. Typed by the user only."
disable-model-invocation: true
---

# /pause — stop here, go on later

The user typed `/ai-dev-team:pause` (text after it is a note to keep with the pause; `--commit` or `--push` in it is
the flag below, not part of the note). The work stops now and `/ai-dev-team:continue` takes it up later. Reply in the
user's language.

1. **Stop the work.** Start no new task, spawn or checkpoint. Tell every running agent of this session (`SendMessage`)
   to stop at once and answer with one line: what it finished, what is half done, the next step. Wait at most
   ~2 minutes for those answers, then stop what still runs (`TaskStop` on your own background tasks and agents).
2. **Record where it stands**, when a run is open (`$TEAM_WS`):
   - each interrupted task's notes (`$TEAM_WS/04_dev_T{id}.md`) get the agent's line under `## Paused`;
   - the board keeps the task statuses as they are, and gets one `resume:` note: the next step, open questions,
     the user's note, what is uncommitted and which worktrees hold work;
   - `decisions.md` gets one line: `<time> paused by the user`.
   Without a run, skip this step.
3. **Git, only as the flag says** (`TEAM_BIN` outside a run is this plugin's `skills/project-profiling/references`):
   - no flag: nothing in git changes; the work stays in the checkouts as it is.
   - `--commit`: run `$TEAM_BIN/pause.sh commit` from the repository: each checkout with uncommitted work (worktrees
     included) gets one `ai-dev-team pause:` commit on its own branch; nothing is pushed.
   - `--push`: run `$TEAM_BIN/pause.sh push`: the same commits, then the current branch is pushed (no force; worktree
     branches stay local; a rejected push commits nothing: report it and wait).
   Pre-run changes the board lists go into the pause commit too; the report names them.
   Exit 1: nothing to commit (or push). Exit 2 names files that look like secrets, or git has no user identity (or no
   remote for `--push`): tell the user and change nothing. Exit 4 is reported with the error.
4. **Report** in a few lines: the tasks and their state, what was committed or pushed (after a push: whether the branch's last CI
   was red before it, from `gh run list --branch <b> --limit 1`, and that the new run is not watched, `COST-14`), and that
   `/ai-dev-team:continue` goes on from here. Then wait.
