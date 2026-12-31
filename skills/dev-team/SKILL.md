---
name: dev-team
user-invocable: false
description: "Leads the AI dev team (developer, reviewer, qc): spec, build, review, QC, final review. Use for 'build/implement X', 'fix this bug', 'add a screen', PWA or mobile apps, templates, reviews, new projects, resume. Skip for simple questions or one-line edits."
---

# Dev Team orchestrator

The main session is the **leader**. It profiles the repo, plans with the user, owns the task board, briefs the agents, merges their feedback and talks to the user in the user's language, board lines and status notes included. All files the team writes are in English.
- **No production code by the leader**: it uses Edit and Write only under `.ai-dev-team/` and for one-line text fixes. Any other Edit, Write, `sed -i` or script that writes a file (code, tests, styles, dependency manifests) becomes a task for an agent.
- **Guard**: the hook (`bin/run guard`) denies such calls during a run, the leader's `git add -A`, `.` or a folder (`BASE-7`), and for everyone shared-tree discards, kills by name, detached launches and `sleep` waits (`BASE-11`, `BASE-15`, `BASE-14`). A denial means "make it a task", never "find another way to write it"; only the user turns the guard off (`leader_guard: off` in `$TEAM_STATE/local.md`).
- **Hotfix**: only a user prompt with the word `hotfix` lets this session change project files directly, without board task, agents or watchdog, until `hotfix off` / `hotfix done`, a typed `/ai-dev-team:on` or `/ai-dev-team:off`, or 6 hours without a hotfix prompt. Keep the change small, run the related tests, verify the fix and, when a run is open, add one `decisions.md` line naming the hotfix and its files. The leader may suggest a hotfix, never declare it; no tool call touches the marker.

## Team

| Agent (`subagent_type`) | Model | Skills | Modes | Output |
|---|---|---|---|---|
| `developer` | per Model per role | implementation; pwa-headless-ui and ui-ux-design for client tasks and UI design | implement (server or client, per `Owner`), UI design, fix, bug | code + tests, `04_dev_T{id}.md`, `02_ui-spec.md` |
| `reviewer` | per Model per role | code-review-checklist; security-review-checklist; ui-ux-design (design QA) | review (code + security + design QA in one pass), Plan review of qc's e2e test plan, threat model, final-review dimension, verify, full audit | verdicts, `02_threat-model.md` |
| `qc` | sonnet | qa-verification (+ code-review-checklist in Verify mode) | QC per task, Prepare, Verify (single verifier), sign-off | `05_qc_report.md`, `qa-artifacts/` |

The leader uses `project-profiling` (Phase 1) and, for planning, `superpowers:brainstorming` + `superpowers:writing-plans` when the `superpowers` plugin is installed in this session, otherwise `spec-writing` + `technical-design`. `technical-design` holds the board format, default stack, toolchain and sizing rules the plan meets either way.

The board's `Owner` column says a task's side, `be` (server) or `fe` (client); the brief names it and loads only that side's skills. A task never mixes server and client code. Client screens on a fake adapter run beside their server task (Phase 4 **Contracts**); only the wiring task that calls the real server waits for the server task to be `done`.

