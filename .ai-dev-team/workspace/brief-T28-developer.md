# T28: findings stay in their task

User's request (translated): "When one agent fixes a task and issues arise from that task, they must be merged and done together inside that task. No opening a new agent that bloats things and then drags on waiting. Every error opens a new agent; one plan is not finished after 2 days." The user approved the design below (D41) and wants it quickly.

Evidence: a real run grew to 227 board rows, about 89 born from findings; 28 "new row" notes, many for older or side defects; fix rows whose review bred further rows; 67 of 323 developer spawns followed a full context, 60 followed a leader session change.

## Required behaviour (rewrite in place, same rule IDs, one source per rule, others point to it)
1. Findings of task T (its reviewer, its qc, its developer's remarks, the same cause elsewhere in files no open task holds, and older defects in files T already changes) are fixed on T's row, in T's round, by T's developer. They join until that round's DONE; no new row, no new agent. The severity rule for what opens a round stays (minors ride along).
2. After the round's DONE, only a blocker, a security finding of high or above, or a defect the fix itself caused reopens T, as a counted round (max 3 stays). COST-30's "or as a new board row" goes.
3. Everything else goes to one leftover list on the board: extend the existing POLISH-<area> of gates item 11 and COST-12, no second list. Done once before sign-off, split by file group within the 6n size limit; defects in older code that the batch's own review finds go to the Phase 6 report, never to a row. Where a project's own rule demands that every found defect is fixed, they are fixed in that batch instead of only reported.
4. A row added after the build started is allowed only for: a blocker, or a high/critical security, data-loss or money defect outside T's files; a change on the other side (be/fe) that T needs; a split of a task by size; the leftover batch; a user request. Board note: `- HH:MM <ID> own row: <blocker|security|data|money|other side|split|leftover|user> — <short reason>`. A user rule or project rule such as "add what is missing" or "fix what you find" is not such a reason.
5. Resume before spawning: a fix round, quick pass or re-check goes to the task's existing agent by SendMessage while its context is under about 200k tokens. A fresh one only past that, after HANDOVER, when it is gone, or when the model ladder or escalation asks for it. Settle the conflict with the quick pass text that allows a fresh sonnet.
6. Task size: a first build that ends past ~200k (DONE gate) makes the leader re-size the remaining unbriefed tasks of that shape before the next brief. The text exists as a "sizing signal"; make it a gate step.
7. Hand-off: the leader finishes the open fix rounds of tasks in work before it hands off, unless it is past the hard spawn limit (~320k).
8. Phase 5 confirmed findings and sign-off defects are grouped into few fix rows by file group, not one row per finding.

Places known to change together: skills/dev-team/SKILL.md (Follow-up routing row, Phase 4 steps 1, 3, "Tasks born late get rows", Agent context, Unowned reds), references/resource-budget.md COST-12 and COST-30, gates.md item 11 and "Recurring defect classes", plan-phases.md Phase 5, hand-off.md, test-scenarios.md, skills/technical-design/SKILL.md (6n and the late-row line), the denial list in .claude/CLAUDE.md, README if it lists denials. Grep for more. Budgets are tight: cut text as you go.

## Guard (tools/team_tool/guard)
Deny an `ai-dev-team:developer` spawn that names a board row which was added after the build started and has no `own row:` note with an allowed reason. Put it beside `resume_denied` in `spawn_denial`; reuse `read_board`, `named_tasks`, `new_task`. "Added after the build started" must be told from files the run already has (for example: another task has developer notes, and the row's ID is not in 02_plan.md); choose the simplest reliable signal and say in the notes what it misses. A row whose task already has developer notes passes (it is a resume). When it cannot tell, it passes. The deny text names COST-30, the row, and the fix: add the finding to its task's round or the leftover list, or write the note with its format. Put the counterpart for what the hook cannot see in rule-checks.sh only if it is a few lines (for example a mode that lists late rows without a note). No guard on resuming agents (point 5 is text only).

## Tests, first red then green, in tools/tests/test_guard_team.py or its fitting neighbour
Late row without a note: denied. With each allowed reason: passes. Unknown reason: denied. Row in the plan: passes. Nothing built yet: passes. Row with developer notes: passes. No ID in the description: passes. Not a leader session: passes. Existing fixtures that now trip the rule get a note, not a weaker rule.

## Limits
- Read .claude/CLAUDE.md first; its conventions apply (English, BASE-6 comments, plain wording, no names of projects). No commit, push or version bump.
- Checks at the end: `python3 tools/check_plugin`, the guard test modules, `claude plugin validate .`. Separate tool calls side by side; no `&`. The leader runs the whole suite.
- Keep it small; aim to finish within about 25 minutes.

## Report
Notes in $TEAM_WS/04_dev_T28.md: changes per file, decisions, commands with trimmed output, `## Rule compliance`, `## Self-review`. End with `DONE T28` or `BLOCKED T28` and at most 15 lines.
