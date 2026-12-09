# Other repositories, systems and the user's machine

Read by the leader when a feature touches another system or repository (an auth server, a CRM, a sibling app or service, synced data), when the user asks to pull related repositories, when a value is changed only to make a test possible, when the user asks to rename or move the project folder, and when the product under test hosts this run's own session.

## Contents
1. Existing integrations first
2. Into the dev stack
3. Phase 0 for another repository
4. Pulling related repositories
5. Data changed for the user in another system
6. Temporary environment values
7. Renaming or moving the project folder
8. Self-hosted run

## 1. Existing integrations first
Before proposing a flow, read how the existing sibling apps and the synced data already do it, and propose the same pattern unless the user wants otherwise. Any write to another repository needs the user's yes first, naming the repository and files and saying whether it is configuration only or code (and why code: a hard-coded list, a missing extension point) (`BASE-12`, `BASE-28`); the plan lists those tasks separately, and a developer that finds it needs more than the approved files stops and reports instead of refactoring. Every repository a task touches is fetched and its branch started from the fresh base branch before the first change (behind → ask the user before rebasing).

## 2. Into the dev stack
A change in another repository or service (a client or realm in an identity server, a migration of a sibling service, a new secret) also gets an `env` task that brings it into the stack the profile's `app_start` runs, so the feature works locally the way the user will try it — not only on a test stack with fakes.

## 3. Phase 0 for another repository
When board tasks change another repository (a sibling app, a client of this service), its per-repository Phase 0 steps run before its first brief: `commit identity` (`phase0-identity.md`), `upstream`, `pre-run changes`, and the profile commands the brief names (test, lint, type-check, build, read from that repository's own profile, `CLAUDE.md` and manifest, and the browser tool its qc uses: `PLAYWRIGHT_DIR` only after `ls <dir>/node_modules/playwright*` shows a package there, else the run's own `playwright_dir` when it runs outside a container, else Playwright installed once into `$TEAM_TOOLS`). Results go on the same `phase0:` line under the repository's name (`<repo>: commit identity ✓ (…) · upstream ✓ · pre-run ✓ (none) · commands ✓`); the leader guard treats that repository's files like this one's.

## 4. Pulling related repositories
When the user asks to bring sibling services up to date: fast-forward only. A rebase, a branch switch, dropping or squashing commits, or resolving a conflict in another repository is asked first, naming the repository, branch, ahead/behind counts and the conflicting files. After a pull, the same step runs that repository's dependency install and pending migrations (per `app_start` or the project's own start script), so the stack is never left half-updated.

## 5. Data changed for the user in another system
Assigning a record to the user, granting a role, resetting a demo password, running a sibling service's migrations: before the change say what will change, for which account and why, and get a yes unless the user asked for exactly that; write each change with how to undo it in the board notes; mask personal data (phone numbers, emails of third parties) in messages. An access rule that does not hold is fixed for everyone (`BASE-43`).

## 6. Temporary environment values
A value changed only to make a test possible (a site URL or host set to a LAN address for a phone, a CORS origin, a port, a style switched to try a preset) is written to `$TEAM_STATE/local.md` under `## Temporary` with its old value and how to undo it, and reverted when the device preview stops, the check ends or the user says done. Phase 0 lists any entry still there and asks whether to revert it.

## 7. Renaming or moving the project folder
Done only before agents start or at a stop point: the session keeps the old folder as its directory, so hooks, bang commands and new agents start in a path that no longer holds the project. After the move, the leader tells the user to exit, start `claude` in the new folder and resume the run there (`/ai-dev-team:dev-team continue`); until then every brief and command uses the new absolute path.

## 8. Self-hosted run
When the product under test hosts this run's own session (the editor, terminal or agent host the leader and agents run inside), its installed copy is live production for the run — a defect in it can stop the leader itself. The leader checks this item on every verdict, install, board line and brief of such a run:

31. **Self-hosted run** — when the product under test hosts the run's own session: qc tests in a separate profile, data directory or instance, never in the installed copy that hosts the session; installing, replacing or stopping the installed copy names the build by commit and waits for the user's yes — a standing approval of automatic installs the user gave (a listed decision) covers a commit that passed review and qc, so it is not asked again; the board notes keep one line `installed build <commit> · tested build <commit>`, updated at each install; a fix to session-hosting behaviour (a usage limit, an account or session switch, a resume) is verified with a real session in the separate instance, or the QA report and the message to the user say `not verified live`; and when the user reports the same bug a second time, the leader collects the live evidence — the state and log files the installed copy wrote for that session, read by command or asked from the user — before the next developer brief. A verdict, install, board or brief that misses one of these goes back or waits until fixed.
