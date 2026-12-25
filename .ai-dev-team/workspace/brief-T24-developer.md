# Brief T24: fewer hand-overs of developers

Role: ai-dev-team:developer, model opus. Work on the plugin source in /home/rainy/DEV/ai-dev-team itself, not a dev-team run: no compliance table. Read .claude/CLAUDE.md first; it binds you. No commit, no staging, no version bump. Starts after T23 is reviewed; T23's uncommitted edits are on the tree and stay.

Why: in a real run 43 of 71 developers reached the 250k limit after about 20 minutes. The first project edit came at about 157k tokens, which left about 78k for work. The largest avoidable part was project rule files read whole.

## 1. Read less before the first edit (rewrite in place, no new ID)
- One rule for project rule files, briefed files and notes: find the heading or symbol with `grep -n`, read that section or range; never a rule file or a long source file whole up front. Its home is skills/implementation/SKILL.md (Before coding); rule-packs.md:19 and the Brief skeleton already say part of it: align, do not repeat.
- skills/pwa-headless-ui/SKILL.md:37 tells the developer to read every must-read reference: bring it in line.
- The leader names files, and symbols the plan already has; never line ranges (it has not read the code, and ranges go stale). A brief never sends an agent to a whole project rule file: it names headings, or the developer greps for them.
- Notes template: a section `## Hand-over`, replaced each time, never appended: done; left, with files and symbols; what fails; causes ruled out; decisions; whether the tree compiles; the rule headings that apply.
- A replacement reads that section, `## Failure cases`, `## Rule compliance`, `## Proof results` and `git diff --stat`, then the diff of the files it will touch. It opens older notes only when the section is silent or contradicts the tree. Align the resume line of dev-team SKILL.md ("reads those notes and `git diff` itself") and CONTEXT_REASON.

## 2. Limit for developers 290k
- A separate constant beside CONTEXT_LIMIT, which stays 250k for the leader, reviewer, qc, Workflow agents, other or missing agent types. The guard tells a developer by `agent_type` ending in `developer`, outside a Workflow run. A project's own implementer agents stay at 250k; say so where the text names the limit.
- A second refusal for a developer at 330k with its own marker (today the guard refuses once only; the summary comes near 366k and the worst overshoot seen was 69k).
- Notes request for developers at 240k instead of 200k. T23's limit for starting the whole proof set follows the notes request: 240k for a developer.
- The sizing rule in technical-design (DONE at about 150k, split signal past 200k) stays.
- Change together: guard session.py (RESUME_AGENTS text: a developer under its own limit may take its fix round) and rules.py (both reasons: the figure becomes a parameter), snippets/sessions.py (flags by role), rule-checks.sh help of agent-context, resource-budget.md COST-16, dev-team SKILL.md Agent context, agents/developer.md, hooks/hooks.json description, .claude/CLAUDE.md, README.md if it names the figure.
- Tests first: developer 260k allowed, 295k refused once, 335k refused again; reviewer, qc, Workflow developer and missing type refused at 260k; agent-context flags by role. Existing cases that use a 260k developer change with their reason.

File budgets are hard and nearly full (dev-team SKILL.md, resource-budget.md, rule-packs.md): replace text, list every sentence cut. Room exists in implementation/SKILL.md, gates.md and developer.md.

Run and report: `python3 tools/check_plugin`, `python3 -m unittest discover -s tools/tests`, `claude plugin validate .`, `claude --plugin-dir . plugin details ai-dev-team`. Report DONE: files, cut text, results, known gaps; at most 40 lines.
