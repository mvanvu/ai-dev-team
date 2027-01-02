---
name: project-profiling
description: "Surveys a repo and writes $TEAM_STATE/project-profile.md: stack, verified test/lint/build/audit commands, conventions, UI presence, resource budget. Used by the dev-team leader or for 'scan the project'. Not for review or design."
---

# Project profiling

Every later step reads the project profile, so record only what you verified.

## Procedure

1. **List stack marker files** (Glob at root and two levels down): `package.json`, `pnpm-lock.yaml`, `yarn.lock`, `composer.json`, `pyproject.toml`, `requirements*.txt`, `go.mod`, `Cargo.toml`, `pom.xml`, `build.gradle*`, `Gemfile`, `pubspec.yaml`, `*.csproj`, `Dockerfile`, `docker-compose*.yml`, `Makefile`, `.github/workflows/*`, `.gitlab-ci.yml`.
2. **Detect UI**: web (React/Vue/Svelte/Angular/Next/Nuxt, Twig/Blade templates), mobile (React Native, Flutter, `android/`, `ios/`, Swift/Kotlin). Record `ui: none | web | mobile | web+mobile` and `mobile_platform`: `flutter` (`pubspec.yaml`), `capacitor` (`capacitor.config.*`), `react-native`, `native` (Swift/Kotlin without Capacitor), else `none`. Also record PWA (`vite-plugin-pwa`, `manifest.webmanifest`, service worker), Capacitor's `server.url`, the headless library (`reka-ui`, `radix-ui`, `@radix-ui/*`, `react-aria-components`) and template packs (`src/templates/*`, active template selection).
3. **Find commands** in package.json `scripts`, `Makefile`, composer scripts and CI config (the most trustworthy source).
4. **Run** each test/lint command on a clean tree (with a timeout; heavy ones in the background through the wrapper, trimmed). Record `verified` / `failed: <key error>` / `not-run: <reason>`.
   - Never run `test (full)` or `test (e2e, all)` here: check that its script or target exists, record `not-run: sign-off`, and run `test (smoke)` instead. A refresh reruns only commands whose definition or toolchain changed.
   - Compare `git status --short` before and after: a command that rewrites files gets `writes: <what>` in its row and a per-file form for tasks (`BASE-38`); the whole-tree form stays for sign-off or is dropped.
   - No test runner, lint or type-check at all → `tests: none` / `lint: none` / `typecheck: none` in the front matter, so rules that need them are `n-a`.
