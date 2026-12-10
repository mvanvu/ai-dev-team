---
name: off
description: "Turns the AI dev team off for this session: no leader rules, team agents or dev-team skill until /ai-dev-team:on. Typed by the user only."
disable-model-invocation: true
---

# /off — stop working as the dev team in this session

The user typed `/ai-dev-team:off`. The leader guard (`hooks/leader-guard.py`) recorded it: until the user types `/ai-dev-team:on`, the leader rules, the watchdog check and a hotfix no longer apply here, and a Skill call loading `ai-dev-team:dev-team` or a spawn of an `ai-dev-team:` agent is refused. Hang-up mode is separate and stays as it is.

Reply in the user's language, in a few lines:
1. When a run is open, its board line (`$TEAM_WS/board.md`): the board, notes and decisions stay as they are, and `/ai-dev-team:on` resumes from them.
2. Agents of this session that still run finish their task under every agent rule (the guard keeps judging an agent started before the switch); start no new one and arm no watchdog checkpoint for them. Name them.
3. Each result that arrives later goes into the board notes at once, one line per agent: task, role, `DONE` / `BLOCKED` / verdict, changed files or worktree branch, and `not reviewed` for a developer result. Leave the task's status as it is: the next `/ai-dev-team:on` resumes from the board and sends that work through review and qc, never takes it as done.
4. From now on, work on the user's requests directly as a plain session, without the team.
