# Other repositories, systems and the user's machine

Read by the leader, only the section that applies: a feature that touches another system or repository, a pull of related repositories, data changed for the user elsewhere, a value changed only for a test, a rename or move of the project folder, a product that hosts this run's own session, a full removal the user asked for.

## Contents
1. Existing integrations first
2. Into the dev stack
3. Phase 0 for another repository
4. Pulling related repositories
5. Data changed for the user in another system
6. Temporary environment values
7. Renaming or moving the project folder
8. Self-hosted run
9. Full removal

## 1. Existing integrations first
- Before proposing a flow, read how the sibling apps and the synced data already do it and propose the same pattern unless the user wants otherwise.
- Any write to another repository needs the user's yes first, naming the repository and files and whether it is configuration only or code, and why code (`BASE-12`, `BASE-28`). The plan lists those tasks separately; a developer that needs more than the approved files stops and reports.
- Every repository a task touches is fetched and its branch started from the fresh base branch before the first change (behind → ask the user before rebasing).

## 2. Into the dev stack
A change in another repository or service (an identity-server client, a sibling's migration, a new secret) also gets an `env` task that brings it into the stack `app_start` runs, so the feature works locally the way the user will try it, not only on a test stack with fakes.

## 3. Phase 0 for another repository
Before the first brief of a task that changes another repository, run there: `commit identity` (`phase0-identity.md`), `upstream`, `pre-run changes`, and the profile commands the brief names, read from that repository's own profile, `CLAUDE.md` and manifest. The browser tool its qc uses: its `PLAYWRIGHT_DIR` only after `ls <dir>/node_modules/playwright*` shows a package, else the run's own `playwright_dir` when it runs outside a container, else Playwright installed once into `$TEAM_TOOLS`. Results go on the same `phase0:` line (`<repo>: commit identity ✓ (…) · upstream ✓ · pre-run ✓ (none) · commands ✓`); the guard treats that repository's files like this one's.

## 4. Pulling related repositories
Fast-forward only. A rebase, a branch switch, dropping or squashing commits, or resolving a conflict there is asked first, naming the repository, branch, ahead/behind counts and conflicting files. After a pull, the same step runs that repository's dependency install and pending migrations (per `app_start` or its own start script).

## 5. Data changed for the user in another system
Assigning a record, granting a role, resetting a demo password, running a sibling's migrations: first say what will change, for which account and why, and get a yes unless the user asked for exactly that; note each change with its undo on the board; mask third parties' personal data in messages. An access rule that does not hold is fixed for everyone (`BASE-43`).

## 6. Temporary environment values
A value changed only for a test (a site URL or host set to a LAN address, a CORS origin, a port, a switched style) is written to `$TEAM_STATE/local.md` under `## Temporary` with its old value and undo, and reverted when the device preview stops, the check ends or the user says done. Phase 0 lists any entry still there and asks whether to revert it.

## 7. Renaming or moving the project folder
Only before agents start or at a stop point: the session, its hooks and new agents keep the old path. After the move, tell the user to exit, start `claude` in the new folder and resume there (`/ai-dev-team:on continue`); until then every brief and command uses the new absolute path.

## 8. Self-hosted run
When the product under test hosts this run's own session (the editor, terminal or agent host), its installed copy is live production for the run. Checked on every verdict, install, board line and brief of such a run; one that misses a point goes back or waits:

31. **Self-hosted run**
   - qc tests in a separate profile, data directory or instance, never in the installed copy that hosts the session.
   - Installing, replacing or stopping the installed copy names the build by commit and waits for the user's yes; a standing approval of automatic installs (a listed decision) covers a commit that passed review and qc.
   - The board notes keep one line `installed build <commit> · tested build <commit>`, updated at each install.
   - A fix to session-hosting behaviour (a usage limit, an account or session switch, a resume) is verified with a real session in the separate instance, or the QA report and the message to the user say `not verified live`.
   - The user reports the same bug a second time → collect the live evidence first, the state and log files the installed copy wrote for that session, before the next developer brief.

## 9. Full removal
"Remove all X" or "uninstall X" of something the user named removes it fully: packages, services and config. A step that needs the user (`sudo`) is handed over in the same reply as the full ready command, checked by a dry run (`apt -s`, `--dry-run`) that lists what it removes, what it keeps and why. A reversible half-step (renaming a config, disabling a service) is offered only beside the removal, never instead of it.
