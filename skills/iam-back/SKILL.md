---
name: iam-back
description: "Ends hang-up mode when the user is back at the machine: questions and permission prompts reach the user again, and the leader gives the return summary. Typed by the user only."
disable-model-invocation: true
---

# /iam-back — the user is back

The leader guard cleared hang-up mode for this session: questions, dialogs and permission prompts reach the user again, and the `💡 Hangs up` label leaves the prompt footer.

Reply first with the return message, in the user's language (`ai-dev-team:hangs-up` → **Language**), before acting on anything else the user asks:
1. The board line and, when work remains, the critical path with an estimated finish time.
2. Every decision taken while away (`decisions.md`), `confirm-on-return` entries first.
3. Every item held for the user (`held for user:`): outward steps refused by the guard, designs waiting for approval, questions that waited.
4. Ask the held items now, in one round.

In a dev-team run, rewrite the board notes' `presence:` line to `presence: present (/iam-back, <time>)`. A push, merge, pull request or release waits until the held items are confirmed or the user says to go ahead without them.
