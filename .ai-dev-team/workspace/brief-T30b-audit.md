# T30b: audit of the unread UI and PWA references (reviewer, sonnet, medium; read-only)

User's request (translated): "Review the whole plugin to make sure it has no similar faults, while it keeps quality, security, low token use and speed." The fault: rules that turned every finding into a new board row with new agents. The new design: COST-30 and COST-12, gates.md item 11.
Read with `git show HEAD:<path>` (the tree is being edited): all of skills/ui-ux-design/references/ and skills/pwa-headless-ui/ (SKILL.md, references/). Earlier audits covered the rest.
Look for rules that grade a small visual difference as `major`; send work to a new task, agent or user approval where the task's round would do; ask for repeated sweeps, captures or approvals of the same thing; make other tasks wait without need; contradict the design above or the severity anchors of skills/code-review-checklist/SKILL.md.
Never weaken accessibility, the user's approval of a design, data safety, or real defects (overflow, clipping, lost input, a broken main flow).
Findings in the final message, at most 6 and 350 words: severity by effect, file:line, short quote, smallest rewrite, cost. "None" is a fine answer. They join T30b.
