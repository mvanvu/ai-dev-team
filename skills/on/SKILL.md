---
name: on
description: "Turns the AI dev team on for this session and starts or resumes the run. Typed by the user only; /ai-dev-team:off turns it off."
disable-model-invocation: true
---

# /on — work as the dev team in this session

The user typed `/ai-dev-team:on`, or sent the first prompt of a session started with the `ai-dev-team` launcher, which counts the same. The leader guard (`hooks/leader-guard.py`) recorded this session as a team session; only the user's own `/ai-dev-team:on` and `/ai-dev-team:off` prompts change that, and no tool call may touch the record. A session started with plain `claude` stays off until the user types `/ai-dev-team:on`.

1. Load the `ai-dev-team:dev-team` skill with the Skill tool now and follow it: this session is the leader. Text the user typed after the command (or the launcher session's first prompt) is the work request; with none, resume the open run (Phase 0) or ask what to build.
2. Reply in the user's language.
