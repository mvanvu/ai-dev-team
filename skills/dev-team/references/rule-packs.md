# Rule packs and compliance reports

The one index of the team's rule packs and the report format every role uses.

## 1. How it works
- A **rule pack** is a numbered list of checks in one reference file. A **rule ID** is the pack ID plus the item number: `COMPACT-3` is item 3 of `compact-layout.md` §7.
- The leader writes each task's packs in the board's `Rules` column (§5) and puts them in each brief as a **rule list**: `BASE` and `COST` as ID ranges with their files and the sections to read (next line); other packs and `SEC-n` inline, one line per rule ID with its check text (`COMPACT-3 — <check text>`) and the pack's must-read path, opened only for the part applied (§6).
- **Sections an agent reads, once**, the brief naming them, never these two files whole: here §3 and §6 (developer) or §7 (verifier), and the §9 rows of its packs (verifier also the `BASE` and `COST` rows of §2, and §4 with pack `TOOL`); in `resource-budget.md` §1, §2 and §7, with §3 and §8 when the task changes a screen, §4 when a heavy command waits, §5 for sign-off. `sed -n "/^## 3\./,/^## 4\./p" <file>` prints one.
- Developer (§6) and verifier (§7) report one row per rule ID with evidence; the leader accepts by `gates.md`.

## 2. Rule packs
Paths are relative to the plugin's `skills/`. The task's verifier returns the rule check of every pack but those marked otherwise; two verifiers on one task each return it for their own files. **Self-attested** rules describe how the developer worked, which no other agent can observe: they need the developer's evidence and the leader's spot-check, and are left out of verifier coverage (§8).

| Pack | Applies when the task… | Must read | Numbered checks | Verified by |
|---|---|---|---|---|
| `BASE` | always (implied, not written in the `Rules` column) | this file §3 | §3 | verifier; `BASE-3`, `BASE-4`, `BASE-5`, `BASE-11`, `BASE-13`, `BASE-14`, `BASE-15`, `BASE-17`, `BASE-18`, `BASE-19`, `BASE-24`, `BASE-29`, `BASE-31`, `BASE-34`, `BASE-40`, `BASE-41`, `BASE-43`, `BASE-49`, `BASE-50`, `BASE-51`, `BASE-54` self-attested |
| `COST` | always (implied, not written) | `dev-team/references/resource-budget.md`; leader: `dev-team/references/leader-budget.md` | `resource-budget.md` §7, `leader-budget.md` §2 | self-attested; verifier for its own runs; leader-only items: no verifier |
| `SWEEP` | builds or changes a screen: items 1–4 web-rendered (web app, PWA, Capacitor WebView), item 5 Flutter or native | `dev-team/references/resource-budget.md` | `resource-budget.md` §8 | verifier |
| `TOOL` | scaffolds a new project, app or package | `technical-design/SKILL.md` → Latest-stable toolchain | this file §4 | verifier |
| `ARCH` | adds or changes web frontend code in a project on the headless core-component architecture (profile or plan says so) | `pwa-headless-ui/SKILL.md`, `pwa-headless-ui/references/architecture.md` | `architecture.md` §9 | verifier |
| `COMPACT` | builds or changes a phone-sized screen (mobile web, PWA, Capacitor, Flutter, native) | `pwa-headless-ui/references/compact-layout.md` | §7 | verifier |
| `LIST` | builds or changes a paginated resource list or a record picker | `pwa-headless-ui/references/list-page.md` | §9 | verifier |
| `LIFE` | creates or changes a CRUD entity (active flag, trash, restore, purge, bulk actions), backend and UI alike | `technical-design/references/record-lifecycle.md` | §10 | verifier |
| `GOLDEN` | regenerates or changes golden or snapshot images | `code-review-checklist/references/golden-review.md` | §1 | verifier |
| `QUERY` | reads or writes the database for a list, a detail with children, an export, a bulk action, a background job or a GraphQL resolver, or a client screen that loads data per row | `code-review-checklist/references/query-performance.md` | §4 | verifier |
| `PTR` | builds or changes a phone screen (as `COMPACT`) that shows server data in a vertically scrolling list or feed | `pwa-headless-ui/references/pull-to-refresh.md` | §8 | verifier |
| `DESIGN` | is a UI design task (UI spec with wireframes, layout options) | `ui-ux-design/references/design-gate.md` | §6 | leader (the user approves the UI spec in the chat) |
| `REAL` | builds or changes any user-facing screen, template pack or marketing page, or draws a design | `ui-ux-design/references/authentic-design.md` | §5 | verifier |
| `EASE` | same as `REAL` (always together) | `ui-ux-design/references/ease-of-use.md` | §3 | verifier |
| `CONN` | touches a mobile app or installed PWA that uses online data | `pwa-headless-ui/references/connectivity.md` | §10 | verifier |
| `FEEL` | touches navigation, page transitions, gestures, sheets/overlays or long lists | `pwa-headless-ui/references/native-feel.md` | §11 | verifier |
| `PWA` | touches the manifest, service worker, caching, offline fallback or update flow | `pwa-headless-ui/references/pwa.md` | Checks section | verifier |
| `CAP` | touches Capacitor config, plugins or the native shell (always together with `CAPFEEL`) | `pwa-headless-ui/references/capacitor.md` | Checks section | verifier |
| `CAPFEEL` | same as `CAP` | `pwa-headless-ui/references/capacitor-native-feel.md` | §10 | verifier |
| `ABUSE` | adds or changes a public or unauthenticated endpoint, a list/search/export endpoint, an upload or other endpoint that stores data per call, or an AI/agent feature | `security-review-checklist/references/automated-abuse.md` | sections §2–§9 (`ABUSE-3` = §3) | verifier |
| `E2E` | has its verifier write or change e2e specs (`BASE-55`) | `qa-verification/references/e2e-quality.md` | Checks section | the plan's reviewer, whose rows the verifier copies into the verdict file (`e2e-quality.md` §2); `E2E-3`, `E2E-5` self-attested by the verifier |
| `RESEARCH` | is the request research the user asked for before planning (dev-team Phase 2) | `dev-team/references/request-research.md` | §5 | leader |

