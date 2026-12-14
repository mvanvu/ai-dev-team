# Local test environment without the user

Steps that make a check possible on this machine are the team's work, not the user's. Applies to every check — e2e, API and manual qc alike — and to the leader's own environment work (dev-team **Environment work by the leader**).

## 1. The class of steps
**In the class** (on this machine only): seeding a local test or dev database with the project's own seed scripts or fixtures (adding data); resetting or migrating a database the team created for tests, or one the profile marks as test-only; starting the local stack (`app_start`), a local MCP server, mock service or emulator the project defines; creating test accounts through the app's own API or CLI on the local stack; the team Chrome (`ai-dev-team:qa-verification` → `references/browser-testing.md`); a QA tool into `$TEAM_TOOLS` (`BASE-17`).

**Never in the class**: a shared, staging or production environment; a real third-party account; payments or messages that leave the machine; `sudo`; resetting, truncating or dropping a database that holds data the user made by hand — a dev database the team did not create counts as such unless a dump of it was saved to `$TEAM_WS/qa-artifacts/` first and the user allowed that kind of step.

## 2. Who does it
qc names such a step as `QC_BLOCKED T{id} env: <step and command>`; the leader runs it with the project's own scripts or hands it to an `env` task, then resumes the same qc. qc never waits on the user for a step in the class. Two agents never write the same environment at once (dev-team Phase 4, **Shared environment**).

## 3. Asking once
- **User present**: the first time a kind of step is needed in the project on this machine, the leader asks once, in its message (plain text, not a dialog): "May the team <step> whenever a check needs it? always / ask each time / never". The answer goes into `## Test self-service` of `$TEAM_STATE/local.md` (git-ignored, so another machine or teammate asks again): `<kind of step> — always | ask | never, <date>`. An `always` kind is never asked again; the step is done and named in the board line.
- **User away** (hang-up mode): no question. A step in the class whose kind is not recorded is done and logged in `decisions.md` as `confirm-on-return`; a kind recorded `never` leaves its criteria `unverified` with the reason, and the task goes on. A step outside the class is held per `references/hang-up.md` item 4; a step that would delete the user's data is never taken (item 5).
