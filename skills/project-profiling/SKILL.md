---
name: project-profiling
description: "Surveys a repo and writes $TEAM_STATE/project-profile.md: stack, verified test/lint/build/audit commands, conventions, UI presence, resource budget. Used by the dev-team leader or for 'scan the project'. Not for review or design."
---

# Project profiling

The project profile is the team's shared source of truth: which test command the developer runs, what qc checks, which audit tool the reviewer uses. Errors here propagate to every later step, so record only what you verified.

## Procedure

1. **List stack marker files** (Glob at root and two levels down):
   `package.json`, `pnpm-lock.yaml`, `yarn.lock`, `composer.json`, `pyproject.toml`, `requirements*.txt`, `go.mod`, `Cargo.toml`, `pom.xml`, `build.gradle*`, `Gemfile`, `pubspec.yaml`, `*.csproj`, `Dockerfile`, `docker-compose*.yml`, `Makefile`, `.github/workflows/*`, `.gitlab-ci.yml`.
2. **Detect UI**: web (React/Vue/Svelte/Angular/Next/Nuxt, Twig/Blade templates), mobile (React Native, Flutter `pubspec.yaml`, `android/`, `ios/`, Swift/Kotlin). Record `ui: none | web | mobile | web+mobile`. Record `mobile_platform`: `flutter` (`pubspec.yaml`), `capacitor` (`capacitor.config.*`), `react-native`, `native` (Swift/Kotlin projects without Capacitor), else `none`.
   Also record frontend architecture facts: PWA (`vite-plugin-pwa`, `manifest.webmanifest`, service worker), Capacitor (`capacitor.config.*`, its `server.url`), headless library (`reka-ui`, `radix-ui`, `@radix-ui/*`, `react-aria-components`), and template packs (`src/templates/*`, active template selection).