- Acceptance criteria (`AC-n`, spec) and threat-model requirements (`SEC-n`, `$TEAM_WS/02_threat-model.md`) keep their own IDs and are reported the same way.
- Without a task board (a standalone review or frontend task), each agent picks the packs from "Applies when".
- A check that needs a tool or environment the task cannot use (a device, Xcode, an emulator) is `n-a` with the reason, never dropped.

## 3. `BASE` — rules for every task
1. **Scope**: only the task's files and behaviour change; every changed line traces to the task. No tidying of nearby code, comments or formatting; remove only imports, variables and helpers your change left unused. Older dead code and unrelated problems are noted, and fixed only when a round lists them (`COST-30`).
2. **Contracts**: request/response shapes, types, nullability and error codes match the design exactly; a wrong contract is reported `BLOCKED`, not changed.
3. **Tests first**: each acceptance behaviour has a test seen failing before the code existed, or the notes say why that is impractical and how it was verified instead.
4. **Evidence**: the notes hold the trimmed real output of the final related-test, lint and type-check/build runs.
5. **Heavy commands**: test runs, builds and e2e go through `$TEAM_BIN/run-heavy.sh`; no watcher, dev server, emulator or browser is left running.
6. **Language and comments**: code, comments, specs and notes are in English. A comment only marks a trap a reader would likely break (a non-obvious invariant, a required order, an outside quirk), in at most 3 lines (file header, directives and doc tags aside); it never restates the code, opens with the name it documents (Go aside) or tells history (previously, fixed a bug, task or round IDs). Remove such comments on lines the task changes. The guard denies most; `rule-checks.sh comments` lists the rest for the verifier.
7. **Commits**: none unless the user asked, except `$TEAM_STATE/memory/` files (leader, by name, alone if no commit is due).
   - Messages in imperative English; AI attribution (a `Co-Authored-By: Claude …` trailer, "Generated with Claude Code", 🤖) in commits and PR descriptions follows the project's `CLAUDE.md` or `.claude/settings.json` `attribution`, else the user's global instructions.
   - One commit per task, only its files and named team files (never `git add -A` or a whole folder), after `rule-checks.sh staged-media` and `stray-team-files`. A file that also holds another uncommitted task's changes (`task-diff` lists it): both committed in dependency order once `done`, never together. When: `BASE-24`.
   - Work stopped before `DONE` is committed only when the user asks to stop, alone, with "unreviewed" in its message.
