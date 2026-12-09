---
name: feedback-keep-plugin-compact
description: keep agents, skills and loaded context as compact as possible with no duplicated rule text; every change checks for duplicates
metadata:
  type: feedback
---

The plugin's agents, skills and the context they load must stay as compact as possible, with no rule stated twice.

**Why:** the user asked to review the whole plugin for this. The dev-team skill had grown to ~113 KB loaded on every run. The same rules were repeated across the agents, the skills, `rule-packs.md` and `resource-budget.md`, and the copies had drifted into contradictions: flake reruns, the model ladder, the `max_agents` default.

**How to apply:**
- A rule lives once, as a numbered check in one reference file. Agents, skills and SKILL.md point to it by ID and never restate it.
- Text needed only on a trigger (worktrees, other repositories, Fable, native mode, hang-up) goes into a reference file. Leave a one-line stub in the skill that names the trigger.
- Agent and skill descriptions stay short, because they are loaded in every session.
- Before adding text, search for an existing copy and rewrite it in place instead ([[feedback-enforce-rules-by-hook]], the "New or changed rule" line in CLAUDE.md).
- When editing a file, remove the duplicates and stale text found in it, and report the bytes saved.
