---
name: pause
description: "Pauses the run: records where it stands, snapshots all unfinished work to a pause branch and pushes it, so /ai-dev-team:continue goes on in a later session; `--current` commits it on the branch itself. Typed by the user only."
disable-model-invocation: true
---

# /pause — stop here, go on later from the pause branch

The user typed `/ai-dev-team:pause` (text after it is a note to keep with the pause; a `--current` in it is the
flag below, not part of the note). The work stops now and must be
taken up later by `/ai-dev-team:continue`, maybe on another machine or account. Reply in the user's language.

1. **Stop the work.** Start no new task, spawn or checkpoint. Tell every running agent of this session (`SendMessage`)
   to stop at once and answer with one line: what it finished, what is half done, the next step. Wait at most
   ~2 minutes for those answers, then stop what still runs (`TaskStop` on your own background tasks and agents).
2. **Record where it stands**, when a run is open (`$TEAM_WS`):
   - each interrupted task's notes (`$TEAM_WS/04_dev_T{id}.md`) get the agent's line under `## Paused`;
   - the board keeps the task statuses as they are, and gets one `resume:` note: the next step, open questions,
     the user's note, what is uncommitted and which worktrees hold work;
   - `decisions.md` gets one line: `<time> paused by the user`.
   Without a run, skip this step.
3. **Snapshot and push**: run `$TEAM_BIN/pause.sh save` from the repository (outside a run, `TEAM_BIN` is this
   plugin's `skills/project-profiling/references`). It commits the main checkout and every worktree exactly as they
   are on `ai-dev-team/pause/<branch>/…` branches and pushes them; the branch in use, its index and the files stay
   as they were, so nothing is lost here either. Exit 1: nothing to pause (every checkout clean and pushed). Exit 2
   names files that look like secrets, or git has no user identity: tell the user, change nothing, and pause again
   once they are git-ignored or gone (or the identity is set). Exit 4 (push failed) is reported with the error;
   the snapshot is not kept elsewhere.
   With `--current`, run `$TEAM_BIN/pause.sh save --current` instead: the user chose it, on any branch. Each
   checkout's work becomes one `ai-dev-team pause:` commit on its own branch, pushed there (no force); the files stay
   as they are. All branches go in one atomic push: a rejected one (the branch moved on) leaves everything as it
   was: report it and wait.
4. **Report** in a few lines: the pause branches pushed, the tasks and their state, and how to go on:
   `/ai-dev-team:continue` in a session on this repository (any machine that can fetch it). Then wait.