4a. **Frontend architecture**: `frontend_arch: headless-core` only when the repo already uses the headless core-component layering (`src/ui/core`, template packs); otherwise `<framework>-conventional` (e.g. `angular-conventional`, `blade-templates`), and developers follow the project's own conventions.
5. **Conventions**: read 3–5 representative files per kind (controller, service, component, test) for naming, layout, test framework and assertion style.
5a. **Capability index**: write `$TEAM_STATE/capabilities.md` when it is missing (committed): one line per reusable piece, `` `path` — what it does ``, grouped by kind (services and integrations, shared UI components and layouts, hooks and helpers, API endpoints by resource, scripts and make targets, test fixtures, factories and seeds), from the directory layout, exports and route lists, no deep reading. A `## Pages` table maps the names users call pages and screens ("Orders") to their routes or files. Developers append to it (`BASE-16`); a re-profile refreshes it.
6. **Security tooling**: the stack's dependency audit command (`npm audit`, `composer audit`, `pip-audit`, `govulncheck`, ...).
7. **Resource budget**:
   - **Team scripts stay in the plugin**: nothing is copied into the project. `$TEAM_BIN` is the absolute path of this skill's `references/` directory (the base directory given at the top of the loaded skill + `/references`; without it, the newest `~/.claude/plugins/cache/*/ai-dev-team/*/skills/project-profiling/references`). The profile writes commands with the literal `$TEAM_BIN/…`; the leader resolves the team paths once per session (`ai-dev-team:dev-team` → `references/team-paths.md`, which lists every script), and agents use the absolute path in their brief.
   - `build_gb`: the peak RAM of one build-and-test run (measured once with `/usr/bin/time -v` through the wrapper, else 3 for a compiled stack and 1.5 otherwise). Delete `heavy_slots`, `heavy_workers` and `heavy_min_free_gb`, which are no longer read.
   - `build_mode`: `per-task` unless the user chose `batch` (`COST-38`); kept in the profile.
   - `max_agents` (developers at once, per leader session) and `max_verifiers` (verifiers, research lenses and Workflow agents at once): the leader sizes them from CPU, RAM and disk at every Phase 0 into `local.md` (`ai-dev-team:dev-team` → Resource budget), overriding any stored or user-given number; 5 and 6 when the machine cannot be measured.
   - `build_cache`: the stack's shared build or test cache for every worktree and verifier build (`sccache`, `ccache`, the bundler's or monorepo tool's cache directory, Gradle's build cache, a test runner cache), as environment values in `local.md` and in every brief's export line, the folder outside the worktrees; `none` when the stack has none. A compiled stack never has `none`: without a compiler cache, one shared build output directory (`COST-37`).
   - `disk_floor_gb` (`COST-22`): 20, or three times one full build of the project when that is larger.
   - `ui: web` or `web+mobile` only (one set per app in a monorepo), else `ui_widths: none`: `ui_widths` = the widths of the target devices plus one inside every breakpoint tier of the CSS or design tokens (phone-first with tablet and desktop layouts: `360,390,768,1024,1280,1440,1920`; phone-only: `360,390,430`; desktop-only console: `1280,1440,1920`); `ui_themes` = `light,dark` when it has a dark mode, else `light`; `ui_theme_set` = how to switch theme when it is not `prefers-color-scheme` (a `--theme-set` snippet such as `document.documentElement.dataset.theme = theme`); `ui_seed` = how to load worst-case content (seed scripts in `$TEAM_STATE/seed/` passed with `--init`, or URLs / fixture commands; `none yet` until a task builds one). Flutter/native apps record `ui_sizes` (device sizes for widget/golden tests) instead.
   - Heavy commands go in the Commands table already wrapped and worker-capped. Tools that read `CARGO_BUILD_JOBS`, `CMAKE_BUILD_PARALLEL_LEVEL`, `MAKEFLAGS` or `RUST_TEST_THREADS` need nothing; any other gets the wrapper's job count as its worker flag: `$TEAM_BIN/run-heavy.sh sh -c 'npx vitest run --maxWorkers=$AI_DEV_TEAM_JOBS'` (single quotes: the wrapper sets the variable); without the wrapper, a plain number. Flags: Vitest/Jest `--maxWorkers=N`, pytest-xdist `-n N`, ParaTest `--processes=N`, Go `-p N`, Gradle `--max-workers=N`, Maven `-T N`, `flutter test -j N`, Playwright `--workers=N`, `cargo test -j N`, `make -jN`. Docker-based runners: `--cpus=N`, or in the test compose file. Record the command for a single test file too, wrapped only where `COST-1` makes it heavy (compiled stacks, `flutter test`).
