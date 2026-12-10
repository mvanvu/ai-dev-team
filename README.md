# ai-dev-team — AI software development team for Claude Code

A Claude Code plugin that adds a 3-agent software team and an orchestrator skill. It takes work from a raw request to reviewed, tested code: profile → spec → plan → build / review / QC loop → verified final review. It works with any stack, detected automatically, and carries rules for mobile-first PWAs (Vue 3 / React + TypeScript, headless core components, swappable templates) and mobile apps — the user picks Flutter (recommended), Capacitor wrapping the PWA, or native Swift/Kotlin.

## Team

| Who | Model | Role |
|---|---|---|
| leader (the `dev-team` skill, in the main session) | session model | Profiles the repo, plans with the user (with `superpowers` brainstorming + writing-plans when installed), owns the task board, briefs agents, merges feedback, reports |
| `developer` | opus for server tasks, API wiring and UI design; sonnet for client screens on a fake adapter, small changes, layout fixes, content and env tasks; a sonnet task that fails one fix round moves to opus; fable only under the Fable policy you pick once per run (auto with a report / ask each time / never) — for an escalation after 2 failed fix rounds, hard-to-reproduce bugs, complex high-risk tasks, audits and sensitive threat models, and a design rejected twice | Builds every task test-first — one side per task: server (schema, APIs with contract tests, jobs, infra) or client (web, PWA, Flutter / Capacitor / native, against the contract written in the plan, in parallel with the server task; only the API wiring waits for the server); writes the UI spec before screens are built; applies fixes |
| `reviewer` | opus (sonnet for low-risk task reviews and Phase 5 verification of non-security majors) | One read-only pass per task over code quality, security and UI conformance (design QA); threat models, full audits, final-review dimensions and adversarial verification |
| `qc` | sonnet | Acceptance criteria and cross-module contracts with evidence (contracts and measured UI checks are its own, not the reviewer's); the single verifier of light-tier and small low-risk tasks, reading the diff with the code-review checklist too; browser checks on the lightest engine that fits (Lightpanda, Playwright headless shell / WebKit, Claude in Chrome as last fallback), Flutter widget/golden tests; feature sign-off |

All agents and skills are namespaced by the plugin, e.g. `ai-dev-team:developer`, `ai-dev-team:dev-team`.

## Install

One command installs or updates the plugin and the `team-claude` launcher for your user (and Claude Code itself when it is missing); run it again to update:
```bash
curl -fsSL https://raw.githubusercontent.com/mvanvu/ai-dev-team/master/install.sh | bash      # Linux, macOS
```
```powershell
irm https://raw.githubusercontent.com/mvanvu/ai-dev-team/master/install.ps1 | iex             # Windows
```
`bash install.sh --uninstall [--purge]` (Windows: `install.ps1 -Uninstall [-Purge]`) removes the launcher, its PATH entry and the plugin; `--purge` also deletes the accounts' logins.

By hand, from a local clone:
```bash
claude --plugin-dir /path/to/ai-team            # try it for one session without installing
```
```
/plugin marketplace add mvanvu/ai-dev-team        # or a local clone path
/plugin install ai-dev-team@mvanvu
```

To have a project prompt teammates to install it, add to that project's `.claude/settings.json`:
```json
{
  "extraKnownMarketplaces": {
    "mvanvu": { "source": { "source": "git", "url": "https://github.com/mvanvu/ai-dev-team.git" } }
  },
  "enabledPlugins": { "ai-dev-team@mvanvu": true }
}
```

## Usage

Describe the work in a project. The `ai-dev-team:dev-team` skill triggers on requests like "build feature X", "fix this bug", "add a screen", "make it a PWA", "add a new template", "review this branch", "security review", or turn the team on explicitly with `/ai-dev-team:on <request>`. `/ai-dev-team:off` turns it off for the session: no leader rules, and the dev-team skill and team agents are not used until the next `/ai-dev-team:on`.

The team keeps its state in one repo folder, `.ai-dev-team/`, so specs, plans and decisions travel with the repo to every machine (details: `skills/dev-team/references/team-paths.md`):
- `.ai-dev-team/project-profile.md`: detected stack, verified commands and the resource budget, kept across runs.
- `.ai-dev-team/workspace/`: spec, plan, UI spec, threat model, task board, task notes, QC reports and design page sources of the current run; finished runs are archived beside it. Commit it with the work; screenshots, contact sheets and recordings are ignored by `.ai-dev-team/.gitignore`.
- `~/.local/state/ai-dev-team/qa-tools/`: a Playwright install shared by all projects on this machine, used only when a project has none.
- Scripts run straight from the installed plugin (`skills/project-profiling/references/`), so a plugin update takes effect without touching any repo: `run-heavy.sh` runs heavy commands (tests, builds, audits) a few at a time at low CPU priority; `rule-checks.sh` and `overflow-check.mjs` decide the rules a machine can check (`rule-checks.sh task-base` / `task-diff` give each task its own diff); `device-preview.mjs` puts the app on your phone with a QR code; `golden-diff.py` compares changed golden images with their base in contact sheets; `plugin-update.sh` compares the installed plugin version with the newest and updates it; `overflow-check.mjs --touch 44 --empty 24 --scrollbars` also catches small tap targets, wasted space (empty bands, spacer blocks) and default browser scrollbars.
- To update the plugin, type `/ai-dev-team:update` (downloads the newest version), then `/reload-plugins` when no agent runs: only you can reload a session, and a new session starts on the downloaded version. Each run's Phase 0 checks the version (`plugin-update.sh version`) and, when an update is available and no agent runs, downloads it and tells you to reload; writing `off` in `~/.local/state/ai-dev-team/plugin-update` stops that download.

The only hook is the **leader guard** (`hooks/leader-guard.py`): during a dev-team run it stops the main session from editing project files itself (also in another git repository the run changes) or staging whole folders or the whole `git status` list, or spawning a team agent without an explicit `model`, or changing its shell directory with `cd` outside a subshell, or chaining two `git merge` steps in one command (a worktree merge is checked before the merge into the main branch), or adding a board or decision note line whose time is ahead of the clock (note times come from `date`) (it finds the run from the paths a call names when the session started in a folder that was later renamed), so code always goes through a developer and a review; for everyone, agents included, it blocks commands that discard work on the shared tree (`git checkout --`, `restore`, `stash`, `--autostash`, `reset --hard`), kill processes by name or detach them (`nohup`, a trailing `&`, `( … & )`, `setsid`, `disown`) or wait on them in a `sleep` loop, it refuses the end of a leader turn while the session's background agents run and no watchdog checkpoint is armed, and it stops agents from editing files through a `python3 -` heredoc that re-types text (`COST-8`) or from adding a third browser script to one task's `qa-artifacts/` folder within 90 minutes, or from staging, committing or changing the index in any way (`git add`, `git update-index` and other index plumbing; the leader stages a resolved conflict file), and it blocks shell writes into `.ai-dev-team/` that would still run a backtick as a command; `leader_guard: off` in `.ai-dev-team/local.md` turns it off. A session counts as a leader only after it really loads the dev-team skill (a Skill call or a typed `/ai-dev-team:dev-team`), never because the skill is listed or quoted. **Hotfix**: when you ask for a hotfix (any prompt with the word `hotfix`), the guard lets that session edit project files directly, with no board task, agents or watchdog, until you say `hotfix off` / `hotfix done`, type `/ai-dev-team:dev-team`, or 6 hours pass without a hotfix prompt; the session still runs the related tests and verifies the fix. Only your prompt starts a hotfix.

### Accounts (`team-claude`)
Run Claude Code through the launcher to switch the Claude account of one session without touching the others:
1. Install with the command above (`/team-account setup` prints it again); open a new terminal.
2. Sign each extra account in once: `team-claude login <name>` opens the browser sign-in. Each account keeps its login in `~/.local/state/ai-dev-team/accounts/<name>/`; every other entry links to `~/.claude` (on Windows: junctions, and symbolic or hard links for files), so skills, plugins, settings, memory and conversations are shared.
3. Start with `team-claude [--account <name>] [claude options]`. In the session, `/team-account <name>` restarts Claude Code on that account and resumes the same conversation; `/team-account list` lists the accounts. On a usage limit the session switches by itself to the signed-in account with the most quota left (each account once an hour, at most 4 switches an hour; `/team-account auto off` stops it) and goes on with the work.
4. The line under the prompt shows the account and its 5-hour and 7-day quota, from the figures the session already receives (no extra request). No tool call of any session may read or change the account folders.

Projects used with an older version get their `.claude/team/`, `_workspace/` or `~/.local/state/ai-dev-team/projects/<project>/` moved into `.ai-dev-team/` on the next run.

### How a run works
- **Phase 0–1**: the leader checks the team folder, fills missing profile fields, starts the app stack in the background (`app_start`) and profiles the repo. A stopped stack never holds a task back: work that needs no running app starts at once.
- **Phase 2–3**: spec and plan with you (superpowers brainstorming / writing-plans when installed). Ambiguous words are asked as concrete options; a rewrite in another stack first lists every behaviour of the old one.
- **Phase 4**: the build loop. Each task gets a fresh developer, its own reviewer and qc (in parallel), on the model the role table names; a task is `done` only with its own `QC_PASS` — the leader never folds a task's qc into later tasks. Ready tasks that touch disjoint files and environments run side by side; shared integration points (router, manifest, language files, shared stylesheets) get one setup task or are merged by the leader. A verdict gate re-checks every review: severity against fixed anchors, the whole diff read, every UI image opened. Before reporting done, the developer runs the project's fast `guard` command; a defect class that repeats becomes an automated check.
- **Phase 5**: the final review runs when a feature has 4 or more tasks or anything security-related (always for review-only requests). It uses the Workflow tool while you are present (≤ 3 reviewers + verifiers unless you ask for more) and plain agents when you are away, so no permission prompt can stall it.
- **Routes**: small changes and layout complaints take a light tier (one developer, one qc that reviews the diff and runs the checks in one pass, no final review) — never for auth, permissions, payments, deletion or schema; bugs are reproduced first; an interrupted run resumes from the board.

### Talking to the leader
- Every progress message opens with one board line (`done · running · waiting with reasons`), and a short update comes about every 5 minutes while agents run; nothing waits without a written reason.
- Questions block only when nothing else can run. Otherwise the leader asks in plain text and keeps working. A tool call cut off by your new message is treated as an interruption, not a refusal.
- Type `/hangs-up` to leave the machine running: the leader asks everything it still needs in one round, settles the UI design (Artifact approval), then says you can leave. From then on no question, dialog or permission prompt waits for you — choices take the recommended option and are logged in `decisions.md`, project-scope permissions are granted, and outward steps (push, pull requests, deploys, writes outside the project) are held. Anything you type meanwhile is handled without ending the mode; only `/iam-back` ends it and brings the summary of what was decided and held. While the mode is on, the right of the prompt footer shows a bold neon-green `💡 Hangs up` beside the other mode labels (`💡 Hangs up (hand-off)` during the hand-off); it disappears after `/iam-back`.
- A new decision that makes running or queued tasks obsolete cancels or trims them. Small requests in the same area arriving together become one task. A queued task that blocks what you are trying gets offered to move up.
- After about 5 finished tasks without commits, the leader asks once whether to commit locally, one commit per task (never a push without you).

### UI design
Designs are claude.ai Artifacts (`skills/ui-ux-design/references/design-gate.md`); a session without the `Artifact` tool stops the design step and says so:
1. **Inventory first**: the screens, chrome, real content, main tasks and visible assumptions; for a new product you confirm the list.
2. **Design as an Artifact**: the developer draws the page from the Artifact quickstart (type, design systems, page contract) and self-checks it against `REAL`, `EASE` and `COMPACT`; the leader publishes it and gives you a private link.
3. **Revise in place**: comment on the page or reply in the chat; each revision is republished to the same link.
4. **Build after approval**: screens are built in the project's frontend on a fake data adapter, then wired to the API.

Designs favour ease of use over looks and avoid the generated look.

### Research, reuse and phone preview
- Before planning a new feature or product, the leader asks whether to research it first. On a yes, short time-boxed agents look at what the project already has and at comparable products and practices on the web, and you pick from 3–5 sourced options (core / expected / optional) before the spec questions (`skills/dev-team/references/request-research.md`).
- The project keeps a capability index (`.ai-dev-team/capabilities.md`); developers reuse what exists before building anything new, and reviewers flag duplicates.
- Say "QR code" (or accept the offer after a mobile task) to open the app on your phone over the local Wi-Fi: a web build or dev server in the phone's browser, Android wireless debugging paired by QR for `flutter run` / Capacitor with hot reload, or a QR to download the APK. Nothing extra is installed on the phone.

### Resource budget
Parallel agents are cheap; the test runners and builds they start are not. The profile sets the budget, and you can edit it:
- `max_agents`: developers running at once; `max_verifiers`: reviewers, qc, research agents and the final-review workflow at once; extra work queues. Both are sized from CPU, RAM and disk into `local.md` at Phase 0 (5 and 4 when the machine cannot be measured) and are per leader session, not shared between sessions on one machine; only heavy commands share the machine-wide `heavy_slots`.
- `heavy_workers` (default CPU threads ÷ 4, kept per machine in the git-ignored `.ai-dev-team/local.md`): worker cap written into every heavy test/build command.
- `heavy_slots` (CPU threads ÷ 8, lowered to what the machine's RAM holds for one build each, at least 1, per machine in `local.md`): heavy commands running at once across every project on the machine. They go through `$TEAM_BIN/run-heavy.sh` (`flock` slots, one `mkdir` lock on macOS) under `nice`; a second concurrent command also waits for `heavy_min_free_gb` of free RAM (default 4), jobs inside a command are capped at `heavy_workers` (`CARGO_BUILD_JOBS`, `MAKEFLAGS`, …), and each command runs in its own scope so processes it leaves behind are stopped and reported; `run-heavy.sh --status` shows what holds each slot and the memory line. One test file, a small related run or lint of changed files runs directly, without queuing — except in compiled stacks (Rust, C/C++, Swift, Kotlin), where every compiler command queues and worktrees share one build cache. Parallel work the user asks for means parallel agents, never more builds. A project whose builds are too heavy for the machine can set `build_mode: batch`: tasks only write code and run a compile check, and one build + test gate runs when the whole batch has passed review. `AI_DEV_TEAM_LOCK_WAIT` sets the maximum wait in seconds (default 1800); `AI_DEV_TEAM_TIMEOUT` stops a command that runs longer (default 1800, `0` = no limit), so a hung test runner cannot stall a run.

The reviewer reads the developer's test output instead of rerunning it, per-task QC runs in parallel with review, and the full suite runs once at sign-off. Developers run only the tests related to the files they changed (`vitest related`, mapped guards), once per task and once per fix round; tasks that share files or a built bundle never run at the same time on one working tree.

Heavy commands and UI checks follow two rule packs (`skills/dev-team/references/resource-budget.md`): `COST` for every task (each check once by the agent that owns it, browsers and runners queued by the wrapper, no `sleep`/`pgrep` polling, one sign-off qc with one full-suite run) and `SWEEP` for web screens (every changed screen at every width tier × every theme from the profile in one `overflow-check.mjs --sheet` run per build, one contact sheet per screen that the developer, reviewer and qc each look at, no second sweep of an unchanged build).

## Conventions

- All files the team writes (code, comments, specs, commit messages) are in English. Replies to the user follow the user's language.
- Phone screens (mobile web and app) waste no space and never overflow: adjacent buttons and short fields share a row when they fit, icon/text rows leave no dead space, every text element has a truncate / clamp / wrap rule checked with worst-case strings (`skills/pwa-headless-ui/references/compact-layout.md`).
- Default stack when the request names no technology: NestJS backend, PostgreSQL + Prisma, Redis for caching, Vue 3 + TypeScript frontend — proposed for approval, and only for parts the project does not already have (`skills/technical-design/SKILL.md`).
- Mobile lists support pull to refresh of the visible tab only, without triggering the browser reload or fighting tab swipes (`skills/pwa-headless-ui/references/pull-to-refresh.md`); app screens carry no redundant instruction text, and designs avoid the generated look (`skills/ui-ux-design/references/authentic-design.md`).
- Query count never grows with row count: no N+1 queries or per-row requests, proven by query-count tests (`skills/code-review-checklist/references/query-performance.md`).
- Rules are enforced per task: the task board lists the rule packs each task must follow, the developer reports one row of evidence per rule, the reviewer and qc re-check them, and the leader only closes a task when every rule is confirmed (`skills/dev-team/references/rule-packs.md`).
- No commits unless you ask; one commit per task, imperative English; AI attribution follows the project's own policy (its `CLAUDE.md` or settings), else your global instructions. Agents never change the git index; only the leader commits.
- Secrets never land in team files: command output with passwords, tokens or keys is redacted, and test logins are referenced by environment key name only.
- Environment values changed for a phone or LAN test are logged with their undo and reverted when the preview ends.

## Optional companions

The plugin installs nothing besides itself. When one of these is already installed in the session, the agent uses it; when it is not, the agent works from the plugin's own skills.

| Companion | Used by | For |
|---|---|---|
| `superpowers` | leader, developer | `brainstorming` (spec with the user) and `writing-plans` (plan) in planning; `systematic-debugging` on hard bugs |


### Third-party material
The QR code encoder `skills/project-profiling/references/qr.mjs` is adapted from the Project Nayuki QR Code generator library (MIT) — see `THIRD-PARTY-NOTICES.md`.

## Structure

```
.claude-plugin/plugin.json       plugin manifest
.claude-plugin/marketplace.json  single-plugin marketplace (mvanvu)
.claude-plugin/icon.png          plugin icon (source: scripts/icon-source.svg)
agents/                          4 agent definitions (developer, reviewer, qc)
skills/dev-team/                 orchestrator
skills/<role-skill>/             per-role procedures (some have references/, e.g. project-profiling/references/run-heavy.sh)
scripts/check-plugin.py          repo consistency check (cross-references, rule packs, version)
```

Validate after changes: `python3 scripts/check-plugin.py`, `claude plugin validate .` and `claude --plugin-dir . plugin details ai-dev-team`.

## License

MIT — see [LICENSE](LICENSE).
