---
name: continue
description: "Continues a paused run exactly where /ai-dev-team:pause stopped it, from the board's resume note and each task's notes. Typed by the user only."
disable-model-invocation: true
---

# /continue — go on where the pause stopped

The user typed `/ai-dev-team:continue`. Like `/ai-dev-team:on`, it turns the team on in this session (the leader guard
records it). Reply in the user's language.

1. **A pause taken by an older plugin** kept its work only on `ai-dev-team/pause/<branch>/…` branches: when
   `git ls-remote <remote> 'refs/heads/ai-dev-team/pause/*'` lists one for this branch, fetch it; when the checkout is
   clean and the pause commit's `pause-base:` line (else its parent) is HEAD, put its files back (`git checkout <pause
   commit> -- .`, `git reset --quiet`, and remove the files it deleted) and tell the user in one line. Otherwise (local
   changes, the branch moved on, `…/wt/…` worktree snapshots) name it to the user and wait.
2. **Lead the run on**: load `ai-dev-team:dev-team` with the Skill tool and resume from the board (Phase 0 resume).
   The board's `resume:` note and each task's `## Paused` line say where it stopped: every task goes on from that
   step, its developer briefed with its notes file (never started again from the beginning); the board's
   `pre-run changes:` list stays as it was.
   Tasks marked `merged unfinished:` are split again after the pull (dev-team `references/worktrees.md` §5).
3. Text the user typed after the command is a work request on top.