8. **Dependencies**: none new without a stated reason (maintained, size/cost acceptable, no existing utility does it). A new dependency or version was published at least 14 days before, unless the user approved a newer one (its exact version in an approved plan counts).
9. **Security defaults**: input validated at the boundary, parameterized queries, an authorization check on every entry point, no secrets in code or logs.
10. **Test scope**: merged into `COST-26`.
11. **Shared tree**: no `git stash`, `checkout`, `restore`, `reset`, branch switch, or moving / deleting tracked files on the tree other agents share, except the files a removal task's board row lists. Until the user approved commits for this run, delete with plain `rm`, never `git rm`, `git mv` or `git add`. Red proofs without the change: `BASE-51`.
12. **Other repositories**: write nothing outside this repository unless the brief names that repository and its files and says the user approved it.
13. **Untracked files and shared environments**
    - Never delete an untracked file or directory without listing it and getting the user's yes (git cannot restore it), except files the team created in this run and recorded in a task's notes; the report lists those.
    - An `rm` path is literal, guarded (`"${X:?}/a"`) or on an `X` the command set to a literal; `rm -r` takes no `$(…)`.
    - Before and after installing, uninstalling or resetting anything on an environment that mounts the repository, take `git status`; a tracked file changed or gone is restored and reported.
    - Secrets files (`.env`) change only by named keys, after a backup; the notes list the keys.
14. **Waiting on your own command**: run it in the foreground through `run-heavy.sh` (it applies a timeout) or, when it may outlast the foreground limit, as a background task: work on or end the turn, you are resumed when it finishes, then report. No `sleep`/`until` loop, `sleep` of 30 s+ or second background task waits on it; no runs side by side (`&`, `xargs -P`, `parallel`; `COST-23`); no hand-back while it runs. A hung command is stopped and reported with its running step.
15. **Own processes only**: stop only background tasks you started, with `TaskStop <id>`; never `pkill`, `killall` or `kill` by name or pattern, never a command that stops shared daemons or stacks (`gradlew --stop`, `flutter daemon` shutdown, `docker compose down` / `stop` / `restart` of a stack others use). Report other stray processes to the leader.
16. **Reuse first**: before adding a feature, component, service, helper, endpoint, script or fixture, check `$TEAM_STATE/capabilities.md`, the plan's reuse notes, then a bounded search by name; use or extend what fits. The notes' `## Reuse` table holds what was needed, where it was looked for, and `reused <path>`, `extended <path>` or `new — <why nothing fit>`. Add new reusable things to the index.
17. **Shared toolchains and data**: no task installs or upgrades an SDK or shared tool (report a missing or wrong version; the leader installs it once) or writes into `$TEAM_TOOLS`. Scratch tests and probes that commit data outside a rolled-back transaction remove what they wrote, with the before/after count in the notes; committed tests: `BASE-27`.
18. **No sub-agents**: agents start none (the Agent tool, Workflow); tell the leader what could run in parallel.
19. **Notes from the start**: the notes file exists when work begins and gains a progress line after each step (read, red test, code, related tests, sweep, each checked flow with its result), times from `date`.
20. **Removal checks every reference**: before deleting code, strings, keys, routes, options or assets, search usages, dynamically built names included (prefixes such as `LABEL_`, interpolation, config and template files, other apps of the repo); what is still used stays. The notes list what was searched.
21. **Secrets stay out of tool output and team files**: no command prints a password, token, key or secret value, a whole environment or process arguments (`ps -eo pid,etime,comm`, or the listing piped into `$TEAM_BIN/rule-checks.sh mask`), and none is saved to `$TEAM_WS/`, `qa-artifacts/` or the notes; evidence is its length, a hash or the key name. The plugin masks known shapes in tool output, but not in that of a failed command; `<masked:…>` is never written back into a file. A generated secret lives only in a shell variable, unset after use; a session's environment file gets the command that fetches a token (`export NAME=$(…)`), never its value; any file that held a secret is deleted when the task ends.
22. **Names follow their place**: a new name (secret key, environment variable, client id, table, column, route, config key) follows its neighbours' convention in the same place; the notes give both. One value never gets two spellings within a layer.
23. **Every entry path**: a feature reachable in more than one way (admin action and CLI chain, web and mobile client, first run and re-run) has tests or runtime evidence for each path; the notes list the paths.
24. **No index or history changes**
    - Developers and verifiers never run `git add`, `git rm --cached`, `git reset`, `git restore --staged`, `git commit`, `git stash` or index plumbing (`git update-index`, `read-tree`, `write-tree`, `commit-tree`, `update-ref`), in a task worktree too; only the leader does (dev-team `references/worktrees.md` §6). A task's diff comes from `$TEAM_BIN/rule-checks.sh task-diff`.
    - A developer who resolved a merge conflict reports `DONE merge: <files>`; the leader stages them (`git -C <worktree> add -- <files>`).
    - Changes stay unstaged at `DONE`. When the user approved commits, the leader commits the row's files right after the DONE gate, before any verifier or re-check, so every verdict judges that commit; `git status --short` then lists, outside build output, only files of tasks whose developer still runs.
