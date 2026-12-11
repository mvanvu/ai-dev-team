---
name: continue
description: "Continues a paused run: fetches the pause branch (or the branch a --current pause committed to), puts the unfinished work back and leads the team on from the board. Typed by the user only."
disable-model-invocation: true
---

# /continue — take up the work a /ai-dev-team:pause left

The user typed `/ai-dev-team:continue`. Like `/ai-dev-team:on`, it turns the team on in this session (the leader guard
records it). Reply in the user's language.

1. **Bring the branch up to date** first, as the dev-team Phase 0 resume step does (`git fetch`, `git pull --ff-only`
   when only behind; diverged or with local changes → tell the user and wait).
2. **Restore the paused work**: run `$TEAM_BIN/pause.sh restore` from the repository (`TEAM_BIN` is this plugin's
   `skills/project-profiling/references`). It fetches `ai-dev-team/pause/<branch>/…` and puts the work back as
   uncommitted changes on the current branch, and each paused worktree back at its path on its branch.
   - exit 1: no pause branch; a pause taken with `--current` came in with step 1's pull as an `ai-dev-team pause:`
     commit on the branch (and on the worktree branches the board's `resume:` note names: add those worktrees back
     with `git worktree add <path> <branch>`), so go on with step 3; with neither, say so and go on as a plain resume;
   - exit 2: the checkout has changes of its own; show `git status --short` and ask the user what to do;
   - exit 3: the branch moved on and the paused work conflicts, or the pause is not in this branch's history; list
     the files and wait for the user (a conflict is resolved by a developer once the run goes on).
3. **Lead the run on**: load `ai-dev-team:dev-team` with the Skill tool and resume from the board (Phase 0); the
   board's `resume:` note and the tasks' `## Paused` lines say where each task stopped. Text the user typed after
   the command is a work request on top.
4. Once the restored work is committed or every task has gone past where it stopped, ask the user once whether to
   delete the pause branches (`$TEAM_BIN/pause.sh drop`); they stay until the user says yes, and the next pause of
   this branch replaces them.
