# Local test environment without the user

Steps that make a check possible on this machine are the team's work, not the user's: for every check (e2e, API, a manual walk) and for the leader's own environment work (dev-team **Environment work by the leader**).

## 1. The class of steps
**In the class** (this machine only): seeding a local test or dev database with the project's own seed scripts or fixtures (adding data); resetting or migrating a database the team created for tests or the profile marks as test-only; starting the local stack (`app_start`), a local MCP server, mock service or emulator the project defines; creating test accounts through the app's own API or CLI on the local stack; the team Chrome (`ai-dev-team:qa-verification` → `references/browser-testing.md`); a QA tool into `$TEAM_TOOLS` (`BASE-17`).

**Never in the class**: a shared, staging or production environment; a real third-party account; payments or messages that leave the machine; `sudo`; resetting, truncating or dropping a database that holds data the user made by hand. A dev database the team did not create counts as such unless a dump was saved to `$TEAM_WS/qa-artifacts/` first and the user allowed that kind of step.

## 2. Who does it
A verifier names such a step as `BLOCKED T{id} env: <step and command>`; the leader runs it with the project's own scripts or hands it to an `env` task, then resumes the same verifier, which never waits on the user for a step in the class. One writer per environment at a time (`worktrees.md` §10 **Shared environment**).

## 3. Asking once
- **User present**: the first time a kind of step is needed in the project on this machine, ask once in plain text, no dialog: "May the team <step> whenever a check needs it? always / ask each time / never". Record it under `## Test self-service` of `$TEAM_STATE/local.md`: `<kind of step> — always | ask | never, <date>`. An `always` kind is done without asking and named in the board line.
- **User away** (hang-up mode): no question. A step in the class with no recorded kind is done and logged in `decisions.md` as `confirm-on-return`; a kind recorded `never` leaves its criteria `unverified` with the reason, and the task goes on. A step outside the class is held per `references/hang-up.md` item 4; one that would delete the user's data is never taken (item 5).

## 4. Workarounds and toolchains
- **Workaround or bug**: a manual step that makes the environment work (an install SQL run by hand, a recreated container, keys copied into `.env`) is recorded in the profile's `## Environment issues` or `app_start`, never in the project's docs without the user's yes. When users could hit the same cause (an installer that skips its tables on a re-install, an incomplete package), add a `bug candidate` line with the evidence to the board notes and name it in the next message; the user decides whether it becomes a bug task.
- **Shared toolchains**: a pinned SDK or tool version this machine lacks is installed once, by the leader or an `env` task, into `$TEAM_TOOLS` before any task that needs it, and recorded in `$TEAM_STATE/local.md` (`tools`) and the brief's commands (`BASE-17`).

## 5. Environment work by the leader
Within the limits in the skill (**Environment work by the leader**):
- **Start in the background**: `app_start` runs as a background task (its own readiness wait, e.g. `up -d --wait`) while dispatching goes on; on a resume Phase 0 starts it before any question to the user.
- **Diagnose briefly**: at most ~3 diagnostic commands in all, counted from the first failure (the error, the log, `rule-checks.sh env-drift`); still unclear → an `env` task for a `sonnet` `developer` with the error, the commands tried and the files involved, and back to the board.
- **Verification is the verifier's**: the leader does not walk criteria in a browser, upload test files or replay a request against an API. A check of a task, one on the user's signed-in browser included, goes to that task's `verifier` (evidence `BASE-46`, clean-up `BASE-30`). For a sign-in the leader only shows the page in the team Chrome (`$TEAM_BIN/team-browser.sh`): with no agent on it `stop`, `open <url>`, then `stop`. It may open one page to confirm a fix the user is waiting on.
