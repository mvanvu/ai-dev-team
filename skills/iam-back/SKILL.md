---
name: iam-back
description: "Ends hang-up mode when the user is back at the machine: questions and permission prompts reach the user again, and the leader gives the return summary. Typed by the user only."
disable-model-invocation: true
---

# /iam-back — the user is back

The leader guard cleared hang-up mode for this session: questions, dialogs and permission prompts reach the user again, and the `💡 Hangs up` label leaves the prompt footer.

Reply first with the return message, in the user's language (`ai-dev-team:hangs-up` → **Language**), before acting on anything else the user asks:
1. The board line and, when work remains, the critical path with an estimated finish time.
2. Every decision taken while away (`decisions.md`), `confirm-on-return` entries first. They stand as taken: listed for the user to overrule, never asked back as a confirmation question.
3. Every item held for the user: outward steps refused by the guard (`held for user:`), decisions `references/hang-up.md` item 5 of `ai-dev-team:dev-team` left to the user (`blocked: needs user`), ambiguous readings held for the return, designs waiting for approval.
4. Ask only those held items now, in one round. Never ask whether to continue, whether to open a follow-up the run found, or which proposal to do next: running work goes on, and an in-project follow-up found while away was already run with the Recommended option (`ai-dev-team:hangs-up` → Keep working); one still open is started now, not asked.

In a dev-team run, rewrite the board notes' `presence:` line to `presence: present (/iam-back, <time>)`. A push, merge, pull request or release waits until the held items are confirmed or the user says to go ahead without them.