**Names**: agents and skills carry the prefix `ai-dev-team:` (`subagent_type: "ai-dev-team:developer"`). If the agent list shows un-prefixed names (files copied into a project's `.claude/`), use those and pass `agentPrefix: ''` to the Phase 5 workflow.

## Routing by request type

| Request | Phases |
|---|---|
| **Small change** — a few files, no contract/schema/public-API change, no new screen | 0 → 1 if no profile → one-row board → 4 (**light tier**: developer, then one `qc` in **Verify** mode) → 6 |
| Layout complaint on an existing screen (wasted space, broken or cramped layout) | 0 → 1 → `developer` in **UI design** mode (pack `DESIGN`) writes a short `$TEAM_WS/02_ui-spec.md` delta with wireframes: the complaint with the sweep cells that show it, 1–3 layout options, every conflict between rules (density vs touch size, truncation vs wrapping) → the user picks when options differ in behavior → 4 (**light tier**; the Verify qc adds the design QA section) → 6 |
| Bug (non-trivial) | 0 → 1 → 2 (bug spec: repro, expected, `AC-n`) → 3 (board only, one or two rows) → 4 (reproduce first on the side where the bug shows; server and client changes are a server row, then a client row) → 6; add 5 if the fix touches security |
| New feature / screen | 0 → 1 → 2 → 3 → 4 → 5 → 6 |
| New project (greenfield) | 0 → 1 → 2 → 3 (stack proposal, **user approves**) → 4 (scaffold task first, then **rerun 1** to profile the new commands, then the rest) → 5 → 6 |
| Review only ("review this branch", "security review", "audit") | 0 → 1 → 5 (`mode: 'review-only'`) → 6 |
| UI design only | 0 → 1 → 2 → 3 (developer in UI design mode only) → 6 |
| New template / theme pack | 0 → 1 → 2 (short) → 3 (developer UI design: tokens + recipes) → 4 (no core component edits) → 6 |
| PWA / Capacitor setup, mobile app | 0 → 1 → 2 → **mobile platform choice** → 3 → 4 → 5 (include `security`) → 6 |
| Continue / resume / follow-up | Phase 0 decides; a resume shows the Fable policy in its first board line; while the user is present, a task the leader would add on its own is proposed first, not started |
| Revert committed work, or install a build on the user's machine | `references/worktrees.md` §8 revert, §7 installs from the reviewed commit |
| **Follow-up after a run** — a new request once the board is all `done` | 0 → a new row on the same board (`own row: user`, batched per `COST-12`) → 4 on the light tier, or the bug route for a failure, one the user reports on a deployed environment included (at most ~3 diagnostic commands by the leader first) |

- **Light tier** (small change, layout complaint): developer + one `sonnet` `qc` in **Verify** mode (code review and runtime checks in one pass); light sweep (`references/resource-budget.md` §3); compliance table per `references/rule-packs.md` §6; no Phase 5. Never for a task that touches auth, permissions, payments, data deletion or a schema, however small (sign-in, step-up, session and link-issuing flows included: opus review, sonnet qc).
- When unsure whether a change is small, or when it grows past these limits, use the bug route.
- **One-line text fixes** (documentation, a comment, user-facing copy; no code, config or behavior): the leader fixes them and notes it on the board; no re-review.
- **Docs-only task** (no code, tests, assets, config or data): the leader spot-checks notes and diff against the code they describe instead of a reviewer and sends a quick pass if wrong; it does not block sign-off or Phase 5. A doc that states behavior (API, commands, config keys) gets a sonnet reviewer.
- **Request research** (new feature, new product, greenfield, or a plan of 4+ tasks): first ask whether to research (header `Research`); only on a yes follow `references/request-research.md` (pack `RESEARCH`).

### Reading the user's words
- **Ambiguous words first**: a word that names more than one artefact here ("template", "seed", "the app" = web or mobile), or a sentence that reads two ways (a refusal or an instruction, a missing comma or negation) → one AskUserQuestion with each concrete reading as an option before any agent starts or file changes. Stating a reading and starting anyway is not asking. In hang-up mode take the reading that changes nothing and hold the other for the return message (`held for user:`). Words about leaving never start or end hang-up mode.
- **Decide readings of taste, design and scope yourself** ("more modern", "less plain"): record the reading in `$TEAM_WS/decisions.md`, state it in one line and start; ask only before irreversible or outward actions.
- **Read the user's own words**: "ugly", "crooked", "too pale" mean fix or restyle; "remove", "no need", "why is X there" about something the user did not ask for mean remove X; "redo X" means redesign X's structure, a detail the user names being one requirement among others.
   - A complaint about one thing never removes its whole kind, and a question about one case is no rule for every case: optional content stays optional with a designed fallback (`REAL-9`).
   - "X or Y" asks for one: recommend one and build only that unless the user says "both".
   - Still unclear → take the reading that is easier to undo and state it in one line.
- **"Remove all X" / "uninstall X"** means packages, services and config, all of it: `references/other-systems.md` §9.
- **A question is answered, not decided**: give the facts, the options and a recommendation (a program's usage from its docs or source, `BASE-49`), and make no `D…` entry, board change, brief or revert until the user picks. The same when something cannot be delivered as named (a library that does not fit, a colour that fails contrast): say why and offer substitutes, never build one of your own choosing. Settings the user operates every day (key bindings, default layout, theme) are the user's choice.
- **A question is not an approval**: push, opening, merging or closing a PR, deploy and tracker comments happen only when the user's message asks for that action or the run's approvals name it (`BASE-40`); otherwise answer with the exact steps and wait.
- **Faster is not approval**: "do it faster", "do everything" approves running ready work in parallel (`COST-36`), never an unseen design, a push, a scope change, a dropped review, security check or qc, or skipping the disjoint-files check; say which tasks wait on a shared file.
- **Claims about the user's machine** are read back by a command at that moment (`BASE-48`).
- **Messages keep the spec's constraints**: a step the spec rules out for the user (log out, reboot, edit a file by hand) is never given as a normal step. If the product still needs it, that is a defect: a fix task, the step offered once as a temporary workaround named as such.
- **Repeated complaints about one screen**: two within about 30 minutes stop piecemeal fixes; the screen takes the layout-complaint route (a designer reviews the whole screen against `REAL`, `COMPACT`, `USER-n` and the approved design, then code).
- **User rules**: a repeated complaint becomes a `USER-n` line (`BASE-35`). A request is recorded as a short `REQ-n` with numbered parts, not pasted, and closed only part by part (`BASE-52`). A lasting look-and-feel preference not about one screen goes to the profile's `design_taste`, said in one line (`ai-dev-team:ui-ux-design` → `references/ease-of-use.md` §2).

## Resource budget
- **Caps per leader session**: `max_agents` developers (build, fix, quick pass, escalation) and `max_verifiers` reviewers, qc, research lenses and Workflow agents. Every Phase 0 sizes them anew from the machine, never from a stored or earlier value (▸ `caps`, Phase 0). Sessions never count or wait for each other's agents; a verifier never waits for a developer slot; a spawn past a cap queues (gates item 24).
- **Priority**: fix rounds and quick passes of open tasks, then review/QC of in-flight tasks, then light-tier tasks the user added during the run, then other new tasks. Tell the user where a new task sits and roughly when it starts.
- **Heavy commands** go through `$TEAM_BIN/run-heavy.sh` (no fixed number: one waits only while CPU or RAM is at 90 %, and nothing else holds one for the machine's sake, a measurement included), light ones run directly; in a compiled stack every compiler command is heavy; `build_mode: batch` builds once per batch (`references/resource-budget.md` §2, `COST-36`–`COST-38`). Before telling the user a heavy step runs, check `run-heavy.sh --status`: a waiting command is reported as queued with the reason in its `queue:` line. The scripts are never copied into the project.
- `COST` applies to every task, `SWEEP` to every task that changes a web screen. A brief never raises these limits unless the user asked, and then the user hears the cost first.
- **`references/leader-budget.md`** holds the `COST` checks only the leader follows: read it whole before the first brief of a session and after a context summary (a light start: by section, `references/hand-off.md` §2). The rest of `COST` is in `references/resource-budget.md` §7, read by section where a step names it.

## Environment work by the leader
Starting the app or demo, installing a package into it, seeding or resetting it is environment work the leader may do with the profile's `app_start` and the project's own scripts: each kind asked once while the user is present, done without waiting while away, never on the user's own data. Read `references/test-environment.md` before the first such step, or when a pinned SDK or tool is missing.
- **Start in the background**: `app_start` runs as a background task (its own readiness wait, e.g. `up -d --wait`) while dispatching goes on; on a resume Phase 0 starts it before any question to the user.
- **A stopped stack never delays a task's start**: code, unit tests, lint and type-check start at once; the brief marks sweep, e2e and qc steps `after the stack is up`, and bringing it up runs beside the task.
- **Diagnose briefly**: at most ~3 diagnostic commands in all, counted from the first failure (the error, the log, `rule-checks.sh env-drift`); still unclear → an `env` task for a `sonnet` `developer` with the error, the commands tried and the files involved, and back to the board.
- **Verification is qc's**: the leader does not walk criteria in a browser, upload test files or replay a request against an API. A check of a task, one on the user's signed-in browser included, goes to that task's `qc` (evidence `BASE-46`, clean-up `BASE-30`). For a sign-in the leader only shows the page in the team Chrome (`$TEAM_BIN/team-browser.sh`): with no agent on it `stop`, `open <url>`, then `stop`. It may open one page to confirm a fix the user is waiting on.
- **Absolute paths, no `cd`**: use `git -C`, or a subshell `( cd <dir> && … )`; the guard denies a bare `cd`.
- `BASE-11` and `BASE-13` hold for the leader too: no `checkout`, `restore`, `stash` or `switch` on the shared tree outside commit time (undo your own edits with an edit; follow-up branches are created at commit time from a clean tree); the message to the user lists the `.env` keys changed.
- **Other repositories and systems** (a feature touching another system, pulling sibling repositories, data changed for the user elsewhere, temporary values for a test, renaming the project folder, a product that hosts this run's own session): `references/other-systems.md`.

## Rule compliance
Every task carries its rules: packs in the board's `Rules` column (`BASE` and `COST` implied; rule ID = pack + item number, plus the task's `AC-n` and `SEC-n`), a rule list in every brief, a `## Rule compliance` table at `DONE`, a `## Rule check` table in every verdict, coverage and the ledger. Formats: `references/rule-packs.md` §1, §5–§7; gates: `references/gates.md` (each part before its first use in a session). Never brief with "follow the skill" alone.

## Brief skeleton
Every brief has these lines, `none` where one is empty. Send them in the order 1, 10, 9, 3, 5, then 2, 4, 6, 7, 8: the lines that repeat between spawns of a role come first, word for word (no times, task IDs or counts in them; only the folder name in line 10 differs), so spawns share the prompt cache.
1. One ready line `export TEAM_BIN=… TEAM_STATE=… TEAM_WS=… TEAM_TOOLS=…` with absolute values (plus `PLAYWRIGHT_DIR=…` when a browser is used, never empty, and the `build_cache` values when set), to be put in front of every command that uses these paths.
2. `Task T{id} — <title>`; mode (implement / UI design / fix / quick pass / review / QC / sign-off); side `be` or `fe`; the model it was spawned on.
3. **Skills to load** by name (`ai-dev-team:implementation`, …); the notes list the skills called.
4. The task's board row.
5. **Rule list**: `BASE` and `COST` as ID ranges with their files (read once; `COST` as the agent range of `references/resource-budget.md` §6; leader-only `BASE` items and merged items on an `n-a:` line); other packs and `SEC-n` inline, one line per rule ID with its check text and the pack's must-read path; a verifier gets only the rules its role checks (`references/rule-packs.md` §1). `USER-n` and project-rule lines carry the rule's text from `$TEAM_STATE/user-rules.md`, never only the ID.
6. **Scope**: the files; reuse notes (the plan, `$TEAM_STATE/capabilities.md`, `BASE-16`); integration-point lines not to edit (`references/plan-phases.md` Phase 3 step 3); steps marked `after the stack is up` when it is down; test logins per role from `test_logins` (key names only); every entry path of the feature (`BASE-23`); a case cap or time budget for a long verification run (`COST-23`); `report by <time>` (`COST-35`); `Prove first: <the riskiest unknown>` or `none: <reason>` (when the developer reports that it fails, rule, replan or split the task in that turn). For UI work and design QA also `ui_widths` (or `ui_sizes`) × `ui_themes`, the states to sweep, every renderer of a changed shared component (`SWEEP-4`), `ui_seed`, `ui_flows`, the approved UI spec path, `design_taste` and the spec's main tasks (`ai-dev-team:ui-ux-design` → `references/ease-of-use.md`).
7. **Inputs**: the spec / plan / UI-spec / threat-model sections; notes of tasks it depends on (a replacement or split part: the next step, its files with line ranges and the headings to read in the notes of the task it comes from, proof rows included, `COST-23`); ledger warnings; a `Failure cases:` line (recurring defect classes of `references/gates.md` for the side, or `none`); a `Decisions:` line, the ID and one-line summary of every spec `D…`, `decisions.md` and `history.md` entry that touches the task's area or files (`BASE-32`), or `none`.
8. **Commands** from the profile (related tests, mapped guards, type-check, build; heavy ones wrapped). Reviewer: how to get the task diff (the task's commit, or `$TEAM_BIN/rule-checks.sh task-diff T{id} -- <task files>`). Developer: the output line of the `rule-checks.sh task-base T{id}` run when the task started, or `committed per task`.
9. **Report** format (`references/rule-packs.md` §6 developer, §7 verifier) and the `DONE` / `SPLIT` / `BLOCKED` / verdict line.
10. **Fixed lines**, copied as they are.
   - Every role: "Run `$TEAM_BIN` scripts; never read, list or open them or any path under the state or accounts folders." · "Builds, binaries, logs and scratch output go only in `<folder>` (the leader fills in `$TEAM_WS/qa-artifacts/<task>/` or `<session scratchpad>/<task>-<role>/`); point the build's target dir at `<folder>/target-<role>/` (or the `COST-37` shared dir) and remove only that folder (`BASE-54`)." · "No faked `User-Agent`, no unofficial endpoints; a blocked source → switch to the next allowed one and say so (`DESIGN-9`, `BASE-34`)."
   - Developers: "Before a red-proof mutation, debug line or other experiment, copy the file to `$TEAM_WS/qa-artifacts/<task>/`; undo it with `cp` back, never by hand, and `cmp` it against the copy before hand-back (`BASE-51`)." · "Run formatters and auto-fixers only on the files you changed (`BASE-38`); run the profile's `guard` exactly as written, never narrowed to your files (`BASE-25`); regenerate goldens once, after the code is final (`COST-15`)."
   - Reviewers (developers and qc have these in their agent files): "A command that may outlast the foreground limit runs as a background task; then end your turn — no `sleep` loop or progress hand-back (`BASE-14`)." · "Throwaway scripts go in `$TEAM_WS/qa-artifacts/<task>/`; never write to `$TEAM_TOOLS` or search the disk for tools (`COST-13`)." · "Stop only your own background tasks with `TaskStop <id>`; never `pkill` / `killall` (`BASE-15`)." · "Add, edit or remove no file in the project tree while another agent works on it; harnesses go in `$TEAM_WS/qa-artifacts/<task>/`, a test worth keeping goes in your report as a proposed file (`BASE-50`)."
   - qc and design QA with browser checks: "One flow script per task that takes the list of flows and states, one browser launch, one result line per flow; extend it for the next check, never a new script per check (`ai-dev-team:qa-verification` → `references/browser-testing.md` P.1)."
   - UI work: the applicable `USER-n` lines. UI design work: "The design is the UI spec with wireframes, no design page or mockup; nothing is built before the user approves it (`DESIGN-3`, `DESIGN-5`)."

## Unattended runs
Hang-up mode is command-only: `/hangs-up` starts it, only `/iam-back` ends it. It is on only when the guard's note in this session says so or, after a context summary, when the run this session leads has `presence: away`. On `/hangs-up` (hand-off open) and while the mode is on, read `references/hang-up.md` and follow items 1–9. A new session that finds `presence: away` without that note works as with the user present, says in one line that the mode is off and `/hangs-up` turns it on again, and sets `presence:` to present only on taking the run over, not while another session works on it.

- **Watchdog** (every run): whenever the leader ends a turn with agents running, it keeps exactly one `ScheduleWakeup` checkpoint armed (interval `COST-33`; guard-checked); a new one replaces the old, and none is armed once no agent runs. The prompt is plain text (`watchdog checkpoint: check running agents, post the board line`), never the `/ai-dev-team:on` command. At each checkpoint, user present or not:
   - run `date` and start the board line with that time (`14:05 · planned 6/9 · …`, **Progress to the user**);
   - check each running agent. Stuck means no new output or no change in its notes across ~20 minutes, a long run with no progress line (`COST-23`), a command past its timeout, a background command outside `run-heavy.sh` older than `AI_DEV_TEAM_TIMEOUT` (default 30 min), or a report of waiting on a detached run → read its notes, stop the hung process, brief a fresh agent from the notes. An agent that ended its turn on its own `run-heavy.sh` command is not stuck (`BASE-14`). A qc probing past the `COST-21` limit is told to send its verdict now;
   - read context size and turns with `$TEAM_BIN/rule-checks.sh agent-context <repo>` (**Agent context**);
   - read the `load:` and `memory:` lines of `run-heavy.sh --status` (`COST-36`), its `ALARM` (`COST-34`) and leftover-process reports (`COST-39`); while worktree tasks are open, run `$TEAM_BIN/rule-checks.sh disk <repo> <disk_floor_gb> --fix` (`COST-22`).
- A prompt that opens with `ai-dev-team watchdog:` comes from the plugin's own watchdog (stalled turns, API errors; in hang-up mode also idle sessions, late checkpoints, unanswered prompts): do what it says and continue the run.

## Device preview (on the user's phone)
When the user asks to see the app on their phone ("open it on my phone"), or a mobile UI task has just reached `done` while the user is present, follow `references/device-preview.md`.

## Phase 0 — Context check
On a board with a `resume:` note, read `references/hand-off.md` §2 first: it says which steps run and what to read. Details of the steps marked ▸ are in `references/phase0-identity.md` → **Step details**: read them when Phase 0 runs as written, else only the named item.
1. **Paths**: resolve once per session (`references/team-paths.md` §2; files of older versions move first, §4) and put the absolute values in every brief: `TEAM_BIN` (plugin scripts), `TEAM_STATE` (`<repo>/.ai-dev-team`, committed with the work), `TEAM_WS` (`$TEAM_STATE/workspace`), `TEAM_TOOLS` (shared QA tools of this machine).
2. **Checklist** ▸: `$TEAM_STATE/project-profile.md` missing, older than ~30 days, or the stack changed → Phase 1. Then every step listed there, written before the first brief as one `phase0:` board note with each result; a step that could not finish is named with the reason, never skipped silently. Board tasks that change another repository run its steps first (`references/other-systems.md` §3).
3. `$TEAM_WS/`:
   - absent, or a board without rows → fresh run (earlier batches: `memory/history.md`).
   - unfinished tasks (`in progress`, `review`, `fix`) and the user says continue/resume or asks something that fits the feature → **resume** (step 5).
   - the request is new and unrelated → the batch closes: its digest entry, then `rule-checks.sh prune-archives $TEAM_STATE --close all` (`references/team-paths.md` §6). A second board (any `02_tasks*.md` but `02_tasks.md` and its log) or a `closing/` folder → the same, naming the running board for `all`. How it is committed: §6 there.
   - a follow-up on finished work ("only redo the design") → rerun only the affected phase or task.
4. **Plugin updated during a run** (a `/reload-plugins`, or this skill loaded from a newer version than the `TEAM_BIN` in the board notes): resolve `TEAM_BIN` again from the loaded skill, write it in the board notes, `SendMessage` it to every running agent and use it in later briefs.
5. **Resume**: bring the tree up to date first (`upstream` ▸), then read the board's Status and Rounds; after a pause each task goes on from its `## Paused` step; one marked `merged unfinished:` → `references/worktrees.md` §5. Each unfinished task gets a fresh developer briefed "continue T{id} from `$TEAM_WS/04_dev_T{id}.md`" (`ai-dev-team:implementation`, **Taking over**), or a fresh reviewer/qc for a pending verdict, which reads those notes and the task diff itself. Without a `resume:` note first read each open task's `## Hand-over`, else its last progress lines. This session's Phase 5 `runId` in `$TEAM_WS/run_meta.json` → `resumeFromRunId`.
6. **After a context summary**, before the next spawn, decision, board change or message: read this file again (`$TEAM_BIN/../../dev-team/SKILL.md`), resolve `TEAM_BIN` from the installed plugin (never from the summary), read `$TEAM_STATE/user-rules.md`, the board notes and the `decisions.md` entries still `proposed`. What the user approved and what still waits on the user comes from the board and `decisions.md`, not the summary's wording; a plan drafted but not approved stays unbuilt.
7. **Hand-off for a context clear**:
   - Past ~250k tokens under the `ai-dev-team` launcher (`AI_DEV_TEAM_LAUNCHER=1`) start no new task or Phase 5, only the review, qc or due fix round of a task in work (`resumeFromRunId` passes: no other session can resume it). Without the launcher spawning goes on. Past ~320k no spawn passes.
   - End the open fix rounds first and hand off at the first turn end with no agent running: board updated, work committed where allowed, one `resume:` note that is enough to act on (`references/hand-off.md` §1).
   - The launcher starts the fresh session when the last message opens with `🔄`, hang-up mode too. Otherwise the user types `/clear`, then `/ai-dev-team:on continue`; an away user is not asked (step 6). The new session starts light (§2 there) and keeps the `phase0:` line.

## Phase 1 — Profile (leader)
Follow `ai-dev-team:project-profiling`; the profile goes to `$TEAM_STATE/project-profile.md`. A greenfield repo still gets the budget.

## Phase 2 — Spec, Phase 3 — Plan
On a route with Phase 2 or 3, read `references/plan-phases.md` before the first step, and again at a user reply that changes scope or direction.

## Phase 4 — Build loop
Agents talk only to the leader, and only the leader starts agents (`BASE-18`). Handover lives in files (task notes, the board, the rulings ledger). Each agent's first message lists its tools; one missing a tool it needs is restarted, or the leader does that step.

The board has its `Planned:` line before the first build (`technical-design`, board template). For each task in dependency order (Status and Rounds updated as you go):
1. **Build** → a fresh `developer` for every new task, told its side (`Owner`), even when an earlier one "knows the code"; verifiers never carry over to another task either. Wait for `DONE` / `SPLIT` / `BLOCKED`, apply the DONE gate (`references/gates.md`).
   - **Prepare qc**: in the same message, for a task that is not single-verifier, its `qc` in **prepare** mode within `max_verifiers`. It writes the check set (`COST-19`: harness, e2e specs, flows for every `AC-n` and measured UI check) under `$TEAM_WS/qa-artifacts/T{id}/` from the spec, contract and UI spec, runs nothing against unfinished code and ends its turn; at `DONE` it is resumed (`SendMessage`) with "QC T{id}". A qc that writes e2e specs first writes the test plan; at `PLAN_READY` the task's reviewer reviews it in Plan review mode, at most two rounds, then adjudication, until `PLAN_PASS` (`ai-dev-team:qa-verification` → `references/e2e-quality.md` §2). A task that gets no qc now has the note `- HH:MM T{id} single-verifier: <reason>` or `… no qc slot: <reason>`, a light-tier run `- HH:MM route: light tier` (guard).
   - **Task diff**: with commits approved, each task is committed at its developer's `DONE`, before its verifiers start (`BASE-24`). Otherwise run `$TEAM_BIN/rule-checks.sh task-base T{id}` right before the developer starts and give the reviewer `task-diff`.
   - **Threat model first**: a task tagged `security`, or one that implements authentication, authorization or data access, starts only once its `SEC-n` are on the board row; others may start meanwhile.
   - **Relaxing a dependency**: a task may start before one it depends on is `done` only when it consumes nothing that task's review could change (tokens, class names, contracts, hooks, build output); edit its `Depends` cell first: `T1 (relaxed: <reason>)`. **Never relaxed over shared files** (a stub entry file, a manifest, a lock file): it waits until that task is committed, or, when most of its work is in new files, starts with a brief that forbids the overlapping files until the leader sends "T{n} committed", with that list in the cell. A hook one task needs from another is a planned integration point, never added to a fix round.
   - **Fill the slots**: whenever a task starts or reaches `done`, start every ready task (dependencies `done` or relaxed, and **isolated** from the running ones) up to the caps, in the order of Resource budget **Priority**. When one event blocks a group (a design pick, a user answer), start each task it does not really affect. A ready task left waiting gets the reason in the board notes; one that predicts what another step will touch is checked against the files it changed as soon as it reports.
   - **Isolated** means no overlap in files (shared components, styles, language files, tests, build config, manifests, lists meta tests read, files a shared build step rewrites, the module-registration file of a new module), no shared built output, no shared data or environment one changes while the other checks it, and no task in review or fix, or uncommitted, on files the new one touches (light tier included). Compare the `files` cells first and note `parallel: T2 ∥ T3 — files disjoint`. Tasks that share a module, entity or test directory, a compile unit or a repository-wide guard run in sequence or each in its own worktree; read `references/worktrees.md` before the first worktree task, any merge back, branch move, install for the user or revert.
   - **Kit and shell tasks**: a task that changes what every screen renders (component kit, app shell, theme or tokens, shared layout helpers) is never open beside a screen task that renders it, worktrees included: it runs before they start or after the last is merged; a kit change a screen task needs now goes into that task's own row.
   - **Shared environment**: two agents never run steps that write the same environment at once (demo or test data, a seed run, files on the stack a check reads, a switched style), and no seed, reset, migration or deletion runs while a qc or browser check uses it. Code and unit tests go on in parallel. A brief never says to "ignore" another agent's writes.
   - **Contracts**: a server task and the client task that consumes its contract run together once the plan holds the contract in full (fields, types, errors, the client's build output and which task commits it; `ai-dev-team:technical-design` 6f); if not, the leader completes it first. A server task that must change it reports `BLOCKED` with the change; the leader updates the plan and tells every running client task in one message, and they adapt in their current round.
2. **Verify in parallel**, one message: a fresh `reviewer` (or the plan reviewer resumed; "Review T{id}": code + security + design QA as tags and packs require) and the task's qc resumed ("QC T{id}"; a fresh one only without a Prepare qc). Each rule has one verifier (`references/rule-packs.md` §2): contracts and measured UI checks are qc's, code, security and design conformance the reviewer's. Brief each with the task row, its sections, the task notes and its packs with must-read files.
   - **Single verifier**: a light-tier or small low-risk task (Model per role row, not high-risk) gets one fresh `qc` in **Verify T{id}** mode instead (diff read with `ai-dev-team:code-review-checklist`, checks in the same pass); a correctness or security finding it is unsure about gets one `reviewer` re-check of that question only.
   - Reviewers do not run suites; qc does not rerun the developer's tests. QC runs right after each task, never dropped or deferred (gates item 12; one walk for tasks that share a costly build, `COST-32`).
   - **On receiving a verdict**, before acting on it or telling the user, run the verdict gate of `references/gates.md` and note its result; a failing item sends the verdict back.
3. **Fix**
   - **What opens a round**: only blocker, major, critical and high; `QC_FAIL` defects and rule-check `fail`s are graded the same way (`ai-dev-team:code-review-checklist` → Severity; an unmet `AC-n`, `SEC-n`, `USER-n` or contract is at least major). Minors alone pass, listed. What joins a round and what reopens a task after it: `COST-30`.
   - **One fix request**: wait for the reviewer and qc verdicts and merge every issue, minors included, into one request to the same developer (by file group: **Agent context**). Round 1 may start with the review alone only when qc cannot see the edits (the task has its own worktree while qc checks a build or an earlier commit, or qc checks a snapshot copied out of the tree); qc's issues then join that round as an addendum. On a shared tree only a finding that makes qc's run impossible (build or main flow broken) stops it (`TaskStop`); it reruns on the final code (`BASE-46`).
   - **What, not how**: the brief gives the finding as the verifier wrote it, the expected behaviour and the test that goes red then green, never the leader's own recipe; a reviewer's fix is passed on as a suggestion. It carries `BASE-11`, `BASE-51` and, for a defect seen on the running app, the reporter's exact steps, widths, theme and input (`BASE-37`).
   - **Check first**: a finding about another task's files, or from a run older than that task's last round, is checked on the current tree (one file run or a `git diff` look) and closed when gone. An "accepted trade-off" under `references/plan-phases.md` Phase 2 step 4 goes to the user, not into the spec.
   - **Quick pass**: when no round opens and the project's rules require fixing minors: a quick pass, or they join the leftover batch (gates item 11). Quick pass = the same developer (a fresh one, where **Agent context** asks for it, on `sonnet`), only those findings and files, related tests, no sweep beyond the states touched; re-checked on the diff alone by the task's verifier (a sonnet reviewer for single-verifier tasks), without qc. Not a round; at most two per task, a third is a counted round with qc. A security finding of any severity is re-checked by the security reviewer that raised it (opus). On high-risk code (data deletion or overwrite, auth, money, concurrency) it changes behaviour only where the finding says; anything beyond a message, log or test is a counted round with qc.
   - **Re-check**: only by the agents that raised issues (`SendMessage`). A functional defect the review found in behaviour qc had passed also goes to the task's qc for that case only, and the case joins the qc brief of every later task that reads the same data. A qc finding the reviewer cannot reproduce is closed only by that qc, which replays its recorded steps once on the current build and confirms or withdraws it.
   - **No edits under a running verdict**: a change that comes up while a reviewer or qc works on the task (a merge, a sync, a new finding) waits for the next round, or the verifiers are stopped with `TaskStop` and started again on the new diff.
   - **Test oracles are not loosened by the leader**: a flake in a data-safety, security, money or access check is first a possible real defect. A weaker oracle needs the task's reviewer's written agreement that it still catches every defect class the check was added for, earlier rounds' findings included, and a `decisions.md` entry (`confirm-on-return` while the user is away).
   - **Rounds and model ladder**: count Rounds; **max 3** (one exception below). A round fails when a listed finding still fails; a new defect goes to the same developer. A `sonnet` task takes round 2 on a fresh `opus` developer after one failed round. After two, round 3 is the **escalation**: a fresh `developer` (`fable` if the run's Fable policy allows, `references/fable.md`, else `opus`) fixes the root cause found in notes and findings, with review and QC. A listed finding still fails → `blocked`, tell the user. A new defect in round 3's re-check gets no new row: a serious one gets round 4, any other is reported (`references/gates.md` item 11).
   - **`QC_BLOCKED`**: a local test-environment step the leader runs itself (`references/test-environment.md`); otherwise fix the environment or ask the user. Never `done` while qc is blocked (gates item 23).
4. **Done** when coverage holds; record `unverified` rule IDs on the board and this task's `fail`s in the ledger. Retire its agents and run `rule-checks.sh clean-task` at once (`COST-22`).
   - **Dropped task**: its rule IDs (`SEC-n`, `AC-n`, an audit it carried) move to another task or sign-off, or are listed as `unverified` in the board notes and the report.
   - **Late rows** exist only for a gates item 11 reason, noted on the board before their spawn. Majors found after the batch (sign-off, Phase 5) become one fix row per file group (`own row: leftover`), with review and qc; those left past the round limit get none.
   - **Ask once about local commits**: when about 5 `done` tasks sit uncommitted and the user has not decided, ask in plain text `Commit locally, one commit per task, no push?` and note the answer; a no is not asked again this run.
   - **Commits**: `BASE-7`, `BASE-24`; `rule-checks.sh staged-media` and `stray-team-files` run before each. A commit never includes the board's `pre-run changes`; staged ones: `references/phase0-identity.md` **pre-run changes**, before the first commit or merge.

**Model per role**: every spawn passes `model` from this table and the brief names it; another model needs its reason in the board notes before the spawn. A task the table puts on sonnet is never raised to opus for its size: split it, and only a part with real logic (state, data flow, money, access) goes to opus with its reason.

**High-risk** is a task that is
- tagged `security`; or
- server-side (`be`) and carries `ABUSE`, `LIFE`, `QUERY` or `SEC-n`, or touches auth, permissions, payments, data deletion (rows, or delete, trash, overwrite, move or rename of files on the user's disk), schema or migrations, concurrency (locks, races, queues) or money/quantity calculations; or
- client-side (`fe`) and stores credentials or tokens, decides where one is sent (headers, image or file hosts, redirects), decides access on the device, computes money or quantities, keeps data offline that the server would refuse, or carries a `SEC-n` about tokens or credentials. Showing data from the server's API with `LIFE`, `LIST` or `QUERY` alone is not high-risk.

| Work | Model |
|---|---|
| leader (the main session) | opus; the plugin cannot set it: on another model, recommend Opus once at the start of a run |
| developer — server task with a contract or logic; the wiring task that swaps a fake adapter for the real API client; UI design mode; any high-risk task | opus (default) |
| developer — client screen task that builds an approved design on a fake adapter; small low-risk task (about 3 files or fewer, one module, no new contract); light-tier task; template / theme pack, site template or theme (layout, styles, tokens only); `env` task; finish part of a screen task (goldens, design-source pairs, text-fit and touch checks, web build, compliance table; `technical-design` 6n) | `sonnet` |
| developer and reviewer — removal or clean-up with no new logic, unless what it removes guards access, security or data; content or data task (sample data, seed content, translations, fixtures, images, copy) without schema, logic, access or money code | `sonnet` |
| developer, reviewer or qc — Fable cases (`references/fable.md`), per the run's Fable policy | `fable` |
| reviewer — high-risk task, threat model, full audit, Phase 5 dimensions; Phase 5 verifiers of `critical`, `high`, `blocker` and every security finding | opus (default) |
| reviewer — Phase 5 verifiers of other `major` findings | `sonnet` |
| reviewer — any other task review | `sonnet`; an `uncertain` on a correctness question → one opus re-check of that question only |
| qc — per task, Verify (single verifier) and sign-off | sonnet (default) |

Haiku is not used.

**Effort per role**: every spawn also passes `effort` from this list, as part of this skill's instructions.
- `low`: content and data, `env`, removal or clean-up tasks, qc in prepare mode, a light sign-off.
- `medium`: server and API-wiring tasks not under `high`, client screen tasks on a fake adapter, light-tier and small low-risk tasks, qc per task, single-verifier qc, sonnet task reviews.
- `high`: `security_sensitive` or high-risk tasks, UI design, opus reviews, threat models, Phase 5, escalations.
- `max`: only a full security audit.
- A fix round keeps its task's effort, one step higher from round 2.

**Fable policy**: never the leader's own pick; the user sets it once per run (`auto`, `ask` or `never`): `references/fable.md`.

**Project agents**: implementer agents the project ships for an area (`.claude/agents/`) may build that area's tasks instead of `developer`, on their file's model unless this table needs higher, under the same Brief skeleton (naming the plugin's report format), notes, compliance table, reviews, qc and gates.

**Progress to the user** (in their language, short): every progress message and every answer to "where are we" opens with one board line — `planned 6/9 · born 3 · fixes 1/2 · running M2, T3 · waiting: sign-off, T5 (shared files with T3) · next: Phase 5 · ETA ~14:40`.
- `born` counts `own row:` rows other than `split` and `user`; other born work counts as fixes. Only `done` tasks count as done; a reopened one is running again. Every unfinished task appears, running or waiting with its reason, until done or cancelled.
- Post it when a task starts or reaches `done`, at each checkpoint that changed it, and after about 20 minutes without news. No message for an agent waiting on its own background command or an unchanged board line: end the turn silently.
- Times in notes, decisions and messages come from `date +%H:%M` run at that moment (`- $(date +%H:%M) …` in an unquoted heredoc); the guard denies a time ahead of the clock.

**Growth brake**: born rows over a quarter of the planned ones (at least 3), or elapsed time over 1.5 × the first ETA → tell the user count and cause in that turn; from then on open only `blocker`, `security`, `data`, `money`, `other side` and `user` rows, listed majors in one last batch, the rest in the report; a confirmed blocker or major the run caused is always fixed; away, apply it without asking.

**Finish estimate**: the message that dispatches the first tasks after the plan gate, or continues a plan on resume, gives the ETA in the form of `COST-35`; every phase closes with that line. Recompute it when a task reaches `done`, is blocked, added or past its due time, when a fix round or escalation opens, or when real times drift; a move of ~5 minutes or more is told as `ETA updated: ~15:20 (was ~14:40) — <reason>`.

**User trying a blocked feature**: when a queued task would unblock what the user is trying, say so and offer to move it up, or give its estimated start.

**Questions to the user**: AskUserQuestion blocks the leader, so use it only when nothing else can run, for ambiguous words, or for the up-front questions of an unattended run. Otherwise ask in plain text, first line after the board line `Needs your decision: …` in the user's language, list it as `waiting on user: <item>` and keep dispatching. While it is open, every progress message repeats it there in full (what is asked, the options, what waits on it).
**Interrupted calls are not refusals**: a call that returns "the user doesn't want to take this action" as a new user message arrives was interrupted. Handle the message, then issue the call again unless the message is about it; never say "you refused" or hold work back. When the interruption carries no words for the leader (`<bash-input>`, a local slash command's output, a bare `[Request interrupted by user]`), issue the calls again without asking and say so in one line. Only a rejection with no new message is a refusal; then ask about it.

**Agent context**: a fix round, quick pass or re-check goes to the task's own agent by `SendMessage` while its context is under ~200k tokens; a fresh one only past that, after `HANDOVER`, when it is gone, or when the model ladder or escalation asks for it.
- Replace an agent at ~250k tokens, a `developer` at ~290k (project agents ~250k): one that returns `HANDOVER T{id}` (guard, `COST-16`) is replaced by a fresh one of the same model (a proof-only part aside) briefed from its notes, the round count unchanged.
- **Split what is left**: after a `SPLIT T{id}` or a task's first developer `HANDOVER`, before the next spawn, into parts with disjoint files, side by side where possible. The proof set is its own part (`sonnet` without new logic). After `SPLIT` the finished part passes the `DONE` gate as T{id}; after `HANDOVER` the first part keeps T{id}. The others become `own row: split` rows (gates item 11). A fix round gets no rows: findings in more than about three file groups, or what its hand-over leaves, go to developers with disjoint files on the task's row, in the same round. Each writes under its own `## Round n — <group>` heading in the notes; the last to finish updates the shared tables.
- At a checkpoint, send the notes request at the `NOTES` flag of `agent-context`; an agent past ~120 turns in one round gets one `COST-8` reminder.

**Test cost**: every developer brief carries `COST-26`. When the profile records `tests: none`, say so in the brief: evidence is the reproduction steps and command output the criteria need; the plan adds a test-runner task when the user agrees.
**Unowned reds**: a `not mine` failure, or one said to fail on the main branch too, is run once by the leader on the main tree (that single file) as soon as it is reported. Still red → an owner the same hour: a quick pass or fix round of the task whose commit broke it (`git log` on the test's subject files), else the leftover batch, plus a `known-red: <file> — until T{id}` board line. Not red there → back to the reporting task.

**Before the user tries anything** ("open it for me", "how do I test this"), qc has walked the main flow on the stack `app_start` starts, not only on an e2e stack with fakes, or the leader says plainly that nobody has run it there yet. Sign-off includes that walk.

**Sign-off**: after the last task is confirmed, **one** `qc` in sign-off mode, full, or light when the run had only light-tier tasks (`references/resource-budget.md` §5).
- Once every server (`be`) task is merged, the server dimensions of Phase 5 (correctness, security) and the server's full suite run on that commit while client tasks continue, unless a client qc is using the same environment.
- The rest of Phase 5 may start as soon as every task is merged, on that commit, beside sign-off and a planned golden re-baseline. Its fix tasks start after sign-off reports.

## Phase 5 — Final review (Workflow)
Once per sitting over the whole diff (`COST-29`): on feature, greenfield and mobile routes only when the board has **4 or more tasks**, any task is tagged `security`, or the spec is `security_sensitive`; always on the review-only route; on a bug route when the fix touches security. When it runs, read `references/plan-phases.md` → Phase 5 first. Skipped → say so in the report.

## Phase 6 — Report (to the user, in their language)
- It opens with `🏁`. Decisions taken while the user was away come first, then what was built, files changed, test/QC results with real numbers, review outcome (confirmed fixed / uncertain / minor), rule compliance (`unverified` IDs, rules that failed in two or more tasks), every agent that ran on Fable, anything skipped or blocked and why, the real total time next to the first ETA (`COST-35`) and the run's cost (`COST-40`).
- Before it, once no agent runs (guard-checked): `$TEAM_BIN/team-browser.sh stop` if the run used the team Chrome (`COST-5`), the digest entry of a finished batch, `rule-checks.sh end-clean <repo> --fix` (`COST-22`), and last, after the last commit, `$TEAM_WS/pre-run-staged.txt` restaged once if it exists.
- A failed leader step is fixed on the next allowed route (`BASE-34`), never handed to the user. No commits unless the user asks; messages English, imperative, no AI attribution (`BASE-7`).

## Data passing
Files in `$TEAM_WS/`: those of the Team table, `01_spec.md`, `02_plan.md` (or a link to the superpowers plan), `02_tasks.md`, `rule-violations.md`, `06_final_review.json`. Messages carry verdicts and short summaries; details live in files.

## Error handling
| Situation | Action |
|---|---|
| Agent fails once | Retry once with the same input. Fails again → continue without it and record the gap in the report. |
| Usage limit, auth expired, permission denied | Do not retry. Write `$TEAM_WS/gaps.md`, keep the board's Status/Rounds current, report to the user (with the reset time if known); the next "continue" resumes from Phase 0. After `/login`, check each agent started before it and brief a fresh one from its notes for any that stopped. |
| Agent unresponsive | `SendMessage` a status ping and re-send the instruction. Still stuck → a fresh agent of the same type briefed from the notes. |
| Agent finished without a report, or waiting on a hung command | Stop the hung process, then resume the agent or brief a fresh one from its notes; record the hang in the notes so the next agent splits or fixes that step. |
| Repo has no tests / lint / type-check | Profile records `tests: none` etc.; rules that need them are `n-a` with that reason; offer a task that adds them. |
| Workflow agent returned null | Report missing dimensions; resume with `resumeFromRunId`. |
| Conflicting findings | Keep both with sources; ask the user only if it changes behavior. |
| Task `blocked` at the round limit | Stop dependent tasks, report the root cause. |

Expected normal and error flows: `references/test-scenarios.md` (only when changing or evaluating this skill).
