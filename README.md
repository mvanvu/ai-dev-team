# ai-dev-team — an AI software team for Claude Code

A Claude Code plugin that turns a session into a small software team. You ask in plain words. The team profiles your repo, writes a spec and a plan, builds, reviews and tests each task, then does a final review. It works with any stack and has extra rules for mobile-first PWAs and mobile apps.

| Who | Does |
|---|---|
| leader (the main session) | plans with you, keeps the task board, briefs the agents, reports |
| `developer` | builds each task test-first; writes the UI spec; applies fixes |
| `reviewer` | read-only review of each task; threat models and audits |
| `qc` | proves the acceptance criteria with evidence; tests the UI; signs off |

## Install

One command installs Claude Code if it is missing, the plugin, and the `ai-dev-team` launcher. Run it again to update. It needs Git and Python 3.9 or later.

```bash
curl -fsSL https://raw.githubusercontent.com/mvanvu/ai-dev-team/master/install.sh | bash   # Linux, macOS
```
```powershell
irm https://raw.githubusercontent.com/mvanvu/ai-dev-team/master/install.ps1 | iex          # Windows
```

Uninstall with `bash install.sh --uninstall` (Windows: `install.ps1 -Uninstall`). Add `--purge` / `-Purge` to delete saved account logins too.

To install by hand inside Claude Code: `/plugin marketplace add mvanvu/ai-dev-team`, then `/plugin install ai-dev-team@mvanvu`.

## Use

Open a project and start Claude Code with `ai-dev-team`. The team is on from your first prompt. A plain `claude` session starts with the team off; `/ai-dev-team:on` turns it on.

| Command | What it does |
|---|---|
| `/ai-dev-team:on <request>` | turn the team on and start the work, e.g. `/ai-dev-team:on add a login screen` |
| `/ai-dev-team:off` | turn the team off |
| `/ai-dev-team:pause [--commit or --push] [note]` | stop the run here; `--commit` also commits unfinished work, `--push` also merges the run's branches into the current one, pushes it and deletes them |
| `/ai-dev-team:continue` | go on where the pause stopped |
| `/ai-dev-team:hangs-up` | leave the machine running: the leader asks everything once, then works without questions |
| `/ai-dev-team:iam-back` | end hang-up mode and get a summary of what was decided and held |
| `/ai-dev-team:update` | download the newest plugin version, then type `/reload-plugins` |
| `/ai-dev-team:account <name>` | switch this session to another Claude account |

While the team runs, a watchdog retries turns cut by API errors and stops a step hung for 20 minutes. With the launcher it also restarts a crashed session.

With the team on, requests like "build feature X", "fix this bug" or "review this branch" go to the team. Say `hotfix` to let the session edit files directly for a small fix, and `hotfix off` to end it. Nothing is committed or pushed unless you ask. UI designs are shown for your approval before screens are built.

### Several Claude accounts

Each session can use its own Claude account.

```bash
ai-dev-team login               # sign another account in (opens the browser)
ai-dev-team login Work          # the same, with a name of your own
ai-dev-team --account Work      # start Claude Code on that account
ai-dev-team list                # accounts and whether each is signed in
ai-dev-team default             # pick the account that ai-dev-team and plain claude use
ai-dev-team rename default Me   # name an account
ai-dev-team tidy                # remove duplicate or never-signed-in account folders (asks first)
ai-dev-team update              # update the plugin and this launcher
```

- When a turn ends on a usage limit or a failed sign-in, the launcher moves the session to another signed-in account and continues.
- The launcher trusts the folder it is started in, on every account, so Claude Code does not show its trust dialog there. Start it only in folders you trust. In your home folder itself Claude Code still asks.
- The default account is the login plain `claude` uses, the one in `~/.claude`. `ai-dev-team default` moves the picked account's login there, without the browser, and keeps the former one as an account of its own. It asks first when open sessions use the login in `~/.claude`, and moves nothing while a session runs on the picked account (on Windows, close plain `claude` sessions first: their account cannot be told). Where Claude Code keeps logins in the macOS keychain, only the account `ai-dev-team` starts on changes; plain `claude` changes with `/login`.
- `ai-dev-team login` signs `~/.claude` itself in while it has no login. Signing in to an account that already has a login here renews that login. An account whose login is in the macOS keychain is signed in again with `/login` inside it (`ai-dev-team --account <name>`). `ai-dev-team login <name>` never replaces the login of another account: when the browser signs in a different one, the named account stays as it was.
- `/ai-dev-team:account Work` switches the current session and resumes the same conversation.
- `/ai-dev-team:account auto on|off` turns the automatic switch on or off.
- `/ai-dev-team:account rename <name>` names the current account.
- The line under the prompt shows the account, model and quota.
- The other logins are kept apart in `~/.local/state/ai-dev-team/accounts/`. Skills, plugins, settings and conversations are shared.

## Where things live

- `.ai-dev-team/` in your repo: profile, spec, plan, task board, notes and QC reports. Commit it with the work.
- `.ai-dev-team/memory/` in your repo: what sessions remember. In every session, plain `claude` ones included, the guard keeps memory there, never outside the project or in `.claude/memory/`. Commit it with the work and import it in the project's `CLAUDE.md` (`@.ai-dev-team/memory/MEMORY.md`), so another machine carries on from a clone.
- `.ai-dev-team/local.md`: per-machine settings, such as how many agents may run at once. `leader_guard: off` there turns the guard off.
- The leader guard (`tools/team_tool/guard/`, run as `bin/run guard`) keeps a run safe: the leader does not edit code itself, a task's checks are prepared while it is built, findings are fixed in their own task, agents do not discard each other's work or leave tabs open in the team's browser, checks in your own Chrome share one tab per task, no command prints secrets, environments or process arguments, heavy runs do not start side by side outside the shared queue and are not held for a quiet machine or another session's measuring, and no tool call touches your account logins. In every session, plain `claude` ones included, a second hook (`bin/run guard mask`) replaces tokens in tool output by `<masked:KIND>` before Claude sees them, and an edit or shell write that would put such a marker into a file that is no Markdown is refused, as the real value would be lost. Both stay on with `leader_guard: off`. Claude Code does not let the hook change the output of a failed command.

## Optional companions

The plugin installs no other plugin. When [superpowers](https://github.com/obra/superpowers) is installed, the team uses its brainstorming, plan writing and debugging skills.

## For plugin developers

```
agents/                  developer, reviewer, qc
skills/dev-team/         the leader (orchestrator) and its references
skills/<skill>/          role procedures and scripts
hooks/                   leader guard, output mask and the hooks module
scripts/                 ai-dev-team launchers
tools/                   the plugin's tool (Python, run through bin/run), the check_plugin checker and the tests
install.sh, install.ps1  installers
```

After a change run:

```bash
python3 tools/check_plugin
python3 -m unittest discover -s tools/tests
claude plugin validate .
claude --plugin-dir . plugin details ai-dev-team
```

The version is bumped only when a push changes the shipped tool (`bin/run`, `tools/tool.py`, `tools/team_tool/`).

## License

MIT — see [LICENSE](LICENSE).
