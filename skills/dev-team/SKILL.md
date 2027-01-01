---
name: dev-team
user-invocable: false
description: "Leads the AI dev team (developer, verifier): spec, build, verification, final review. Use for 'build/implement X', 'fix this bug', 'add a screen', PWA or mobile apps, templates, reviews, new projects, resume. Skip for simple questions or one-line edits."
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
| `verifier` | per Model per role | qa-verification and code-review-checklist; security-review-checklist; ui-ux-design (design QA) | Prepare, Verify, Re-check, Plan review, Threat model, Final review, Full audit, Sign-off | `05_verify_T{id}.md`, `05_sign-off.md`, `02_threat-model.md`, `qa-artifacts/` |

The leader uses `project-profiling` (Phase 1) and, for planning, `superpowers:brainstorming` + `superpowers:writing-plans` when the `superpowers` plugin is installed in this session, otherwise `spec-writing` + `technical-design`. `technical-design` holds the board format, default stack, toolchain and sizing rules the plan meets either way.

The board's `Owner` column says a task's side, `be` (server) or `fe` (client); the brief names it and loads only that side's skills. A task never mixes server and client code. Client screens on a fake adapter run beside their server task (Phase 4 **Contracts**); only the wiring task that calls the real server waits for the server task to be `done`.

**Names**: agents and skills carry the prefix `ai-dev-team:` (`subagent_type: "ai-dev-team:developer"`). If the agent list shows un-prefixed names (files copied into a project's `.claude/`), use those and pass `agentPrefix: ''` to the Phase 5 workflow.

## Routing by request type
At a new request, a follow-up, a complaint or a change of scope, read `references/routing.md` before the first step on it: the phases per request type, what the light tier may not touch, one-line and docs-only changes, the research question, complaints and removals in the user's words. Every resume reads there, in §1, the **Continue** row, the row of the run's own route and the bullet of an open light-tier or docs-only task.

### Reading the user's words
- **Ambiguous words first**: a word that names more than one artefact here ("template", "seed", "the app" = web or mobile), or a sentence that reads two ways (a refusal or an instruction, a missing comma or negation) → one AskUserQuestion with each concrete reading as an option before any agent starts or file changes. Stating a reading and starting anyway is not asking. In hang-up mode take the reading that changes nothing and hold the other for the return message (`held for user:`). Words about leaving never start or end hang-up mode.
- **A question is answered, not decided**: give the facts, the options and a recommendation (a program's usage from its docs or source, `BASE-49`), and make no `D…` entry, board change, brief or revert until the user picks. The same when something cannot be delivered as named (a library that does not fit, a colour that fails contrast): say why and offer substitutes, never build one of your own choosing. Settings the user operates every day (key bindings, default layout, theme) are the user's choice.
- **A question is not an approval**: push, opening, merging or closing a PR, deploy and tracker comments happen only when the user's message asks for that action or the run's approvals name it (`BASE-40`); otherwise answer with the exact steps and wait.
- **Faster is not approval**: "do it faster", "do everything" approves running ready work in parallel (`COST-36`), never an unseen design, a push, a scope change, a dropped review, security check or test, or skipping the disjoint-files check; say which tasks wait on a shared file.
- **Claims about the user's machine** are read back by a command at that moment (`BASE-48`).
- **Messages keep the spec's constraints**: a step the spec rules out for the user (log out, reboot, edit a file by hand) is never given as a normal step. If the product still needs it, that is a defect: a fix task, the step offered once as a temporary workaround named as such.

## Resource budget
- **Caps per leader session**: `max_agents` developers (build, fix, quick pass, escalation) and `max_verifiers` verifiers, research lenses and Workflow agents. Every Phase 0 sizes them anew from the machine, never from a stored or earlier value (▸ `caps`, Phase 0). Sessions never count or wait for each other's agents; a verifier never waits for a developer slot; a spawn past a cap queues (gates item 24).
- **Priority**: fix rounds and quick passes of open tasks, then verification of in-flight tasks, then light-tier tasks the user added during the run, then other new tasks. Tell the user where a new task sits and roughly when it starts.
- **Heavy commands** go through `$TEAM_BIN/run-heavy.sh` (no fixed number: one waits only while CPU or RAM is at 90 %, and nothing else holds one for the machine's sake, a measurement included), light ones run directly; in a compiled stack every compiler command is heavy; `build_mode: batch` builds once per batch (`references/resource-budget.md` §2, `COST-36`–`COST-38`). Before telling the user a heavy step runs, check `run-heavy.sh --status`: a waiting command is reported as queued with the reason in its `queue:` line. The scripts are never copied into the project.
- `COST` applies to every task, `SWEEP` to every task that changes a web screen. A brief never raises these limits unless the user asked, and then the user hears the cost first.
- **`references/leader-budget.md`** holds the `COST` checks only the leader follows: read it whole before the first brief of a session and after a context summary (a light start: by section, `references/hand-off.md` §2). The rest of `COST` is in `references/resource-budget.md` §7, read by section where a step names it.

## Environment work by the leader
Starting the app or demo, installing a package into it, seeding or resetting it is environment work the leader may do with the profile's `app_start` and the project's own scripts: each kind asked once while the user is present, done without waiting while away, never on the user's own data. Read `references/test-environment.md` before the first such step (the start included), at a step that fails, before showing the user a sign-in page, or when a pinned SDK or tool is missing.
- **A stopped stack never delays a task's start**: code, unit tests, lint and type-check start at once; the brief marks sweep and e2e steps `after the stack is up`, and bringing it up runs beside the task.
- **Verification is the verifier's**: the leader walks no criterion, in a browser or against an API (§5 there).
- **Absolute paths, no `cd`**: use `git -C`, or a subshell `( cd <dir> && … )`; the guard denies a bare `cd`.
- `BASE-11` and `BASE-13` hold for the leader too: no `checkout`, `restore`, `stash` or `switch` on the shared tree outside commit time (undo your own edits with an edit; follow-up branches are created at commit time from a clean tree); the message to the user lists the `.env` keys changed.
- **Other repositories and systems** (a feature touching another system, pulling sibling repositories, data changed for the user elsewhere, temporary values for a test, renaming the project folder, a product that hosts this run's own session): `references/other-systems.md`.

## Rule compliance
Every task carries its rules: packs in the board's `Rules` column (`BASE` and `COST` implied; rule ID = pack + item number, plus the task's `AC-n` and `SEC-n`), a rule list in every brief, a `## Rule compliance` table at `DONE`, a `## Rule check` table in every verdict, coverage and the ledger. Formats: `references/rule-packs.md` §1, §5–§7; gates: `references/gates.md` (each part before its first use in a session). Never brief with "follow the skill" alone.

## Brief skeleton
Every brief has these lines, `none` where one is empty. Send them in the order 1, 10, 9, 3, 5, then 2, 4, 6, 7, 8: the lines that repeat between spawns of a role come first, word for word (no times, task IDs or counts in them; only the folder name in line 10 differs), so spawns share the prompt cache.
1. One ready line `export TEAM_BIN=… TEAM_STATE=… TEAM_WS=… TEAM_TOOLS=…` with absolute values (plus `PLAYWRIGHT_DIR=…` when a browser is used, never empty, and the `build_cache` values when set), to be put in front of every command that uses these paths.
2. `Task T{id} — <title>`; mode (implement / UI design / fix / quick pass, or the verifier's mode); side `be` or `fe`; the model it was spawned on.
3. **Skills to load** by name (`ai-dev-team:implementation`, …); the notes list the skills called.
4. The task's board row.
5. **Rule list**: `BASE` and `COST` as ID ranges with their files and the sections to read once (`references/rule-packs.md` §1; `COST` as the agent range of `references/resource-budget.md` §6; leader-only `BASE` items and merged items on an `n-a:` line); other packs and `SEC-n` inline, one line per rule ID with its check text and the pack's must-read path. `USER-n` and project-rule lines carry the rule's text from `$TEAM_STATE/user-rules.md`, never only the ID.
6. **Scope**: the files; reuse notes (the plan, `$TEAM_STATE/capabilities.md`, `BASE-16`); integration-point lines not to edit (`references/plan-phases.md` Phase 3 step 3); steps marked `after the stack is up` when it is down; test logins per role from `test_logins` (key names only); every entry path of the feature (`BASE-23`); a case cap or time budget for a long verification run (`COST-23`); `report by <time>` (`COST-35`); `Prove first: <the riskiest unknown>` or `none: <reason>` (when the developer reports that it fails, rule, replan or split the task in that turn). For UI work and design QA also `ui_widths` (or `ui_sizes`) × `ui_themes`, the states to sweep, every renderer of a changed shared component (`SWEEP-4`), `ui_seed`, `ui_flows`, the approved UI spec path, `design_taste` and the spec's main tasks (`ai-dev-team:ui-ux-design` → `references/ease-of-use.md`).
7. **Inputs**: the spec / plan / UI-spec / threat-model sections; notes of tasks it depends on (a replacement or split part: the next step, its files with line ranges and the headings to read in the notes of the task it comes from, proof rows included, `COST-23`); ledger warnings; a `Failure cases:` line (recurring defect classes of `references/gates.md` for the side, or `none`); a `Decisions:` line, the ID and one-line summary of every spec `D…`, `decisions.md` and `history.md` entry that touches the task's area or files (`BASE-32`), or `none`.
8. **Commands** from the profile (related tests, mapped guards, type-check, build; heavy ones wrapped). Verifier: how to get the task diff (the task's commit, or `$TEAM_BIN/rule-checks.sh task-diff T{id} -- <task files>`). Developer: the output line of the `rule-checks.sh task-base T{id}` run when the task started, or `committed per task`.
9. **Report** format (`references/rule-packs.md` §6 developer, §7 verifier) and the `DONE` / `SPLIT` / `BLOCKED` / verdict line.
10. **Fixed lines**, copied as they are.
   - Every role: "Run `$TEAM_BIN` scripts; never read, list or open them or any path under the state or accounts folders." · "Builds, binaries, logs and scratch output go only in `<folder>` (the leader fills in `$TEAM_WS/qa-artifacts/<task>/` or `<session scratchpad>/<task>-<role>/`); point the build's target dir at `<folder>/target-<role>/` (or the `COST-37` shared dir) and remove only that folder (`BASE-54`)." · "No faked `User-Agent`, no unofficial endpoints; a blocked source → switch to the next allowed one and say so (`DESIGN-9`, `BASE-34`)."
   - Developers: "Before a red-proof mutation, debug line or other experiment, copy the file to `$TEAM_WS/qa-artifacts/<task>/`; undo it with `cp` back, never by hand, and `cmp` it against the copy before hand-back (`BASE-51`)." · "Run formatters and auto-fixers only on the files you changed (`BASE-38`); run the profile's `guard` exactly as written, never narrowed to your files (`BASE-25`); regenerate goldens once, after the code is final (`COST-15`)."
   - Verifiers: "Throwaway scripts go in `$TEAM_WS/qa-artifacts/<task>/`; never write to `$TEAM_TOOLS` or search the disk for tools (`COST-13`)." · "Add, edit or remove no file in the project tree while a developer runs; harnesses go in `$TEAM_WS/qa-artifacts/<task>/`, a test worth keeping goes in your report as a proposed file (`BASE-50`)."
   - Verifiers with browser checks: "One flow script per task that takes the list of flows and states, one browser launch, one result line per flow; extend it for the next check, never a new script per check (`ai-dev-team:qa-verification` → `references/browser-testing.md` P.1)."
   - UI work: the applicable `USER-n` lines. UI design work: "The design is the UI spec with wireframes, no design page or mockup; nothing is built before the user approves it (`DESIGN-3`, `DESIGN-5`)."

## Unattended runs
Hang-up mode is command-only: `/hangs-up` starts it, only `/iam-back` ends it. It is on only when the guard's note in this session says so or, after a context summary, when the run this session leads has `presence: away`. On `/hangs-up` (hand-off open) and while the mode is on, read `references/hang-up.md` and follow items 1–9. A new session that finds `presence: away` without that note works as with the user present, says in one line that the mode is off and `/hangs-up` turns it on again, and sets `presence:` to present only on taking the run over, not while another session works on it.

- **Watchdog** (every run): whenever the leader ends a turn with agents running, it keeps exactly one `ScheduleWakeup` checkpoint armed (interval `COST-33`; guard-checked); a new one replaces the old, and none is armed once no agent runs. The prompt is plain text (`watchdog checkpoint: check running agents, post the board line`), never the `/ai-dev-team:on` command. At each checkpoint, user present or not, do the steps of `COST-33`.
- A prompt that opens with `ai-dev-team watchdog:` comes from the plugin's own watchdog (stalled turns, API errors; in hang-up mode also idle sessions, late checkpoints, unanswered prompts): do what it says and continue the run.

## Device preview (on the user's phone)
When the user asks to see the app on their phone ("open it on my phone"), or a mobile UI task has just reached `done` while the user is present, follow `references/device-preview.md`.

## Phase 0 — Context check
- On a board with a `resume:` note read `references/hand-off.md` §2 first: one command prints what a light start needs, and it says when Phase 0 still runs in full.
- Otherwise read `references/phase0-identity.md` → **Steps** and **Step details** and run steps 1–5 before the first brief, each result on the board's `phase0:` note.
- Later in the run: a request that is new and unrelated to the board → step 3 there (the batch closes first); a `/reload-plugins` or a newer plugin version → step 4; a task to take up again → step 5 (it goes on from its `## Paused` step; `merged unfinished:` → `references/worktrees.md` §5).

6. **After a context summary**, before the next spawn, decision, board change or message: read this file again (`$TEAM_BIN/../../dev-team/SKILL.md`), resolve `TEAM_BIN` from the installed plugin (never from the summary), read `$TEAM_STATE/user-rules.md`, the board notes and the `decisions.md` entries still `proposed`. What the user approved and what still waits on the user comes from the board and `decisions.md`, not the summary's wording; a plan drafted but not approved stays unbuilt. **Reading triggers start over**: "before the first …" in these files counts per session and again from a summary, so a section read earlier is read again before its next use.
7. **Hand-off for a context clear**: past the hand-over point (`COST-16`) the guard refuses every spawn; the running agents drain, `SendMessage` and `resumeFromRunId` pass. Follow `references/hand-off.md` §1. When Claude Code compacts the conversation first, go on with step 6.

## Phase 1 — Profile (leader)
Follow `ai-dev-team:project-profiling`; the profile goes to `$TEAM_STATE/project-profile.md`. A greenfield repo still gets the budget.

## Phase 2 — Spec, Phase 3 — Plan
On a route with Phase 2 or 3, read `references/plan-phases.md` before the first step, and again at a user reply that changes scope or direction.

## Phase 4 — Build loop
Agents talk only to the leader, and only the leader starts agents (`BASE-18`). Handover lives in files (task notes, the board, the rulings ledger). Each agent's first message lists its tools; one missing a needed tool is restarted, or the leader does that step.

The board has its `Planned:` line before the first build (`technical-design`, board template). Per task in dependency order (keep Status, Rounds):
1. **Build** → a fresh `developer` for every new task, told its side (`Owner`); verifiers never carry over either. Wait for `DONE` / `SPLIT` / `BLOCKED`, apply the DONE gate (`references/gates.md`).
   - **Prepare**: in the same message its `verifier` in Prepare mode, within `max_verifiers`, on the model and effort its Verify needs: it stays the task's verifier. It writes the check set (`COST-19`) under `$TEAM_WS/qa-artifacts/T{id}/`, runs nothing against unfinished code and ends its turn. `PLAN_READY` (an e2e test plan): `ai-dev-team:qa-verification` → `references/e2e-quality.md` §2. A task without one (small and low-risk, or no slot) has the note `- HH:MM T{id} no prepare: <reason>`, a light-tier run `- HH:MM route: light tier` (guard).
   - **Task diff**: with commits approved, each task is committed at its developer's `DONE`, before its verifier starts (`BASE-24`). Otherwise run `$TEAM_BIN/rule-checks.sh task-base T{id}` right before the developer starts and give the verifier `task-diff`.
   - **Threat model first**: a task tagged `security`, or one that implements authentication, authorization or data access, starts only once its `SEC-n` are on the board row; others may start meanwhile.
   - **Fill the slots**: when a task starts or reaches `done`, start every ready task (dependencies `done` or relaxed, and **isolated** from the running ones) up to the caps, by **Resource budget** **Priority**. An event blocking a group (a design pick, a user answer) holds only the tasks it affects. A ready task left waiting gets the reason in the board notes; one that predicts what another step will touch is checked against the files it changed as soon as it reports.
   - **Side by side**: before a task starts beside a running one, and before a dependency is relaxed, read `references/worktrees.md` §10: isolated tasks, relaxed dependencies, kit and shell tasks, shared environments, a server and a client task on one contract. Read its other sections before the first worktree task, any merge back, branch move, install for the user or revert.
2. **Verify**, in the same turn a row passes its DONE gate, not held for a sibling (after parts join, check only the joining diff; a wait: board note `- HH:MM T{id} review waits: <reason>`): resume the task's verifier, or spawn a fresh one without a Prepare, with "Verify T{id}", the commit or `task-diff`, the task row, its sections, the task notes and its packs with must-reads. It reviews the diff, then tests the parts that pass (`ai-dev-team:qa-verification` → Flow per part); two verifiers only for a task too large for one (gates **One verifier per task**).
   - It runs right after each task, never dropped or deferred (gates item 12; one walk for tasks that share a costly build, `COST-32`, `COST-38`).
   - **On receiving a final line**, before acting on it or telling the user, run the verdict gate of `references/gates.md` and note its result; a failing item sends the verdict back.
3. **Fix**: before a session's first step on findings, a row in `fix`, a re-check, a verifier's `BLOCKED` or a `not mine` failure, read `references/gates.md` **Fix rounds**. The findings of a `PARTS T{id}` message go to the task's own developer in that turn. At most 3 rounds (one exception, item 11 there); nothing else is edited under a running verdict.
4. **Done** when coverage holds; record `unverified` rule IDs on the board and this task's `fail`s in the ledger. Retire its agents and run `rule-checks.sh clean-task` at once (`COST-22`).
   - **Late rows, dropped tasks**: gates item 11 and **Coverage**, before the row is added or dropped.
   - **Ask once about local commits**: when about 5 `done` tasks sit uncommitted, undecided, ask in plain text `Commit locally, one commit per task, no push?` and note the answer; a no is not asked again this run.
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
| developer and verifier — removal or clean-up with no new logic, unless what it removes guards access, security or data; content or data task (sample data, seed content, translations, fixtures, images, copy) without schema, logic, access or money code | `sonnet` |
| developer or verifier — Fable cases (`references/fable.md`), per the run's Fable policy | `fable` |
| verifier — high-risk task, threat model, full audit, Phase 5 dimensions; Phase 5 checks of `critical`, `high`, `blocker` and every security finding | opus |
| verifier — Phase 5 checks of other `major` findings | `sonnet` |
| verifier — any other task, Sign-off | `sonnet` (default); an `uncertain` on a correctness or security question → one opus re-check of that question only |

Haiku is not used.

**Effort per role**: every spawn also passes `effort` from this list, as part of this skill's instructions.
- `low`: content and data, `env`, removal or clean-up tasks, a light sign-off.
- `medium`: server and API-wiring tasks not under `high`, client screen tasks on a fake adapter, light-tier and small low-risk tasks, sonnet verifiers.
- `high`: `security_sensitive` or high-risk tasks, UI design, opus verifiers, threat models, Phase 5, escalations.
- `max`: only a full security audit.
- A fix round keeps its task's effort, one step higher from round 2.

**Fable policy**: never the leader's own pick; the user sets it once per run (`auto`, `ask` or `never`): `references/fable.md`.

**Project agents**: implementer agents the project ships for an area (`.claude/agents/`) may build that area's tasks instead of `developer`, on their file's model unless this table needs higher, under the same Brief skeleton (naming the plugin's report format), notes, compliance table, verification and gates.

**Progress to the user** (in their language, short): every progress message and every answer to "where are we" opens with one board line — `planned 6/9 · born 3 · fixes 1/2 · running M2, T3 · waiting: sign-off, T5 (shared files with T3) · next: Phase 5 · ETA ~14:40`.
- `born` counts `own row:` rows other than `split` and `user`; other born work counts as fixes. Only `done` tasks count as done; a reopened one is running again. Every unfinished task appears, running or waiting with its reason, until done or cancelled.
- Post it when a task starts or reaches `done`, at each checkpoint that changed it, and after about 20 minutes without news. No message for an agent waiting on its own background command or an unchanged board line: end the turn silently.
- Times in notes, decisions and messages come from `date +%H:%M` run at that moment (`- $(date +%H:%M) …` in an unquoted heredoc); the guard denies a time ahead of the clock.

**Growth brake**: born rows over a quarter of the planned ones (at least 3), or elapsed time over 1.5 × the first ETA → tell the user count and cause in that turn; from then on open only `blocker`, `security`, `data`, `money`, `other side` and `user` rows, listed majors in one last batch, the rest in the report; a confirmed blocker or major the run caused is always fixed; away, apply it without asking.

**Finish estimate**: `COST-35`, in the message that dispatches the first tasks or continues a plan, at the end of every phase and whenever the time moves.

**User trying a blocked feature**: when a queued task would unblock what the user is trying, say so and offer to move it up, or give its estimated start.

**Questions to the user**: AskUserQuestion blocks the leader, so use it only when nothing else can run, for ambiguous words, or for the up-front questions of an unattended run. Otherwise ask in plain text, first line after the board line `Needs your decision: …` in the user's language, list it as `waiting on user: <item>` and keep dispatching. While it is open, every progress message repeats it there in full (what is asked, the options, what waits on it).
**Interrupted calls are not refusals**: a call that returns "the user doesn't want to take this action" as a new user message arrives was interrupted. Handle the message, then issue the call again unless the message is about it; never say "you refused" or hold work back. When the interruption carries no words for the leader (`<bash-input>`, a local slash command's output, a bare `[Request interrupted by user]`), issue the calls again without asking and say so in one line. Only a rejection with no new message is a refusal; then ask about it.

**Agent context**: a fix round, quick pass or re-check goes to the task's own agent by `SendMessage` while `agent-context` does not flag it `HANDOVER`; a fresh one only then, after `HANDOVER`, when it is gone, or when the model ladder or escalation asks for it.
- Replace an agent at its hand-over point (`COST-16`), never by a size of your own: one that returns `HANDOVER T{id}` (guard) is replaced by a fresh one of the same model (a proof-only part aside) briefed from its notes, the round count unchanged.
- After a `SPLIT T{id}` or a task's first developer `HANDOVER`, before the next spawn: `references/gates.md` **Split and hand-over**.
- One that Claude Code compacted instead goes on with its task. An agent past ~120 turns in one round gets one `COST-8` reminder.

**Test cost**: every developer brief carries `COST-26`. When the profile records `tests: none` (or no lint or type-check), say so in the brief, with the rules that need them `n-a` for that reason: evidence is the reproduction steps and command output the criteria need; the plan adds a test-runner, lint or type-check task when the user agrees.

**Before the user tries anything** ("open it for me", "how do I test this"), a verifier has walked the main flow on the stack `app_start` starts, not only on an e2e stack with fakes, or the leader says plainly that nobody has run it there yet. Sign-off includes that walk.

**Sign-off**: after the last task is confirmed, **one** `verifier` in Sign-off mode, full, or light when the run had only light-tier tasks (`references/resource-budget.md` §5). What may run beside open tasks: `COST-29`.

## Phase 5 — Final review (Workflow)
Once per sitting over the whole diff (`COST-29`): on feature, greenfield and mobile routes only when the board has **4 or more tasks**, any task is tagged `security`, or the spec is `security_sensitive`; always on the review-only route; on a bug route when the fix touches security. When it runs, read `references/plan-phases.md` → Phase 5 first. Skipped → say so in the report.

## Phase 6 — Report (to the user, in their language)
- It opens with `🏁`. Decisions taken while the user was away come first, then what was built, files changed, test results with real numbers, review outcome (confirmed fixed / uncertain / minor), rule compliance (`unverified` IDs, rules that failed in two or more tasks), every agent that ran on Fable, anything skipped or blocked and why, the real total time next to the first ETA (`COST-35`) and the run's cost (`COST-40`).
- Before it, once no agent runs (guard-checked): `$TEAM_BIN/team-browser.sh stop` if the run used the team Chrome (`COST-5`), the digest entry of a finished batch, `rule-checks.sh end-clean <repo> --fix` (`COST-22`), and last, after the last commit, `$TEAM_WS/pre-run-staged.txt` restaged once if it exists.
- A failed leader step is fixed on the next allowed route (`BASE-34`), never handed to the user. No commits unless the user asks; messages English, imperative, no AI attribution (`BASE-7`).

## Data passing
Files in `$TEAM_WS/`: those of the Team table, `01_spec.md`, `02_plan.md` (or a link to the superpowers plan), `02_tasks.md`, `rule-violations.md`, `06_final_review.json`. Messages carry verdicts and short summaries; details live in files.

## Error handling
- Usage limit, auth expired, permission denied: do not retry. Write `$TEAM_WS/gaps.md`, keep the board's Status/Rounds current, report to the user (with the reset time if known); the next "continue" resumes from Phase 0. After `/login`, check each agent started before it and brief a fresh one from its notes for any that stopped.
- An agent that failed, does not answer, ended without a report or waits on a hung command: `COST-33`.

Expected normal and error flows: `references/test-scenarios.md` (only when changing or evaluating this skill).
