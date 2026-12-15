# ai-dev-team — an AI software team for Claude Code

A Claude Code plugin that turns a session into a small software team: the main session leads, and `developer`, `reviewer` and `qc` agents build, review and verify each task. Work goes from a plain request to reviewed, tested code: profile → spec → plan → build / review / QC → final review. It works with any stack and has extra rules for mobile-first PWAs and mobile apps (Flutter, Capacitor or native).

| Who | Does |
|---|---|
| leader (the main session) | profiles the repo, plans with you, keeps the task board, briefs the agents, reports |
| `developer` | builds each task test-first, server or client side; writes the UI spec; applies fixes |
| `reviewer` | read-only review of each task (code, security, UI); threat models and audits |
| `qc` | proves the acceptance criteria with evidence, tests the UI in a browser or on Flutter; signs off |

## Install

One command installs Claude Code when it is missing, the plugin, and the `ai-dev-team` launcher. Run it again to update.

```bash
curl -fsSL https://raw.githubusercontent.com/mvanvu/ai-dev-team/master/install.sh | bash   # Linux, macOS
```
```powershell
irm https://raw.githubusercontent.com/mvanvu/ai-dev-team/master/install.ps1 | iex          # Windows
```

Remove it with `bash install.sh --uninstall` (Windows: `install.ps1 -Uninstall`); add `--purge` / `-Purge` to delete the saved account logins too. Inside Claude Code you can also install by hand: `/plugin marketplace add mvanvu/ai-dev-team`, then `/plugin install ai-dev-team@mvanvu`.

## Use

Open a project and start Claude Code with `ai-dev-team`: the team is on from your first prompt, and when the leader's context grows large it hands off to a fresh session by itself. A session started with plain `claude` starts with the team off; `/ai-dev-team:on` turns it on.

| Command | What it does |
|---|---|
| `/ai-dev-team:on <request>` | turn the team on in this session and start the work, e.g. `/ai-dev-team:on add a login screen` |
| `/ai-dev-team:off` | turn the team off; the session works as a plain Claude session |
| `/ai-dev-team:pause [--commit|--push] [note]` | stop the run here, locally: agents stop and the board records where each task stands; `--commit` also commits the unfinished work on the branches in use (worktrees included), `--push` commits and pushes them |
| `/ai-dev-team:continue` | go on exactly where the pause stopped, from the board and each task's notes |
| `/ai-dev-team:hangs-up` | leave the machine running: the leader asks everything once, then works without questions or permission prompts; a `💡 Hangs up` label shows in the footer |
| | while a team run or hang-up mode is on, a watchdog keeps the session going: a turn cut by an API error is retried (1, 2, 5, 10, 15 min, then every 15 min), a hung step is stopped after 20 min, and when started with the `ai-dev-team` launcher a crashed Claude Code is restarted on the same conversation (each wait longer; after 5 restarts in a row of runs shorter than 10 min it stops and says why; a `-p` run is never restarted) |
| `/ai-dev-team:iam-back` | end hang-up mode and get a summary of what was decided and held (pushes and deploys wait for you) |
| `/ai-dev-team:update` | download the newest plugin version, then type `/reload-plugins` when no agent runs |
| `/ai-dev-team:account <name>` | switch this session to another Claude account (see below) |

With the team on, requests such as "build feature X", "fix this bug" or "review this branch" go to the team. Say `hotfix` to let the session edit files directly for a small fix, and `hotfix off` to end it.

While it works, every message starts with a board line (done · running · waiting), designs come as a UI spec with wireframes for your approval before screens are built, and nothing is committed or pushed unless you ask.

### Several Claude accounts

`ai-dev-team` lets each session use its own Claude account, without touching your other sessions:

```bash
ai-dev-team login               # sign another account in (opens the browser); it is named by its Claude e-mail
ai-dev-team login Work          # the same, with a name of your own
ai-dev-team --account Work      # start Claude Code on it (a name, the e-mail, or default)
ai-dev-team list                # accounts and whether each is signed in
ai-dev-team default             # pick, from the signed-in accounts, the one `ai-dev-team` starts without --account
ai-dev-team rename default Me   # name an account, the shared login included
ai-dev-team update              # update the plugin (and this launcher); nothing updates by itself; a running
                                 # launcher moves to the new one at its next restart (switch, hand-off)
```

