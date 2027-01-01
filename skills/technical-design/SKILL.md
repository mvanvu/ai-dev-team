---
name: technical-design
description: "Turns a spec into a plan and task board: components, data model, contracts, decisions, risks, sized ordered tasks with rule packs; greenfield stacks. Used by the dev-team leader, or for 'plan' or 'pick a stack'. Not for UI visuals or specs."
---

# Technical design

The plan leaves the developer no architectural decision mid-task and tells the verifier which contracts to check. A plan written with `superpowers:writing-plans` must still contain what this procedure requires (contracts, decisions, toolchain, sizing), and the leader turns its tasks into the task board below.

## Procedure
1. Read the spec, project profile and the code in the affected area.
2. List affected and new components. Prefer extending: check `$TEAM_STATE/capabilities.md` and search by name before planning anything new, and write per task what it reuses (path) or why nothing fits (`BASE-16`).
3. Define the data model changes (fields, types, constraints, migrations) and **contracts** between modules: endpoint/function signature, request and response shapes with types and nullability, error codes.
4. Record decisions: for each non-obvious choice, the options, the choice and why.
5. Risks: what can break (migrations, performance, backward compatibility) and mitigation.
6. Break into tasks: 3–8 for a typical feature, each a coherent slice of one module.
   - Merge small changes in the same module (every task pays agent start-up and verification); split only past ~1–2 hours of work or the size in 6n. UI changes from the same approved screen group, component family or rebuilt bundle are **one task**. Foundation tasks (below) are exempt from these merges.
   - Each task leaves the build green: contract-defining tasks (schema, API) come before the code that calls them for real. A task never mixes server and client code (6f, 6k).
   - An integration or finishing task at the end (clean-up of a replaced kit, cross-screen behaviour, end-to-end fixes on the running app) holds at most **two** such jobs; what the end-to-end run finds goes to grouped fix rows after it (`COST-30`). A foundation task that several later tasks wait on (kit components, app shell, all strings, fake data) holds one: split it by file group at plan time, tokens and shared styles first, into the parts the dependants need; `Depends` cells name the kit rows whose parts the screen renders, not the whole kit.
   - A site template or theme builds on the CMS's or framework's default layouts, styled with CSS and tokens; it overrides only the views whose markup the approved design changes, listed by name. Repeating variants (colour presets, themes, sizes, locales, page types) are data plus one loop or generator, never hand-written copies.
   - `Files` lists every file the task will change, shared components, stylesheets, language files and tests included; a change to a shared component, style or layout primitive also names every screen and route that renders it (`SWEEP-4`). Two tasks whose files overlap, or that change the same frontend app's built bundle, get a dependency.
