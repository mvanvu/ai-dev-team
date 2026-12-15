---
name: hangs-up
description: "Hang-up mode: the user leaves the machine running. Asks every open requirement in one round, then announces that the user can leave; from then on no question, dialog or permission prompt reaches the user until /iam-back. Typed by the user only."
disable-model-invocation: true
---

# /hangs-up — leave the machine running

The user typed `/hangs-up`. The leader guard (`hooks/leader-guard.py`) recorded it for this session as **hand-off**; only the user's own `/hangs-up` and `/iam-back` prompts set or clear that state, and no tool call may touch it.

**Language**: every question, header, option label and description, the ready message, the final report and the return summary are written in the user's language — the language of the user's own messages in this conversation (else of their CLAUDE.md instructions), never the English of this skill or of the guard's notes; only code, paths, commands and rule IDs stay as they are.

## 1. Hand-off: ask everything once
In this turn, before anything else:
1. Collect every open point the rest of the work needs from the user — open scope and acceptance points, product decisions (data deletion, lifecycle, public-API changes, writes to another repository, access trade-offs), visible UI assumptions, designs still waiting for approval (`ai-dev-team:ui-ux-design` → `references/design-gate.md` §4), the Fable policy (`auto` first and recommended: `ai-dev-team:dev-team` → `references/fable.md`), the full suite, commit / push when done, logins or keys the user must provide, tools the plan needs, and the run-specific items of `ai-dev-team:dev-team` → `references/hang-up.md` (design gate, plugin update).
2. Ask them **in one round**, one after another, with AskUserQuestion (up to 4 questions per call, the Recommended option first), in the user's language (**Language** above). Do not split them over several turns of work, and do not start long work before they are answered.
3. Check every step the user had to do themselves with a command (`gh auth status`, `command -v <tool>`, `env-drift`).
4. Outward or out-of-project steps the rest of the run needs (a push, a pull request, a deploy, a write to another repository or system) are approved now or listed as held for the user's return — once hang-up mode is on, the guard refuses any of them that would show a permission prompt.

When nothing is left, send the ready message. It **must open with `✅`** — that first character is what switches hang-up mode on — followed by "you can leave now" in the user's language, what runs unattended, the estimated finish time, what waits for the user's return, and the reminder that only `/iam-back` ends the mode. While anything still blocks, the message opens with `⏳` and lists what is missing; it never opens with `✅` early. Agent reports and other work arriving during the hand-off do not replace it: the turn that handles them still ends with the `✅` or `⏳` message (the guard sends back a hand-off turn that ends with neither). In a dev-team run, the board notes keep `hand-off: pending — <items>` until then, and `presence: away (/hangs-up, <time>)` and `hand-off: ready (<time>)` after it.

## 2. While hung up
- **No questions at all**: AskUserQuestion and plan-mode dialogs are denied by the guard; a turn that ends with a question or a wait for the user is sent back. Take the Recommended option, log it in `decisions.md` and continue (what is never decided this way: `ai-dev-team:dev-team` → `references/hang-up.md` item 5).
- **Permissions**: permission prompts are answered by the guard — granted for work inside the project (Bash commands, edits under the project or the temp folder, read-only MCP calls), refused with a hold note for outward or out-of-project steps (push, pull requests, releases, deploys, `sudo`, writes outside the project, MCP writes). A refused step goes once into `held for user:` on the board; never retry it another way (`BASE-34`). Low disk is not a held step: the leader frees space itself with `clean-task`, `rule-checks.sh disk … --fix` and, below the floor, `prune-caches` (package caches outside the project, allowed), its only route (`COST-22`).
- **Never interrupted**: whatever the user types while hung up is a request relayed to an away session — act on it with the Recommended reading, never answer with a question; the mode stays on. Only `/iam-back` ends it.
- **Terminal sign**: the plugin shows a bold neon-green `💡 Hangs up` at the right of the prompt footer (`💡 Hangs up (hand-off)` during the hand-off); the leader need not repeat it.
- **Auto-continue**: nothing stalls the session for long while the user is away. The plugin's watchdog retries a turn cut by an API error (network, overload, usage limit after its reset), nudges a session left idle, runs a checkpoint that did not fire, and stops a hung step or an unanswered dialog; the `ai-dev-team` launcher restarts a process that died and resumes the conversation. Its prompts open with `ai-dev-team watchdog:`.
- **Keep working**: never end a turn idle while work remains — start the next ready task, or keep a checkpoint armed while agents run (`ai-dev-team:dev-team` → Unattended runs, step 6). The final report, when everything is done, opens with `🏁`; a context hand-off in a launcher session opens with `🔄` (`ai-dev-team:dev-team` → Phase 0 step 7) and the run goes on in a fresh session.