25. **Guard run before DONE**: the profile's `guard` command passed on the final code, exactly as the profile writes it, never narrowed to the changed files or one package; its trimmed output is in the notes, each part quoted as written (`rule-checks.sh guard-line <notes>`). A `run-heavy.sh` prefix and running its `&&` parts one by one are fine. No substitute counts: a missing mapping goes to the leader, who adds it to the profile (`rule-checks.sh guard-coverage`) before the DONE gate.
26. **Rewrite parity**: a re-implementation in another stack or framework covers every item of the plan's behaviour inventory (controls, states, errors and recovery paths, stored data and its keys); the notes map each item to the new code, and the verifier walks the list.
27. **Isolated tests restore shared data**: a test that writes a shared database, demo site or stack (accounts, permissions, settings, seeded records, global switches) skips outside the isolated test environment and restores everything it changed in `finally`. The verifier checks every new or changed test that writes outside a rolled-back transaction.
28. **Third-party code last**: code the project does not own (an open-source server or its extensions, a fork, another team's repository) changes only after the plan listed a solution on this project's side, then configuration of that system, each with why it does not work, and the user chose the code change explicitly.
29. **The user's signed-in browser**: used on a system outside this repository only after the user said yes for that page and purpose, read only, by one agent at a time in one tab for the whole task, the user's other tabs left alone (`ai-dev-team:qa-verification` → `references/browser-testing.md` §1 U); never read requests, headers, cookies or storage of authentication endpoints. Ask the user for data the agent cannot see otherwise.
30. **Checks clean up their data**: a check that creates records on a shared app or demo removes or cancels them through the app's API in `finally` of the same script, or runs against the profile's QA records (`ui_seed`); the notes show the created ids and that they are gone. Delete only those recorded ids (records, files, mails), never by name prefix or pattern such as `test_*`. Never fix state with hand-written SQL or hand leftovers to another task.
31. **Containers write as the user**: a container command that writes into a bind-mounted path runs with `--user "$(id -u):$(id -g)"` or writes under `$TEAM_WS/qa-artifacts/`; `git status` afterwards shows none of its files. Report a root-owned file that cannot be removed.
32. **Decisions honoured**: the diff keeps each decision on the brief's `Decisions` line (spec `D…`, `decisions.md`, `history.md`); contradicting one is `major` unless the user changed it.
33. **Target environment verified**: a change that relies on another system's state (a role, scope, client, flag, deployed image or migration) notes that assumption with how it was checked on the environment the user will use, or marks it `unverified on <env>`. A change across repositories lists their deploy order; after merge, check each running version there before telling the user to try it.
34. **Blocked step, next route**: at a step stopped by the permission system or the target (a bot wall, 401/403, a missing tool), stop, note it as `BLOCKED-STEP: <step> — <reason>` and report it to the leader at once. Switch without asking to an equivalent allowed route (another licensed source, an official API), never around the block; ask only when none exists.
    - Workarounds, for the leader too: sending a denied call again, or reaching its effect with another flag or wrapper (`git -C <dir>`, `xargs`, `find … | …`), a list file, or the work split over two calls.
    - A denial by the ai-dev-team guard has no equivalent route: stop, note it as `BLOCKED-STEP` and report it (`git update-index --add` after a denied `git add` is a workaround).
    - A denied outward action the user asked for (push, pull request, tracker comment) goes to the user as the ready command or link with the reason. Only when the cause is plain in the call (a line the project's policy forbids) may it be retried once without that cause, said to the user in the same message.
35. **User rules**: a complaint the user repeats (the same defect class twice, or "again", "many times") becomes a measurable `USER-n` line in `$TEAM_STATE/user-rules.md` ("order panel lines ≤ 44 px"; English per `BASE-52`), kept across runs and put in every later UI brief and design-QA checklist. Every `USER-n` that applies to the task's screens or area holds, measured as it says; a fail is `major`.
    - Conflict with a plugin rule on one element: never loosen either in a test on the agent's word. The leader records a decision with both rules and the options and asks the user, or while away takes an option that keeps both when one exists and lists it first in the report; a test allowance names that decision.
    - **Rewrite, never stack**: before writing a `USER-n`, `AC-n` or decision from a user's request, search `user-rules.md`, the spec and `decisions.md` for the same element, screen or behaviour. Rewrite an existing entry under its ID with `(rev D…)`; a replaced decision gets `superseded by D…` and leaves every brief. Add one only when none covers it. Briefs, rule lists and messages to running agents carry only the current text.
36. **App scope**: a feature outside the app's scope in the profile's `apps` line is `major` unless the user widened the scope, which updates the line.
37. **Live repro for runtime defects**: a fix of a defect found on the running app replays the reporter's exact steps on a build with the change (same widths, theme, input: "click, then hover"); the notes show them failing before and passing after. Add a unit, widget or golden test of the component the screen actually renders (found in its code, not by name); a `DONE` backed only by a test of another component or the theme goes back.
38. **Formatters on your own files**: formatters and auto-fixers (`prettier --write`, `eslint --fix`, `dart format`, `gofmt -w`) run only on the files the task changed; problems elsewhere are noted. Check-only commands and the `guard` (`BASE-25`) are not limited.
39. **Schema upgrade path**: a schema change ships the path that brings an existing install to it (the stack's migration or update script, run by the installer or `app_start`) and applies it to the shared demo that way in the same task, before / after check in the notes. A schema that reaches an existing database only by importing the install file by hand is `major`.
40. **Outward writes as the user**: before writing to a system outside this repository (tracker, pull request, chat), check the identity of the connector or CLI (the tracker's `whoami`, `gh api user`); if it is not the user, post nothing and give the user the text with the step to reconnect. A message for readers who do not work on the code says what they see and what to test, without endpoints, class names, file paths or error keys.
41. **No borrowed credentials**: no credential, token, cookie or session is read from a database, session store, browser profile (`profileState` aside) or log to act as a user; sign in with `test_logins` (or a test persona / sign-in link the app accepts). A role without one leaves the criterion `unverified`, asking the user to sign in.
42. **Test settings for every runner**: a change to test parallelism, timeouts, retries or resources states its value for the local machine and each CI runner (`runs-on`, runner size) and the service capacity it meets, and is done only after its CI run passed; a setting over a runner's resources or unstated for one is `major`. So is a test with a fixed wall-clock deadline (not a hang timeout; e2e: `E2E-7`): it waits on the event or a fake clock.
43. **Access fixes for everyone**: when a role cannot do what the decision allows, or can do what it forbids, the options change it for everyone the rule covers (code, or configuration in the repository). Granting a role or editing data for one account is only a temporary unblock, named when the user asks for one.
44. **Fakes walk the changed flow**: a client task on an app built on a fake or demo data adapter makes that adapter run the changed flow end to end, so the verifier walks it on the build; a criterion it can check only in widget or unit tests is `unverified on the build` with the missing fake step, never `pass`.
45. **Criteria live in the spec**: every `AC-n` a brief names is in the spec with the same text; one added during the run is written there with its `D…` entry before the brief that uses it (`BASE-35`). Verifiers judge against the spec; a brief criterion missing from it is a `fail` of this rule.
46. **Evidence on the final code**: runtime evidence (a walked flow, a real run of a script) names the commit or build id and comes after the last change to what it ran: the part's files, what they import, and a server part, schema or data it uses. Only such a change has a passed part tested again; what a round or quick pass changed is run again for real before the commit, and a stub or unit test does not carry an earlier real run forward. `qa-artifacts/` holds logs, outputs and images, never copies of source files or docs.
47. **Every reader of a fixed value**: a fix to how a value is computed or shown lists under `## Readers` in the notes every place that reads it, found by a search for the field, provider, getter or helper (screens, sheets, bars, prints, exports, fakes), each `fixed`, `already right` or `not affected — <why>`. The verifier checks it against its own search; a reader left out that still shows the old value is `major`.
48. **State read back, not assumed**: a report that something on a real machine or account is in a state (an option selected, a service running, a package installed) quotes the command that read it after the change and its output; progress lines, an exit code or the intended result are not evidence. A desktop or system integration task is not done on a virtual session alone: list the open check as `not verified on the real machine`.
49. **Usage read, not probed**: learn how an installed program or script is used from its docs, `man` page or source, never by running it with `--help`, `-h` or no arguments (an unhandled flag runs the real action); `--help` only once its source shows the flag is handled.
50. **Verifiers leave the tree alone**: a verifier adds, edits or removes no file in the tree under review (no temporary test, module, `mod` / import line or fixture) while a developer runs (guard); probes live under `$TEAM_WS/qa-artifacts/<task>/`. A check that needs code inside the project runs in the verifier's own copy outside the repository; a test that should stay is proposed in the report and added once the task is approved and the tree is free. The report lists every project file the verifier wrote, or `none`.
51. **Experiments undone from a copy**: before a temporary change to a project file (a mutation that proves a test red, a debug line), copy the file to `$TEAM_WS/qa-artifacts/<task>/`; edit nothing else in it meanwhile; undo by copying it back (`cp`), never by hand or with git. Before hand-back compare each file with its copy (`cmp` / `diff`, identical); the notes hold one line per file with the command and result. How many red-proof mutations: `COST-23`.
52. **Requests recorded and closed part by part**: the leader writes each user request or question once in the board notes as `REQ-n (<time>)`, never the user's message or part of it, quoted or pasted: one goal line, numbered checkable parts (`REQ-n.1`, `REQ-n.2`, …), then constraints and what is out of scope; short, in English, without greetings, repetition or tone. Specs, `AC-n`, briefs and decisions point to `REQ-n.m`.
    - Never guess the meaning: a point the leader cannot put into English for sure is asked back before work on it starts (while away that part waits as `blocked: needs user`), never kept in the user's words.
    - Literals stay as given, quoted after the word naming them or in backticks, only when they are the thing itself: on-screen text, error messages, numbers and values, names, paths, commands, URLs and reproduction steps.
    - A decision that closes a request as covered by a task names, for each part, the `AC-n` that proves it; a part without one becomes a new `AC-n` of that task (`BASE-45`) or its own task. One without that mapping is reopened before the verifier's brief; the verifier treats a part of the brief's `Decisions` line that no criterion proves as an open `major`, never a pass.
53. **Stored values outlive their reset**: a feature that keeps an outside value with a reset, expiry or validity time (a usage percent, a quota, a token, a cached status) has an acceptance criterion and a test where the stored value is older than its reset, once written in this run and once loaded from a previous one; it then shows as reset or unknown, never the old value. The verifier checks it on the build with the clock or stored time moved past the reset. A missing criterion is added (`BASE-45`) before the verdict.
54. **Own scratch folder**: output outside the project tree (builds, binaries, logs, a copy of the tree) goes only in the agent's own folder that its brief names, `$TEAM_WS/qa-artifacts/<task>/` or `<session scratchpad>/<task>-<role>/`; a build's target directory is `target-<role>/` inside it. Cleanup removes only that folder: never a generic name parallel agents can share (`tgt`, `target`, `build`, `out`, `tmp`), the scratchpad root or another folder in it. A `CLAUDE_CONFIG_DIR` for a check goes only in `<session scratchpad>/<task>-<role>/`, never under `$TEAM_WS`, is removed too, and is never handed to a session that keeps running. The report names the folder.
55. **e2e suite in the repository**: a feature with screens (web, PWA, desktop or mobile UI) proves the flows a user reaches through a screen with specs in the project's own e2e suite, committed with the task.
    - No e2e suite yet: the plan gets an `env` task (sonnet) before the first verifier of a screen task, beside the server tasks: the stack's usual tool (Playwright for web, PWA and Capacitor; Flutter `integration_test`; XCUITest or Espresso), config on the test stack with failure traces (`E2E-9`) and the page-health fixture (`E2E-6`), the profile's `test (e2e, one spec)` and `test (e2e, all)` verified, sign-in through `test_logins`, and one smoke spec that signs in and opens the main screen.
    - The verifier then writes the suite's specs from the approved test plan (`E2E`), named for the flow, not the task id; throwaway scripts stay for measured checks and probes.
    - The user declines a suite: the profile records `test (e2e, one spec)` as `none (user)`, the verifier keeps its flow scripts, and its verdict says no flow has a committed e2e spec.
56. **Simplest sufficient code**: no feature, option, setting or abstraction the brief does not ask for (one caller needs no interface or factory), and no handling for a case the code's own callers cannot produce.

## 4. `TOOL` — greenfield toolchain
1. Installed versions equal the design's `## Toolchain` table; anything not in it was looked up at install time, not recalled.
2. No beta, RC, canary or nightly; runtimes on the latest LTS where one exists.
3. Current config formats and official scaffolders; lockfile committed.
4. Any tool held below latest stable has its reason in the notes.

`TOOL` severity: `minor` for a version below the `## Toolchain` table or a legacy setup where a current one exists; `major` for a whole major behind, a pre-release in production dependencies, or an end-of-life runtime (security: `medium`, higher with known CVEs).

## 5. Assigning packs to tasks (planning)
List every pack whose "Applies when" matches in the task's `Rules` column, plus its `AC-n` and `SEC-n`; `BASE` and `COST` are implied. Assign by what the task touches, not by tags alone: a backend task for a CRUD entity gets `LIFE`, a list endpoint `ABUSE` and `QUERY`. When unsure, assign the pack.

## 6. Compliance report (developer)
Open another pack only for the section behind a rule the task exercises. Before `DONE`, add this section to the task notes, covering every rule ID of `BASE`, `COST` and the assigned packs (`COST` here is the agent range of `resource-budget.md` §6, without the leader-only items). A light-tier task (dev-team routing) reports only `BASE-1`, `BASE-2`, `BASE-3`, `BASE-4`, `BASE-9` and its assigned packs; `BASE-25`'s guard line, `COST-23`'s `## Proof results` (or its `n-a` line) and `COST-31`'s `## Self-review` stay as sections.

```markdown
## Rule compliance
| Rule | Status | Evidence |
|---|---|---|
| BASE-1 | pass | diff touches only src/features/orders/** |
| COMPACT-2 | pass | overflow-check.mjs at 360/390: ok — $TEAM_WS/qa-artifacts/T3/orders-sheet.png |
| COMPACT-4 | n-a | screen has no icon rows |
| USER-2 "panel lines ≤ 44 px at 390 px" | pass | overflow-check.mjs at 390: line height 40 px — $TEAM_WS/qa-artifacts/T3/panel.png |
```

- Status is `pass`, `n-a` or `fail`. `pass` needs evidence someone else can open: a test name, `file:line`, a command with its output, or an artifact path, not "checked" or "done". `n-a` needs the reason the rule cannot apply. `fail` means not done: fix it, or report `BLOCKED T{id}` with the rule ID and the reason. A rule not checked in this task is a `fail`, never a `pass`.
- A `USER-n` or project-rule row repeats the rule's text from the brief in quotes after its ID.
- A rule listed in §9 is proven only by its script: the command and its output. Run §9's `notes-table` check on this table before `DONE`.
- Rules the task does not exercise go on `n-a:` lines under the table, IDs sharing a reason grouped: `n-a: BASE-6, BASE-8 (no dependency change) · BASE-7 (no commit in this task)`. Every rule ID of `BASE`, `COST`, the assigned packs and the task's `AC-n`, `SEC-n` and `USER-n` appears exactly once, in a row or on an `n-a:` line; self-attested rules the task exercises keep their own row. A row per pack (`BASE | pass`) is sent back.

## 7. Rule check (verifier)
The verifier adds this table to its verdict, for every rule ID of the task except self-attested ones:

```markdown
## Rule check T{id}
| Rule | Result | Evidence |
|---|---|---|
| ARCH-1 | pass | lint output in notes; grep of src/features finds no reka-ui import |
| LIST-4 | fail | filter `status` stored in localStorage — src/features/orders/useOrders.ts:41 |
| COMPACT-3 | n-o | needs a rendered page |
```

- Result is `pass`, `fail` or `n-o` (not observable by this agent; say what it would take).
- Check the rule itself, not the developer's claim: open the evidence, then look at the code or the running app.
- A `fail` is also a normal finding with the rule ID in the title; severity follows the agent's checklist (a rule that protects data, access or a contract is at least `major` / `high`).
- Weak or missing evidence, or no `## Rule compliance` section, is asked for first; it is a `fail` plus a `major` finding ("unsupported compliance claim") when the rule is not met or the evidence cannot be produced.
- **The whole task diff**: read the diff itself (the task's commit, or `$TEAM_BIN/rule-checks.sh task-diff T{id} -- <task files>`), not the developer's description. The verdict carries a `## Files read` list: every changed file, `read` or `skipped — <why>` (generated files, lockfiles). Read response fields, serializers and log or audit output the task adds line by line (data leaks).

## 8. Leader gates
The brief, DONE, verdict-gate, coverage and ledger rules are in `references/gates.md` (leader only); "verdict gate item N" anywhere in the plugin means item N there.

## 9. Automated checks
A rule a script can decide is decided by the script. The scripts in `$TEAM_BIN` (absolute path in the brief) run from the project root, print `<RULE-ID> ok`, `<RULE-ID> n-a: <reason>` or one line per violation, and exit 1 on violations. A command below without a path is a subcommand of `$TEAM_BIN/rule-checks.sh`. **Candidates**: confirm each hit.

| Rule | Command | Run by |
|---|---|---|
| `ARCH-1` | `arch` — candidates | developer, verifier |
| `LIST-4` (list state) | `list-storage` — candidates | developer, verifier |
| `BASE-7` | `commits [base]` — only when commits were made | developer, verifier |
| `COST-5` (raw tabs), `BASE-29` | `raw-tabs` — candidates | verifier, leader |
| `COST-23` | `proof-table <notes>`, in the task's tree — stale, malformed, missing proof rows (`proof-hash <files>`: the hash); `fan-out` — scripts that start jobs side by side: candidates | developer, verifier, leader (DONE and verdict gates) |
| `BASE-25` (guard as written) | `guard-line <notes>` — every part of the profile's `guard` quoted, none narrowed | developer, leader (DONE gate) |
| `BASE-6` | `comments <id>` — added comment lines tagged `history`, `names-next-line`, `long-block` (guard-denied) or `other` (the verifier rules on each) | verifier |
| — (§6 table shape, verdict gate 18) | `notes-table <notes> <expected IDs>` — malformed rows, statuses other than pass / n-a, rows without evidence, IDs twice, expected IDs (the brief's pack ranges, `AC-3`) missing, `USER-n` rows without the quoted text | developer (before `DONE`), leader (DONE gate) |
| — (verdict gate 27, worktree base) | `worktree-base <worktree> [<base>]` — first-parent commits of the base (default: the main tree's HEAD) the worktree lacks | leader (before the first brief of a worktree task, DONE gate) |
| — (verdict gate 28, team files off task branches) | `worktree-team-files <worktree> [<base>]` — files under `.ai-dev-team/` the worktree changed since its merge-base with the base, uncommitted and untracked ones included | leader (before every commit on a worktree branch, before each merge back) |
| `TOOL-2` | `prerelease` — candidates | developer, verifier |
| `COMPACT-1`, `COMPACT-2`, `COMPACT-7`, `COMPACT-9`, `REAL-10`, `REAL-11`, `SWEEP-1` | `$TEAM_BIN/run-heavy.sh node $TEAM_BIN/overflow-check.mjs --widths <ui_widths> --themes <ui_themes> --touch 44 --empty 24 --scrollbars --shots $TEAM_WS/qa-artifacts/T{id} --sheet [--init <ui_seed>] <url>...` on the screens and states the task changed, with worst-case content (`resource-budget.md` §3) | developer (when the app can run), verifier |
| `COMPACT-6`, `SWEEP-5` (Flutter) | `flutter-overflow <saved flutter test output>` | developer, verifier |
| `REAL-2`, `REAL-4` | `ai-look` — candidates (seed data in fixtures, a brief that asks for gradient text) | developer, verifier |
| `SWEEP-3` (build id) | `build-id` — same tree, same id | developer, verifier |
| — (stray team files) | `stray-team-files` — team or third-party skill files outside `.ai-dev-team/` (`.superpowers/`, `_workspace*/`, `.claude/team/`, mockup code in the source tree); Phase 0 of every run and before a commit | leader |
| — (task diff) | `task-base T{id}` when the task starts (no commit per task); `task-diff T{id} [--stat] -- <task files>` for its diff | leader; verifier |
| `BASE-7` (team media) | `staged-media` before a commit with team files; `tracked-media` (`--fix` untracks) in Phase 0 | leader |
| `E2E-7` | `e2e-lint <id> \| -- <files>` — added spec lines: candidates | verifier, the plan's reviewer |
| — (environment) | `env-drift` — keys missing from `.env` against the example file; never values | leader (Phase 0), developer of an `env` task |

`$TEAM_BIN/rule-checks.sh all [base]` runs every check except `flutter-overflow`. A script that cannot run here (exit 2 from `overflow-check.mjs`: Playwright not installed) leaves the rule to the manual check in its reference file; say so in the evidence.