3. **Find commands** in package.json `scripts`, `Makefile`, composer scripts, and CI config. CI config is usually the most trustworthy source because it actually runs.
4. **Run** each test/lint command (with a sensible timeout; heavy ones in the background through the wrapper, keeping only the trimmed result). Record `verified` / `failed: <key error>` / `not-run: <reason>`. Run them on a clean tree and compare `git status --short` before and after: a command that rewrites files (a formatter inside `analyze`, a lint with auto-fix, a generator) gets `writes: <what>` in its row and a per-file form for tasks (the same tool on the changed files only, `BASE-38`); the whole-tree form stays for sign-off or is dropped. No test runner, lint or type-check at all → record `tests: none` / `lint: none` / `typecheck: none` in the front matter, so rules that need them are `n-a` instead of failing every task.
4a. **Frontend architecture** for routing: record `frontend_arch: headless-core` only when the repo already uses the headless core-component layering (`src/ui/core`, template packs); otherwise `frontend_arch: <framework>-conventional` (e.g. `angular-conventional`, `blade-templates`). Developers follow the project's own conventions unless it is `headless-core` or a new frontend.
5. **Conventions**: read 3–5 representative files per kind (controller, service, component, test) to extract naming, layout, test framework and assertion style.
5a. **Capability index** — write `$TEAM_STATE/capabilities.md` when it is missing (committed with the team files): one line per reusable piece the project already has, grouped by kind — services and integrations, shared UI components and layouts, hooks and helpers, API endpoints by resource, scripts and make targets, test fixtures, factories and seeds — each as `` `path` — what it does `` (from the directory layout, exports and route lists; no deep reading). A `## Pages` table maps the names users call pages and screens ("Orders", "Kitchen") to their routes or files, so a request naming a page reaches the right one. It is what developers check before building something new (`BASE-16`) and what the plan's reuse notes come from. Developers append what they add that others can reuse; a re-profile refreshes it.
6. **Security tooling**: record the dependency audit command for the stack (`npm audit`, `composer audit`, `pip-audit`, `govulncheck`, ...).
7. **Resource budget** — so parallel agents do not saturate the machine:
   - **Team scripts stay in the plugin** — nothing is copied into the project, so a plugin update never leaves stale copies behind. `$TEAM_BIN` is the absolute path of this skill's `references/` directory (the base directory given at the top of the loaded skill + `/references`; without it, the newest `~/.claude/plugins/cache/*/ai-dev-team/*/skills/project-profiling/references`). It holds every team script, listed in `ai-dev-team:dev-team` → `references/team-paths.md` (`TEAM_BIN` row); `run-heavy.sh` starts heavy commands by the machine's load, at low CPU priority (`--status` shows what runs). The profile writes commands with the literal `$TEAM_BIN/…`; the leader resolves it and the other team paths once per session (`ai-dev-team:dev-team` → `references/team-paths.md`) and agents call the scripts by the absolute path in their brief.
   - `build_gb` = the peak RAM of one build-and-test run of the project (measured once with `/usr/bin/time -v` through the wrapper, else 3 for a compiled stack and 1.5 otherwise): what `run-heavy.sh` counts for a command until it has measured a run of it (no field: 1.5). Jobs and memory cap follow the load at the start (`ai-dev-team:dev-team` → `references/resource-budget.md` §2); delete `heavy_slots`, `heavy_workers` and `heavy_min_free_gb`, which are no longer read. `build_mode` = `per-task` unless the user chose `batch` (`COST-38`: asked once at Phase 0 for a compiled stack whose one build passes ~1 GB of RAM or ~5 minutes; it is a project decision and lives in the profile). `max_agents` (developers at once, per leader session) and `max_verifiers` (reviewers, qc and other read-mostly agents at once) are machine values: the leader sizes them from CPU, RAM and disk at Phase 0 into `local.md` (`ai-dev-team:dev-team` → Resource budget), 5 and 6 when the machine cannot be measured; they are recomputed at every Phase 0, so a stored or user-given number never overrides the machine. `build_cache` = the stack's shared build or test cache that every worktree and qc build reuses (a compiler cache such as `sccache` or `ccache`, the bundler's or monorepo tool's cache directory, Gradle's build cache, a test runner cache), set as environment values in `local.md` and in every brief's export line, with the cache folder outside the worktrees; `none` when the stack has none; a compiled stack (Rust, C/C++, Swift, Kotlin / Gradle, Scala) never has `none` — without a compiler cache, one shared build output directory for every worktree and verifier is set instead (`COST-37`). `disk_floor_gb` (free GB below which no task that builds into a new build output directory starts, `COST-22`) = 20, or the size of one full build of the project times 3 when that is larger. Only when `ui` is `web` or `web+mobile`: `ui_widths` = the widths of the devices the app targets plus one width inside every breakpoint tier its CSS or design tokens define (a phone-first app with tablet and desktop layouts: e.g. `360,390,768,1024,1280,1440,1920`; a phone-only app: `360,390,430`; a desktop-only console: `1280,1440,1920`); `ui_themes` = the themes the app ships (`light,dark` when it has a dark mode, else `light`); `ui_theme_set` = how to switch theme when it is not `prefers-color-scheme` (a `--theme-set` snippet such as `document.documentElement.dataset.theme = theme`); `ui_seed` = how to load worst-case content (longest names, many items, large amounts) for the sweep — seed scripts in `$TEAM_STATE/seed/` passed with `--init`, or URLs / fixture commands; `none yet` until a task builds one; for a monorepo, one set per app in its subsection. Otherwise write `ui_widths: none`. Flutter/native apps record `ui_sizes` (the device sizes for widget/golden tests) instead.
   - Write every heavy command (full/module test runs, builds, e2e, audits, native builds) in the Commands table already wrapped and worker-capped. Tools that read `CARGO_BUILD_JOBS`, `CMAKE_BUILD_PARALLEL_LEVEL`, `MAKEFLAGS` or `RUST_TEST_THREADS` need nothing; any other gets the wrapper's job count as its worker flag, e.g. `$TEAM_BIN/run-heavy.sh sh -c 'npx vitest run --maxWorkers=$AI_DEV_TEAM_JOBS'` (single quotes: the wrapper sets the variable; no fast lane for `sh -c`); without the wrapper, a plain number. Worker flags (N = that value): Vitest/Jest `--maxWorkers=N`, pytest-xdist `-n N`, ParaTest `--processes=N`, Go `-p N`, Gradle `--max-workers=N`, Maven `-T N`, `flutter test -j N`, Playwright `--workers=N`, `cargo test -j N`, `make -jN`. Docker-based runners: add `--cpus=N` or set it in the compose file used for tests. Record also the light command for a single test file, unwrapped outside compiled stacks.
7a. **Per-task test scope** — record what a developer runs per task, so it never defaults to the whole suite:
   - `test (related)`: a command that takes the changed files and runs only the tests that import them — `vitest related --run <files>`, `jest --findRelatedTests <files>`, `pytest <test paths>`, PHPUnit / Go / Cargo with the test files of the touched module. Cap workers. Verify it on one file.
   - `test (full)`: the whole suite, marked sign-off only. A "module" command that covers the whole app is the full suite, not a per-task command.
   - `test (smoke)`: one test file per suite and module the full suite covers (each product, package or app with its own schema), run by the Phase 0 stack check on a new machine or a fresh database. Record `full_minutes:` (measured) on the `test (full)` line once a full run finished, for the `AI_DEV_TEAM_TIMEOUT` of later runs (`ai-dev-team:dev-team` → `references/resource-budget.md` `COST-18`).
   - `guard`: one fast command for the pre-DONE check (`BASE-25`) — the project's guard / architecture / static tests and lint of the changed files, accessibility lint where the stack has one, and every **meta test**: a test that scans the source tree or docs instead of exercising one unit (find them with one grep over the test directories for `glob(`, `RecursiveDirectoryIterator`, `readdir`, `scandir`, `fs.readdirSync`, `docs/`) — `$TEAM_BIN/rule-checks.sh guard-coverage` lists the meta tests the profile's `guard` and `## Guard map` do not cover yet, for every app of the repository; it grows when a recurring defect class becomes an automated check.
   - `## Guard map`: also maps design tokens, palettes and sample-data images to the widget and golden suites of every app that reads them; golden tests use their own fixed fixture images, never the project's sample data. Which guard / architecture / lint-style tests to run for which changed paths (e.g. `*.vue` → the component-class guard; `app.css` → the stylesheet guard; language files → the parity test). Per task only the mapped guards run, never every guard suite.
   - Whether builds write tracked files (bundles, hashed assets): record it under `## Environment issues` — such builds make parallel developers on one tree collide.
