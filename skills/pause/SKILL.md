---
name: pause
description: "Pauses the run here: agents stop and the board records where each task stands; `--commit` also commits unfinished work, `--push` also merges the run's branches into the active one and pushes it. /ai-dev-team:continue goes on. Typed by the user only."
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
     the user's note, what is uncommitted and which worktrees and branches hold work (with `--push`: that the pause
     merges them unfinished);
   - `decisions.md` gets one line: `<time> paused by the user`.
   Without a run, skip this step.
3. **Git, only as the flag says** (`TEAM_BIN` outside a run is this plugin's `skills/project-profiling/references`):
   - no flag: nothing in git changes; the work stays in the checkouts as it is.
   - `--commit`: run `$TEAM_BIN/pause.sh commit` from the repository: each checkout with uncommitted work (worktrees
     included) gets one `ai-dev-team pause:` commit on its own branch; nothing is pushed.
   - `--push`: the run's branches are merged into the active branch (the one checked out in the main checkout), which is
     pushed, and are deleted (item numbers: dev-team `references/worktrees.md` §9):
     1. Take the branches of this run's tasks from the board, never by guess; any other branch and its worktree is left
        as it is and named in the report. Make each of their worktrees pass item 28, and follow item 33 for a branch
        whose earlier merge was reverted: git counts it as merged, so its change would be lost with the branch.
     2. Run `$TEAM_BIN/pause.sh push <branch>…` from the main checkout. The record of step 2 goes out with it.
     3. Exit 3 names a branch that conflicts; nothing is pushed or deleted yet. Resolve it in its worktree (create one
        for a branch without) as dev-team `references/worktrees.md` §5 **Conflicts** says, with one `sonnet` developer,
        the only spawn of a pause; then run the same push again.
     4. Once the active branch is pushed (exit 0; a branch kept for a late change: run the same push once more, which
        takes the change along; exit 5: run it once more too and report the clean-up step that
        still fails), each merged task's `## Paused` and its board row get `merged unfinished: <merge commit>` (the
        script prints it per branch, on a rerun too; a branch without one brought nothing; the status stays), and the
        paths of removed worktrees are dropped. Then `$TEAM_BIN/pause.sh push` without a name sends this record as a
        small commit of its own (exit 1: the project does not track it).
   Pre-run changes the board lists go into the pause commit too; the report names them.
   Exit 1: nothing to commit (or push). Exit 2 (refused) and exit 4 (git or the push failed): nothing is pushed or
   deleted and the work stays local; tell the user the message, which says what to fix, and wait. The `pauseAllow`
   setting it offers for a file that looks like a secret is set only after the user said that this file is none.
4. **Report** in a few lines: the tasks and their state, what was committed or pushed (after a push: whether the branch's last CI
   was red before it, from `gh run list --branch <b> --limit 1`, and that the new run is not watched, `COST-14`; which
   tasks were merged unfinished, so the branch may not build and is deployed like that where a push deploys it; every
   folder and branch the script kept and every submodule it names, with its reason), and that `/ai-dev-team:continue`
   goes on from here. Then wait.