7a. **Per-task test scope**:
   - `test (related)`: takes the changed files and runs only the tests that import them: `vitest related --run <files>`, `jest --findRelatedTests <files>`, `pytest <test paths>`, PHPUnit / Go / Cargo with the test files of the touched module. Cap workers; verify it on one file.
   - `test (full)`: the whole suite, sign-off only; a "module" command that covers the whole app is the full suite. Record `full_minutes:` (measured) on its line once a full run finished (`COST-18`).
   - `test (smoke)`: one test file per suite and module the full suite covers (each product, package or app with its own schema), run by the Phase 0 stack check on a new machine or a fresh database.
   - `guard` (`BASE-25`): one fast command: the project's guard / architecture / static tests and lint of the changed files, accessibility lint where the stack has one, and every **meta test** (one that scans the source tree or docs; grep the test directories for `glob(`, `RecursiveDirectoryIterator`, `readdir`, `scandir`, `fs.readdirSync`, `docs/`). `$TEAM_BIN/rule-checks.sh guard-coverage` lists the meta tests the profile's `guard` and `## Guard map` do not cover yet, for every app.
   - `## Guard map`: which guard / architecture / lint-style tests run for which changed paths (`*.vue` → the component-class guard; `app.css` → the stylesheet guard; language files → the parity test), and which widget and golden suites of every app read which design tokens, palettes and sample images (golden tests use their own fixed fixture images, never the project's sample data). Per task only the mapped guards run.
   - Builds that write tracked files (bundles, hashed assets) go under `## Environment issues`: they make parallel developers on one tree collide.
7b. **App start**: `app_start` is the command that brings up the app or demo the team checks against (dev server, `docker compose up -d --wait`, plus known follow-ups such as recreating a proxy container), the readiness check (`curl -fsS <url>` once, after the wait) and where the URL comes from (`http://localhost:${HTTP_PORT}` from `.env`, the dev server's printed URL). Run it once to verify it. Record with it:
   - how failure shows (a script that prints `FAILED:` and still exits 0), the services whose bind-mounted code needs a restart when it changes, and the sibling services whose migrations or imports must be current (`app_start` runs them or reports what is pending);
   - `test_logins`: the login per role the team may use on this stack (a test persona, a sign-in link, a seed account, or the env key names that hold a demo login), key names only, never values;
   - a step found during a run that keeps the app current (a restart after a build, a cache to clear, a seed to rerun), added at once; it goes into the project's own docs (`CLAUDE.md`, a gotchas file) only when the user agrees;
   - missing keys from `$TEAM_BIN/rule-checks.sh env-drift`, under `## Environment issues`.
8. **Rule check scripts**: `$TEAM_BIN/rule-checks.sh` and `$TEAM_BIN/overflow-check.mjs` run from the project root (`ai-dev-team:dev-team` → `references/rule-packs.md` §9). Browser checks need Playwright: find it once here, in the project's own `node_modules`, then `$TEAM_TOOLS`; when neither has it, install it into `$TEAM_TOOLS` (`npm init -y && npm i -D playwright && npx playwright install chromium --only-shell`, plus `npx playwright install webkit` when a check needs WebKit). Record the directory as `playwright_dir`; agents get it as `PLAYWRIGHT_DIR` in their brief. Never add Playwright to the project's own manifest.
9. Write the profile using the template below. Monorepo with several stacks or apps: one subsection per package/app with its own commands, `ui`, `ui_widths` and `ui_themes`.
   - **Each field once, in front matter** (or the app's subsection in a monorepo); a missing field found later is added there, never appended to the body.
   - **Portable vs machine fields**: the profile is committed, so it holds only what is true on every machine, with paths relative to the repo root. Machine values (`playwright_dir`, `build_gb`, `max_agents`, `max_verifiers`, the resolved app URL and port, local tool paths, `device_preview`) go in `$TEAM_STATE/local.md` (same format, git-ignored by `.ai-dev-team/.gitignore`), checked and filled on each machine in Phase 0. "The profile's `playwright_dir`" means that file's value.

Empty repo: write `status: greenfield`, `tooling_policy: latest-stable`, skip steps 3–6 but still do steps 7–8; the leader profiles again right after the scaffold task. Existing projects get `tooling_policy: keep-existing`.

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
test (parallel): <the project's parallel test mode, if any — over the whole suite at sign-off only; with named files also for a round's related set (`COST-26`); none>
---
# Project Profile

## Stack
| Part | Technology | Version | Source |
|---|---|---|---|

## Commands
| Purpose | Command | Status |
|---|---|---|
| test (related, per task) | e.g. `npx vitest related --run --maxWorkers=2 <changed files>` | verified |
| test (single file, light; heavy runners wrapped, `COST-1`) | ... | verified |
| check (compile only, no tests) | e.g. `$TEAM_BIN/run-heavy.sh cargo check --all-targets` (`COST-37`, `COST-38`) | verified |
| test (e2e, one spec) | e.g. `$TEAM_BIN/run-heavy.sh sh -c 'npx playwright test e2e/<spec> --workers=$AI_DEV_TEAM_JOBS'` — per task; `none` without an e2e suite, `none (user)` when the user declined one (`BASE-55`) | verified |
| test (e2e, all) | e.g. `$TEAM_BIN/run-heavy.sh sh -c 'npx playwright test --workers=$AI_DEV_TEAM_JOBS'` — sign-off only | not-run: sign-off |
| test (full, sign-off only, heavy) | $TEAM_BIN/run-heavy.sh ... | not-run: sign-off |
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
device_preview: <modes of $TEAM_BIN/device-preview.mjs this machine supports: web, url, apk, android-code (needs adb); none>
---
```

Below the front matter, `## Temporary` lists environment values changed only for a test (a site URL set to a LAN address, a CORS origin, a switched style): `<what> — was <old value>, undo: <command or step>, set <date>`. Entries are removed when reverted; Phase 0 asks about any that remain. `## Test self-service` keeps the user's answers about local test-environment steps (`ai-dev-team:dev-team` → `references/test-environment.md`): `<kind of step> — always | ask | never, <date>`.