An account with no name shows its Claude e-mail; ⭐ marks the shared login (`default`). Without `--account` the launcher starts the account it ran last (a switch moves that along), else the default account: the shared login until `ai-dev-team default` picks another (a menu of the other signed-in accounts: arrow keys and Enter, nothing to type; with a single one signed in it just says so; the account picked is also the next one started). When that account is at 90% or more of its 5-hour or 7-day quota and other signed-in accounts have room, a fresh start in a terminal lists them first, best first (`Switch to …` per account, then `Keep …`, each with its quota; Esc keeps it); a restart, `--account` and `-p` never ask. When two accounts carry the same e-mail, `ai-dev-team list` shows each one's id in brackets: type that id (`default` or the folder name). Signing in again to a Claude account a folder already holds reuses that folder, and signing in to the shared login's Claude account keeps no folder at all (start it with `--account default`). A folder of the shared login's Claude account is no row of its own in the lists: the ⭐ row names it. `ai-dev-team tidy` removes extra folders of one Claude account (the shared login's included) and ones never signed in (it lists them and asks first). In a session, `/ai-dev-team:account rename <name>` names the current account, and `/ai-dev-team:account Work` restarts Claude Code on that account and resumes the same conversation. When a turn ends on a usage limit (or on an API error followed by two silent minutes while the quota bar is at 90% or more) or on a failed sign-in, the launcher moves the session to another signed-in account and continues: one of the same company first, then one whose quota is current, then the one with the most quota left (`/ai-dev-team:account auto off` stops that). The line under the prompt shows the account, the model and effort in use, and the 5-hour, 7-day and Fable quota coloured by load, each with its reset time (`⏳3:40 PM`, `⏳tomorrow 9:00 AM`, `⏳Mon 9:00 AM`), and below it the loaded plugin version (`ai-dev-team v1.x.y`, so an update that has not reached the session shows). Skills, plugins, settings, memory and conversations are shared by all accounts; only the logins are kept apart, in `~/.local/state/ai-dev-team/accounts/`.

## Where things live

- `.ai-dev-team/` in your repo: project profile, spec, plan, task board, notes and QC reports. Commit it with the work; screenshots are ignored.
- `.ai-dev-team/local.md`: per-machine settings such as how many agents and builds may run at once; edit it to suit your machine. `leader_guard: off` there turns the guard off.
- The plugin's one hook, the **leader guard** (`tools/src/guard/`, run as `bin/run guard`), keeps a run safe: the leader does not edit code itself, agents do not discard each other's work, and no tool call touches your account logins.

## Optional companions

The plugin installs no other plugin. When [superpowers](https://github.com/obra/superpowers) is installed, the team uses its brainstorming, plan writing and debugging skills.

## For plugin developers

```
agents/                  developer, reviewer, qc
skills/dev-team/         the leader (orchestrator) and its references
skills/<skill>/          role procedures and scripts
hooks/                   leader guard and the hooks module (hang-up label, accounts, auto-continue watchdog)
scripts/                 ai-dev-team launchers and build-tools.sh
tools/                   Rust source of the prebuilt tool (bin/) and the check-plugin checker
install.sh, install.ps1  installers
```

The tool ships prebuilt in `bin/<target>/` for Linux (x86_64, aarch64), macOS (x86_64, arm64) and Windows (x64); `bin/run` picks the one for the machine. Before a push that bumps the version, maintainers run `scripts/build-tools.sh` (it needs `cargo-zigbuild`), which rebuilds every target and records the source hash in `bin/SOURCE_HASH`; check-plugin fails while `bin/` lags behind `tools/`.

After a change run `cargo run --quiet --manifest-path tools/Cargo.toml --bin check-plugin`, `cargo test --manifest-path tools/Cargo.toml`, `claude plugin validate .` and `claude --plugin-dir . plugin details ai-dev-team`. The QR encoder `skills/project-profiling/references/qr.mjs` is adapted from Project Nayuki's QR Code generator (MIT), see `THIRD-PARTY-NOTICES.md`.

## License

MIT — see [LICENSE](LICENSE).