7b. **App start** — record `app_start`: the command that brings up the app or demo the team checks against (dev server, `docker compose up -d --wait`, plus any known follow-up such as recreating a proxy container that shares another container's network), the readiness check (`curl -fsS <url>` once, after the wait), and where the URL comes from (`http://localhost:${HTTP_PORT}` from `.env`, the dev server's printed URL). Run it once to verify it; leader and qc start the app with it instead of rediscovering the steps. Record with it: how failure shows (a script that prints `FAILED:` and still exits 0 is read for that line, not by its exit code), the services whose code is bind-mounted and must be restarted when it changes (a stub or worker started once keeps old code), and the sibling services in the stack whose migrations or imports must be current (`app_start` runs them or reports what is pending). Record also the test login per role the team may use on this stack (a test persona, a sign-in link, a seed account, or the env key names that hold a demo login) in `test_logins` — key names only, never values — so qc never stops for a missing admin login and nobody hunts for credentials. A step the team finds during a run that the app needs to stay current (a container to restart after a build, a cache to clear, a seed to rerun) is added to `app_start` in the profile at once, so the next run and qc use it; it goes into the project's own docs (`CLAUDE.md`, a gotchas file) only when the user agrees. Also run `$TEAM_BIN/rule-checks.sh env-drift` and record missing keys under `## Environment issues` — a local `.env` older than its example file builds and installs incomplete packages.
8. **Rule check scripts**: `$TEAM_BIN/rule-checks.sh` and `$TEAM_BIN/overflow-check.mjs` run from the plugin with the project root as the working directory. `overflow-check.mjs` and every browser check need Playwright. Find it once here — the project's own `node_modules`, then `$TEAM_TOOLS`; when neither has it, install it into `$TEAM_TOOLS` (`npm init -y && npm i -D playwright && npx playwright install chromium --only-shell`, plus `npx playwright install webkit` when a qc check needs WebKit) — and record the directory as `playwright_dir`. Agents get it as `PLAYWRIGHT_DIR` in their brief and never search the file system for it. Never add Playwright to the project's own manifest. Developers and qc run them as evidence for the rules a script can decide (`ai-dev-team:dev-team` → `references/rule-packs.md` §9).
9. Write the profile using the template below. Monorepo with several stacks or apps: one subsection per package/app with its own commands, `ui`, `ui_widths` and `ui_themes`.
   - **Each field once, in front matter**: a field the template has goes in the front matter (or the app's subsection in a monorepo), once; a missing field found later is added there, never appended to the body or written a second time.
   - **Portable vs machine fields**: the profile is committed and read on every machine, so it holds only what is true everywhere, with paths relative to the repo root. Machine-specific values — `playwright_dir`, `build_gb`, `max_agents`, `max_verifiers`, the resolved app URL and port, local tool paths (an SDK installed under `$TEAM_TOOLS`, a pinned toolchain the project's scripts require), `device_preview` — go in `$TEAM_STATE/local.md` (same front-matter format, git-ignored by `.ai-dev-team/.gitignore`), checked and filled on each machine in Phase 0. "The profile's `playwright_dir`" means that file's value.

Empty repo: write `status: greenfield`, `tooling_policy: latest-stable`, skip steps 3–6 but still do steps 7–8 (budget, script check); the leader profiles again right after the scaffold task. Existing projects get `tooling_policy: keep-existing`.

## Profile template

```markdown
---
updated: YYYY-MM-DD
status: active | greenfield
tooling_policy: latest-stable | keep-existing
ui: none | web | mobile | web+mobile
mobile_platform: none | flutter | capacitor | native | react-native
frontend_arch: none | headless-core | <framework>-conventional
tests: present | none
build_cache: <environment values of the shared build cache, e.g. RUSTC_WRAPPER=sccache SCCACHE_DIR=~/.cache/sccache; none>
build_mode: per-task | batch
disk_floor_gb: 20
test_isolation: <per app: worktree (tests read only their own checkout) | shared-tree (tests run on the main tree mounted into a container, or on one shared database, so a worktree does not isolate them)>
app_start: <command that starts the app or demo and waits until it answers; URL source, e.g. http://localhost:${HTTP_PORT} from .env; none>
ui_widths: none | <comma-separated widths>
ui_themes: light | light,dark
ui_theme_set: <js snippet, only when not prefers-color-scheme>
ui_seed: <$TEAM_STATE/seed/<name>.js per screen group, or URLs / fixture commands; none yet>
ui_flows: <$TEAM_STATE/flows/<name>.mjs — reusable UI steps (login, open record, open dialog); none yet>
test_logins: <one line per role the team signs in as on the app_start stack: role → env key names holding user and password (never values), or a test persona / sign-in link; e.g. admin → DEMO_ADMIN_USER / DEMO_ADMIN_PASSWORD; none>
design_taste: usability-first <plus lasting look-and-feel preferences the user stated, e.g. bright energetic palette, or a style preset of ui-ux-design such as technical dense>
apps: <each app of the repo and its scope, e.g. admin-web = back office: users, roles; none>
test (parallel): <the project's parallel test mode, if any — sign-off only, never per task; none>
---
# Project Profile

## Stack
| Part | Technology | Version | Source |
|---|---|---|---|

## Commands
| Purpose | Command | Status |
|---|---|---|
| test (related, per task) | e.g. `npx vitest related --run --maxWorkers=2 <changed files>` | verified |
| test (single file, light) | ... | verified |
| check (compile only, no tests) | e.g. `$TEAM_BIN/run-heavy.sh cargo check --all-targets` — the only compiler command a `batch` task runs (`COST-38`); in a compiled stack every compiler command, this one too, goes through the wrapper (`COST-37`) | verified |
| test (e2e, one spec) | e.g. `$TEAM_BIN/run-heavy.sh sh -c 'npx playwright test e2e/<spec> --workers=$AI_DEV_TEAM_JOBS'` — per task; the whole e2e target is sign-off only; `none` when the project has no e2e suite (set up by the `BASE-55` task), `none (user)` when the user declined one | verified |
| test (e2e, all) | e.g. `$TEAM_BIN/run-heavy.sh sh -c 'npx playwright test --workers=$AI_DEV_TEAM_JOBS'` — sign-off only | verified |
| test (full, sign-off only, heavy) | $TEAM_BIN/run-heavy.sh ... | verified |
| lint | ... | ... |
| ci (fast) | the format and lint commands of the CI jobs that run on push, as CI runs them (whole project, check mode), e.g. `cargo fmt --all --check && cargo clippy --workspace --all-targets -- -D warnings` | verified |
| ci (tests) | the CI test command with its no-fail-fast flag, through the wrapper; CI jobs that need secrets, services or another OS are listed after it as `not local: <job> — <reason>`; `none` when the project has no CI (`COST-14`) | verified at its first run |
| build | ... | ... |
| security audit | ... | ... |

## Guard map
| Changed paths | Guard tests to run |
|---|---|
| ... | ... |

## Layout & key modules
- `path/` — role

## Code conventions
- ...

## Environment issues
- ...
```

`$TEAM_STATE/local.md` (git-ignored, one per machine):

```markdown
---
updated: YYYY-MM-DD
playwright_dir: <directory whose node_modules has Playwright: the project root, an existing install, or $TEAM_TOOLS; none>
framework_src: <where the framework's own source is readable, e.g. vendor/<framework> or a path inside the app container; none>
leader_guard: on   # the user may set off; the leader never changes it
max_agents: N   # these two: record only
max_verifiers: N
heavy_cpu_pct: <hard CPU cap of one heavy command in % of the threads, only when the user asks for one; omit for none>
heavy_max_gb: <hard RAM cap of one heavy command; omit for the RAM free at its start; 0 = none>
build_gb: <peak RAM of one build-and-test run, measured or estimated>
app_url: <the app URL on this machine, e.g. http://localhost:8080>
tools: <local SDK or tool paths the commands need, e.g. flutter=~/.local/state/ai-dev-team/flutter/bin/flutter; none>
device_preview: <modes of $TEAM_BIN/device-preview.mjs this machine supports: web, url, apk, android-pair (needs adb); none>
---
```

Below the front matter, `## Temporary` lists environment values changed only for a test (a site URL set to a LAN address, a CORS origin, a switched style): `<what> — was <old value>, undo: <command or step>, set <date>`. Entries are removed when reverted; Phase 0 asks about any that remain. `## Test self-service` keeps the user's answers about local test-environment steps (`ai-dev-team:dev-team` → `references/test-environment.md`): `<kind of step> — always | ask | never, <date>`.