6a. Resource lists: one list component per resource, reused by its page and its picker (`ai-dev-team:pwa-headless-ui` → `references/list-page.md`). Every list endpoint contract includes `limit`/`offset` with a server maximum, `search`, allowlisted `order`, the filters, `ids` for picker labels, `{ items, total }` and the permission keys the server returns (user and per row, in the project's own naming).
6b. CRUD entities: decide per entity whether the lifecycle of `references/record-lifecycle.md` applies (active flag, trash/restore/purge, status filter, server-returned permission keys, bulk actions with single-row rules): by default yes for user-managed master data, no for child rows, join tables, settings, logs and messages. When the request did not say, it is an open question with the default as the proposal; never add trash, purge or permission endpoints the user did not agree to.
6c. Query shape: for every list, detail-with-children, export and bulk contract, name the relations and aggregates the response includes so they load in a fixed number of queries, and give clients a batch form (`ids`) instead of per-row requests (`ai-dev-team:code-review-checklist` → `references/query-performance.md`).
6d. Rule packs: fill the board's `Rules` column per `ai-dev-team:dev-team` → `references/rule-packs.md` §2 and §5.
6e. Integration points: files several tasks would each change by a line or two. Plan one small setup task first that adds every task's hook, every package the approved plan names and every platform permission, or note that the leader adds those registrations after each task; the tasks then list only their own files and run in parallel (`ai-dev-team:dev-team` → Phase 3 step 3). A chain of server tasks that waits only because of such a file is a planning defect.
   - Registrations: the app entry for overrides or providers, the router, a DI module, a barrel export, the nav menu, `AndroidManifest.xml` / `Info.plist`, dependency manifests with their lock files (`pubspec.yaml`, `package.json`, `composer.json`).
   - Shared language / string files and stylesheets: each task writes its keys or styles to its own file, or lists them for the leader to merge; concurrent tasks never edit the same one. Contract snapshots clients read (`contract.json`, an OpenAPI file): each task lists its keys and the leader merges them.
   - A schema file several tasks extend: each task gets its own migration file where the stack has them, otherwise the setup task adds every table, column and enum value from the plan's contracts.
   - Module-registration file (a crate or package root's module list, a `mod.rs`, an `__init__.py`, an `index.ts` re-export): the setup task adds every planned module line with an empty stub module; when it cannot, the plan states the merge route (`ai-dev-team:dev-team` → `references/worktrees.md` §4).
   - A build that rewrites outputs of several areas: parallel tasks run it only for their own outputs when the project can, otherwise the leader runs it once after they are `done`, its output committed as its own step.
6f. Contracts between parallel sides: every server contract a client screen task consumes is written in full, since both sides run at once by default: fields, types, errors, the page or bootstrap options the server hands the client, and the build output the client produces with the task that commits it. Anything left open makes the client wait.
6g. Other repositories and services: for each change outside this repository, list the options in the order of `BASE-28`, each with why it does or does not work; the user chooses a code change explicitly. Name every assumption about the other system's current state, how it is checked on the target environment, and the deploy order with the version check after merge (`BASE-33`). Say whether it is configuration only or code and why, the files, and the `env` task that brings it into the local stack `app_start` runs (a realm import, a sibling service's migrations, a secret placeholder); the user approves this list.
6h. Rewrites: before a feature is re-implemented in another stack or framework, write a behaviour inventory of the old one into the plan: every control, state, error and recovery path, stored data and its keys. Each item becomes an acceptance criterion of the rewrite tasks (`BASE-26`).
6i. Coverage: every screen and layout variant of the UI spec inventory and every `AC-n` of the spec belongs to at least one task (its title, files or `Rules` cell); add a task or a written reason for anything uncovered before the board is final.
6j. Seams: for every capability or contract field the plan adds or changes on the server (request fields it now reads, response fields, status transitions and error codes the client must react to), name the client task and screen that sends, shows or handles it; one with no client task is a planning gap, fixed by a client task or a written reason. A control or term several tasks draw has one meaning in the UI spec, and each of those tasks cites that line. Contract snapshots clients read list request keys as well as response keys.
6k. UI build route: for new or rebuilt screens on a runnable frontend, plan **screens on a fake adapter, then one wiring task**: the screen tasks build every screen and state on the app's fake or demo data adapter (fakes of existing endpoints from captured real answers, the contract test beside them; `ai-dev-team:ui-ux-design` → `references/design-gate.md` §5); one client task at the end swaps in the real API client and adds loading, error and permission handling, then the verifier walks the main flows on the real stack. Server capabilities the screens need and the server lacks become server tasks drafted from the adapter's interface. The plan names the route in one line (`UI route: fake adapter → wire in T{id}`), or why it does not apply (a screen that only changes server behaviour, a light-tier tweak of a screen already on the real API).
6l. Golden re-baseline: when a change alters the look of many screens (theme, kit, tokens), re-baselining the golden suites is one task after the last task that changes the rendered look, clean-ups and review fixes included; later tasks regenerate only their own files (`COST-15`). Until it is done the suites are `known-red` (`ai-dev-team:dev-team` → `references/gates.md` item 15).
6m. Critical path: write the chain of tasks the last task waits on (`critical path: V0 → V1 → V2 → V8 → sign-off`) and, for every other task, the earliest point it can start. A foundation task that needs only the spec or the contract (fake data and its adapter, server routes, strings, fixtures) and shares no file with the kit or shell task starts beside it. `Depends` names only what the task really reads; one added only for ordering is a planning gap.
6n. Size of tasks: the developer reaches the DONE gate at about 150k tokens and ~120 turns, leaving room for the fix round in the same context.
   - Non-screen task (kit and other foundation tasks too): any one of these is a reason to split it by component, layer or case group: it changes more than about three modules or adds more than about 600 lines of code and tests; its developer must read more than about three long plan, spec or threat-model sections; it carries two concerns a verifier would judge apart (an engine and its admin screens); it carries a long verification run (`COST-23`); an earlier task of the same shape passed ~200k before its DONE gate or returned `SPLIT` or `HANDOVER`: the leader re-sizes the remaining ones of that shape before briefing them and notes it on the board. What such a task has left: `ai-dev-team:dev-team` → `references/gates.md` **Split and hand-over**.
   - Screen tasks: a screen with its dialogs, sheets, goldens, text-fit and compliance table is usually two: **build** (opus: the screens, states and logic, related tests green) and **finish** (`sonnet`, depending on the build: goldens once, `golden-diff --pair` sheets, text-fit and touch checks, web build, the compliance table). More than ~4 dialogs or sheets, or ~40 goldens: split the build by dialog group as well.
6o. e2e suite: when the feature has screens and the profile has no `test (e2e, one spec)` (and not `none (user)`), add the `env` task of `BASE-55`, before the first verifier of a screen task and beside the server tasks.
7. When the UI spec / threat model exist, reconcile them: add UI tasks per screen/component and the `SEC-n` requirements to the relevant tasks. A contradiction between spec, UI spec and threat model goes to the user, not into a guess.

## Greenfield
Propose the stack with a directory layout and a test scaffold. For a part whose technology the user has not named, recommend the default below; list an alternative only when the spec gives a concrete reason the default does not fit.

### Default stack
| Part | Default | Notes |
|---|---|---|
| Backend | **NestJS** (TypeScript) | Modules per domain, DTO validation with `class-validator`, OpenAPI from decorators |
| Database | **PostgreSQL + Prisma** | Prisma schema and migrations; raw SQL only for queries Prisma cannot express |
| Caching | **Redis** | Cache, rate-limit counters, queues (BullMQ) and sessions when needed |
| Frontend | **Vue 3 + TypeScript** | Mobile-first PWA on the headless core-component + template-pack architecture with `reka-ui` (`ai-dev-team:pwa-headless-ui`) |

- Per part: the user's choice wins, then what the existing project has (`tooling_policy: keep-existing`); the default fills only parts both unspecified and new, and only when the spec needs them.
- Record the defaults in `## Toolchain` and `## Decisions` (`Choice: default stack`). Mobile app: the platform the user chose (Flutter — recommended, Capacitor wrapping the PWA, or native Swift/Kotlin); no choice recorded → `needs-user-decision` with those three options. Mark the stack `needs-user-approval`; do not proceed past planning until approved.

### Latest-stable toolchain
New projects, and new apps or packages added to an existing repo, start on the **latest stable** build tools, runtimes and frameworks:
- Look every version up when designing, never from memory: `npm view <pkg> version` (or `dist-tags`), `pnpm view`, `pip index versions <pkg>`, `uv`/PyPI, `cargo search`, `go list -m -versions`, `flutter --version` on the stable channel, Gradle / Android Gradle Plugin / Kotlin / Xcode release notes, or the context7 docs MCP when available.
- Stable only: no beta, RC, canary or nightly. The latest LTS where the runtime has an LTS line (Node.js, JDK).
- Check compatibility before a new major (framework ↔ build tool ↔ plugins, e.g. Vite ↔ `vite-plugin-pwa`, Capacitor ↔ its plugins, Flutter ↔ key packages); when a required library does not support it yet, take the newest compatible version and write the reason.
- Prefer the current generation of a tool (official scaffolder at `@latest`, current config formats such as ESLint flat config, current package manager).
- Record the result in `## Toolchain`; developers install exactly these versions and commit the lockfile.
- Existing projects keep their versions; upgrading is a task only when the user asks for it.

## Template: `$TEAM_WS/02_plan.md`

```markdown
# Design: <feature>
## Overview
## Components (affected / new)
## Data model
## Contracts
### <METHOD /path or function>
- Request: { field: type, ... }
- Response 200: { ... }
- Errors: 400 {code}, 403 {code}, ...
## Decisions
| Decision | Options | Choice | Why |
## Toolchain (greenfield / new app only)
| Tool | Version | Checked via | Date |
## Risks & mitigation
```

## Template: `$TEAM_WS/02_tasks.md` (task board)

```markdown
Planned: T1, T2, T3

| ID | Task | Owner | Depends on | Tags | Rules | Files | Verify with | Status | Rounds | QP |
|----|------|-------|-----------|------|-------|-------|-------------|--------|--------|----|
| T1 | Add order table migration | be | - | - | LIFE | migrations/... | `<test cmd>` | todo | 0 | 0 |
| T2 | GET/POST /orders endpoints | be | T1 | security | LIFE, ABUSE, QUERY, AC-1, AC-2, SEC-1 | src/... | `<test cmd>` | todo | 0 | 0 |
| T3 | Order list + form screens | fe | T2 | ui | ARCH, COMPACT, LIST, LIFE, SWEEP, AC-3 | web/... | `<test cmd>` | todo | 0 | 0 |
```
`Planned:` names every row ID by ID on one line (no ranges), written once before the first developer on every route, never extended for a finding; later approved scope gets reason `user` (`COST-30`).
Every task is built by a `developer` agent. Owner is the task's one side: `be` server (schema, APIs, jobs, integrations, infra) or `fe` client (web, PWA, Capacitor, Flutter, native). Tags: `ui`, `pwa`, `mobile`, `security`, `shared-dispatch` (the task changes code every feature passes through: key or event routing, request dispatch, permission checks; it runs `per-task` in a batch build, `COST-38`).
Rules: 6d plus the task's `AC-n` and `SEC-n`; `BASE` and `COST` are not written.
A later row needs a reason (`COST-30`), goes on this board (a `02_tasks-<x>.md` is refused) and takes an unused ID (rows, log, notes). Status values: `todo | in progress | review | fix | done | blocked`. QP counts quick passes (at most 2 per task), Rounds fix rounds (limit and `blocked`: `ai-dev-team:dev-team` → `references/gates.md` **Fix rounds**); the leader owns both columns.
