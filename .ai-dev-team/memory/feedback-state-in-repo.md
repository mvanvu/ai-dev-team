---
name: feedback-state-in-repo
description: memory and work state live in the repo and are committed, so another machine continues from a clone; nothing machine-local
metadata:
  type: feedback
---

Memory and any state a session needs to continue are kept in the project's `.ai-dev-team/` (memory in `.ai-dev-team/memory/`, never in `.claude/memory/`) and committed. Sessions never write them to a folder outside the project and never ask for permission to do so.

**Why:** the user continues work on other machines; state outside the repo, or in a git-ignored file such as `.claude/settings.local.json`, is missing there. Sessions kept asking to write the outside memory folder.

**How to apply:** when a feature needs stored state or setup, choose a committed file with relative paths over a per-machine setting or an absolute path. The guard enforces it for memory in every session, hang-up mode included ([[feedback-enforce-rules-by-hook]]).
