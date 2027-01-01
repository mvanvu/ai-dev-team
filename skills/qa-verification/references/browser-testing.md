# Browser testing (Lightpanda → team Chrome over CDP → Playwright headless shell)

Use for any acceptance criterion observable only in a browser: UI flows, screen states, responsive layout, PWA behavior (install, offline, update prompt), console errors, frontend network calls.

## Contents
1. Engine selection & connection
2. Session rules
3. Test procedure
4. Mobile-first viewports
5. PWA checks in the browser
6. Evidence & reporting
7. Failure handling

## 1. Engine selection & connection

Classify each browser criterion, then pick the engine; record the engine used per criterion in the verdict file.

| Criterion type | Examples | Engine order |
|---|---|---|
| **Headless** (observable from DOM, JS, console or network) | flows, form submit/validation, navigation/URL, text and element state, console errors, network calls vs the API contract, auth redirects | **L → A → P → M** |
| **Visual / device** (needs real rendering) | layout per viewport, screenshots, animation and transitions, touch targets, service worker, offline/reconnect, update prompt | **A → P → M** (skip L) |
| **Interactive** (needs a real desktop browser or a sign-in held in a browser profile) | installability via Chrome's install UI, a page of an outside system behind SSO or 2FA | **A → P** |

Always on P: criteria that depend on iOS Safari / WKWebView (WebKit), a video or GIF recorded as evidence (`recordVideo` may not work over CDP), and the project's e2e suite, which keeps its own launch configuration to match CI.

**L. Lightpanda (lightest, headless criteria only)**
It runs JS, DOM, XHR/fetch, forms, clicks, cookies and network interception but computes no visual layout: no visuals, viewports or PWA features.
1. Detect: `command -v lightpanda` (also `~/.local/bin/lightpanda`). Not installed → skip to A and tell the leader once that the user can install it (`brew install lightpanda-io/browser/lightpanda`, or the installer / release binary from github.com/lightpanda-io/browser). Do not install it yourself.
2. Always set `LIGHTPANDA_DISABLE_TELEMETRY=true`.
3. Drive it in this order:
   - **MCP**: if `mcp__lightpanda__*` tools exist, load them in one ToolSearch call.
   - **CDP + Playwright**: start `LIGHTPANDA_DISABLE_TELEMETRY=true lightpanda serve --host 127.0.0.1 --port <free port>` in the background, then use `playwright-core` (`chromium.connectOverCDP('ws://127.0.0.1:<port>')`) in a short script, or point the project's Playwright/Puppeteer e2e at it. Each QA agent uses its own port, so runs need no serializing.
   - **Quick checks**: `lightpanda fetch --dump html|markdown --wait-selector <sel> <url>`.
4. Stop the `lightpanda serve` you started before reporting.
5. It has none of the team Chrome's sign-ins: check a page signed in there on A.
6. **Never report a defect on Lightpanda alone.** A failure that may come from an unsupported Web API (JS error in a browser API, missing layout-dependent element, `matchMedia`/`IntersectionObserver`/`ResizeObserver`-driven behavior) is re-run on A (P when A cannot start); it is a defect only if it reproduces there. A crash or protocol error in Lightpanda → use A for the rest of the task.

**A. Team Chrome over CDP (first engine for visual and interactive criteria, after L for headless)**
A desktop Chrome the team owns, one per project: own profile under `$TEAM_TOOLS/chrome-profiles/`, own DevTools port on 127.0.0.1, started detached from Claude Code. It and its sign-ins survive an account switch, restart or new session; one project's run never stops or signs in another's browser. It is not the user's everyday Chrome (that is U). It runs hidden (headless); only `team-browser.sh open` shows a window (item 2). A watcher stops it after 30 minutes without use and kills it when it hangs; the next `start` has the sign-ins again (session cookies included on Linux; on macOS and Windows, unchecked, a session-cookie sign-in may end with the last tab).
1. Before every browser check: `$TEAM_BIN/team-browser.sh status` (export the brief's `TEAM_STATE`, which names the project) → prints `endpoint: http://127.0.0.1:<port>` and `mode: window | headless` when running. Use a running one, never a second beside it. Not running → `$TEAM_BIN/team-browser.sh start`, run directly: like `open`, it is exempt from `run-heavy.sh` (`COST-1`), which would stop the browser when the command ends. For a system the brief names as keeping the window (item 2), ask the leader to open it instead. Exit 2 (no Chrome, Chromium or curl) or 3 → P, and tell the leader the user can install one.
2. A flow behind a sign-in to a system outside the project (`BASE-29`, after the user's yes): first open the page in a tab (item 3). Only when the loaded tab shows the sign-in screen: report the url to the leader at once and check the other criteria meanwhile; never type the user's credentials. App test logins (`test_logins`) are typed by the script, as on P.
   - The leader, once no agent uses the browser: `team-browser.sh stop`, `team-browser.sh open <url>` (a window on that page), and asks the user to sign in there, once per system; then `stop` again, so the next `start` is hidden and has the sign-in for every later check and run of this project. `open` exits 4 when the browser still runs hidden, or without a display: then the criterion is `not-tested`, needing the user's sign-in from a session with a display.
   - **Keeps the window for the rest of the run**: a site that refuses a headless browser, loses its sign-in on the switch to hidden, or keeps it in `sessionStorage`. The leader reopens it with `open <url>` (never `start`, which hides it), leaves it up and names the system in later briefs; the user is not asked again for a signed-in system unless its sign-in was lost.
3. Connect with Playwright from `PLAYWRIGHT_DIR`: `const browser = await chromium.connectOverCDP(endpoint)`. Open **a tab in the browser's own profile** (its cookies and sign-ins) only through `openTab(browser, { width: 390, height: 844, mobile: true, scale: 2, theme: 'dark' })` from `$TEAM_BIN/team-tab.mjs` (`COST-5`, checked by the guard and `rule-checks.sh raw-tabs`; do not reuse a name that holds the profile's context for one of the script's own). It sets size, touch and theme for that tab alone and closes it also when the script exits early, fails or gets a signal (calls in its head).
   - One script uses one tab for all flows and sizes (`resize` between them); a second only when a flow needs two pages at once.
   - Size and screenshot through its `resize` and `shot`: `page.screenshot` can hang on a tab behind another and resets the phone layout. `tap()` needs a context with `hasTouch`; `click()` works.
   - The profile's context is shared: call nothing on it but `pages`, `newCDPSession` and `storageState` (no `newPage`, `route`, `addInitScript`, `setOffline`, `clearCookies` or `close`; the page has its own `route` and `addInitScript`). Restore in `finally` whatever a check stores there (theme, language), or use a context of its own.
   - A `sessionStorage` sign-in lives in one tab only: the tab opened with `openTab`'s `keep: true` or by `team-browser.sh open` stays open for later checks (`contexts()[0].pages()`).
   - **A context of its own** (`browser.newContext({...devices['Pixel 7']})`) is for: a role other than the signed-in one; sign-in, sign-out and first-visit checks; service worker, cache, offline and update-prompt checks; seeded storage; two agents that would change each other's stored state.
     - When it needs the sign-in: `openCopy(browser, [url], { init: [file] })` (same module), a tab with the profile's cookies and those origins' localStorage and IndexedDB (no `sessionStorage`, service workers or caches). Its `sync()` (call after each page load) and `close()` hand a renewed sign-in back to the profile, without what the `init` files and `setTheme()` wrote.
     - Not handed back: a sign-in renewed in IndexedDB, or a token sharing one localStorage entry with the theme. Not caught, so it reaches the profile: what an `init` file writes later in a timer, or keys the app derives from seeded data. Check such an app in a tab.
     - A context with other options: `storageState: await profileState(browser, [url])` hands nothing back, so a system that renews its token on each use may sign the profile out. Keep that state in memory, never in a file.
   - Layout sweeps: `overflow-check.mjs --cdp <endpoint>` runs all widths in one such tab, or with `--init` or `--theme-set` in one `openCopy`. A `moved` line names a page that ended elsewhere (such as sign-in): those cells prove nothing about the page asked for, though the exit code can be 0.
   - In `finally`, close your own tab or context, then `browser.close()` (disconnects; the browser keeps running). Never close another tab. Same script shape as P (one per task, a list of flows), run through `run-heavy.sh`.
4. Playwright MCP may drive it when the user fixed the port (`AI_DEV_TEAM_CDP_PORT`) and started that MCP server with `--cdp-endpoint http://127.0.0.1:<that port>`.
5. Evidence on A is screenshots per step; video or GIF runs on P.

**U. The user's own Chrome (only when the user or a `USER-n` rule asks for it, never the agent's pick)**
Every tab that opens or comes to the front takes the user's focus, so one tab serves the whole task (`BASE-29`, checked by the guard and `rule-checks.sh raw-tabs`).
1. The Claude in Chrome tools are connected and the user has a tab open on the site: work in that tab.
2. Else one server for the task, started directly as your background task (`run_in_background`, not detached, not from a script): `playwright-mcp --extension --browser extension://chrome/Default --session-name "<task>" --port <free port> --shared-browser-context`. It reads the extension token from `PLAYWRIGHT_MCP_EXTENSION_TOKEN`; never print it.
   - Every script is a client of `http://localhost:<port>/mcp` (streamable HTTP: `initialize`, `notifications/initialized`, `tools/call`, with the `mcp-session-id` header). All share one tab and its page state, also after a client ends; the first `browser_navigate` opens it.
   - The server cannot be kept for the whole task: one client script with all flows, run once while it is up.
3. No opening, selecting or bringing a tab to the front between steps; a flow that needs two pages opens the second once.
4. Never close, resize or navigate away a tab the user opened, except the one the user named for the check.
5. At the end close only your own tab (`browser_tabs`, action `close`), then stop the server with `TaskStop`.

**P. Playwright with Chromium headless shell (when A cannot start, and for WebKit, video and the e2e suite)**
`chromium-headless-shell` renders real layout, screenshots, service workers and DevTools protocol at much lower cost than desktop Chrome; Playwright uses it for `headless: true`.
1. Runner, in this order:
   - The project's Playwright e2e setup (project profile): add or run specs there; a project with screens and no suite gets one first (dev-team `BASE-55`).
   - Use `PLAYWRIGHT_DIR` from the brief (the profile's `playwright_dir`); never search the file system for a Playwright install. Reach states through the profile's `ui_flows` scripts. One task's checks run from one script that takes a list of flows (helpers in one `lib.mjs`, one browser launch, one result line per flow), extended for the next check, never a new script and launch per check; wait with Playwright's own waits, never `until pgrep … sleep` (`COST-3`).
   - Otherwise a script outside the project manifest, in `$TEAM_WS/qa-artifacts/`, run with Playwright from `PLAYWRIGHT_DIR`. No `PLAYWRIGHT_DIR` or no Playwright there → report `BLOCKED T{id}` to the leader, who installs it (`BASE-17`); never install it or add project dependencies for QA scripts.
2. Launch `chromium.launch({ headless: true })` with no `channel` (that switches to full Chrome). One `browser.newContext()` per scenario, with the device descriptor (`devices['Pixel 7']`, `devices['iPhone 15']`) for mobile runs.
   Full Chrome in new headless mode (`channel: 'chromium'` or `--headless=new`) only when a criterion needs what the shell lacks (built-in PDF viewer, an omitted feature) or the shell's result differs from the user's Chrome; say why in the report.
3. **WebKit** for criteria that depend on iOS Safari / WKWebView (PWA on iOS, Capacitor iOS, safe areas, iOS-only CSS), from the same `PLAYWRIGHT_DIR`; WebKit missing there goes to the leader (`BASE-17`). Missing WebKit system libraries (install needs root, `--with-deps`) → report those criteria `not-run` with the command the user must run; no `sudo`.
4. Run scripts and e2e through `$TEAM_BIN/run-heavy.sh`; close the browser in `finally`. A queued run waits in the foreground, `run-heavy.sh` queues by itself (`COST-3`).
5. Capabilities: `page.setViewportSize`, `page.screenshot({ fullPage: true })`, context option `recordVideo` for multi-step flows, `page.on('console' | 'pageerror' | 'requestfailed' | 'response')`, `context.setOffline(true|false)`, `context.serviceWorkers()` (Chromium), `page.route()` to block an API host, `page.on('dialog', (d) => d.accept())` for native dialogs.

**M. Playwright MCP**: when P cannot run (no Node/npm, no network for the browser download) and `mcp__plugin_playwright_playwright__*` tools exist. Load `browser_navigate`, `browser_snapshot`, `browser_click`, `browser_type`, `browser_fill_form`, `browser_resize`, `browser_take_screenshot`, `browser_console_messages`, `browser_network_requests`, `browser_evaluate` in one ToolSearch call; same procedure. It has none of the team Chrome's sign-ins and may show a window unless its server runs with `--headless`.

**None available**: mark browser-only criteria `not-tested` with the reason and tell the leader what the user can enable: Lightpanda (headless criteria), Chrome / Chromium (A), or Node + `npx playwright install chromium --only-shell` (P).

## 2. Session rules
- Browser budget, launches and cleanup: `ai-dev-team:dev-team` → `references/resource-budget.md` §2 and §3.
- Team Chrome (A): only the leader stops it, with `team-browser.sh stop` before the final report (`COST-5`; the guard sends a `🏁` report back while it runs). A leftover tab (SIGKILL, `keep: true`) stays until then or the idle watcher. When the browser slows, the leader runs `stop` between waves, no agent using it (next check restarts it, sign-ins kept; `open` for a system that keeps the window, §1 A item 2); this closes only this project's browser. Never delete or copy its profile (it holds sign-ins).
- Handle native dialogs (`alert` / `confirm` / `prompt`) with `page.on('dialog')` on A and P.
- Filter console output for `error|warn|Uncaught`.
- A tool fails 2–3 times in a row or the page does not respond → stop and report, no looping.
- Test accounts and test data only; never enter real credentials or payment details.

## 3. Test procedure
1. Start the app with the profile's dev/preview command (background); note the URL. PWA checks use the **production preview** build (dev often disables service workers).
2. Per criterion, write the steps first (given/when/then → concrete clicks/inputs/expected observations) and classify it (§1).
3. Execute and verify the **outcome** (text, state, URL, network call, screenshot), not just that a click happened. L/P/M: locators (`getByRole`, `getByText`) and `expect`-style assertions, or the MCP equivalents; A: the same over CDP.
4. After each flow, check console errors/warnings and network traffic (failed requests, unexpected 4xx/5xx, request/response shapes vs the design contract).
5. Multi-step evidence: screenshots per step on A, or `recordVideo` on P; meaningful names (e.g. `T3_checkout_mobile.webm`) under `$TEAM_WS/qa-artifacts/`.
6. Stop the dev server and any browser process you started, except the team Chrome.

## 4. Mobile-first viewports
Run every UI criterion at mobile first, then desktop (`page.setViewportSize` / device descriptors on P, `resize` of `team-tab.mjs` on A, `browser_resize` on M). Check every width tier and theme in one sweep run (`ai-dev-team:dev-team` → `references/resource-budget.md` §3). The profile's `ui_widths` replace this list:
- Mobile: 390×844 (also 360×800 when layout is tight); `isMobile` + `hasTouch` descriptors on P
- Tablet (if the spec mentions it): 768×1024
- Desktop: 1280×800

At each size check the correct shell (bottom nav vs sidebar) and the UI-spec states (step 4 of the skill). Overflow, touch targets and empty space are the `SWEEP` and `COMPACT` checks with worst-case content, mobile cells also at font scale 130% and 200% (`resource-budget.md` §3, `ai-dev-team:pwa-headless-ui` → `references/compact-layout.md` §7).

## 5. PWA checks in the browser (A in a context of its own, P when A cannot start)
- Manifest and service worker: `page.evaluate(() => navigator.serviceWorker.getRegistration())` resolves with an active worker (or `context.serviceWorkers()`); `link[rel=manifest]` present.
- Offline and reconnect: after first load, `context.setOffline(true)` (or block the API host with `page.route`) → app shell renders and screens show the designed offline banner/screen; `context.setOffline(false)` → the app reconnects to the same screen by itself (`ai-dev-team:pwa-headless-ui` → `references/connectivity.md` §10).
- Update prompt: rebuild with a change, reload → prompt appears and applies.
- Installability: on A via Chrome's install UI, which needs the window (`team-browser.sh open <app url>`, by the leader as in §1 A item 2), or recorded as `manual` if not automatable.

## 6. Evidence & reporting
Verdict file, per criterion: engine used (L/A/P-chromium/P-webkit/M, plus the confirming engine for a re-run L failure), viewport/device, steps, observed result, artifact path, console/network findings. Browser defects use the standard defect format with the artifact as evidence.

## 7. Failure handling
| Situation | Action |
|---|---|
| Lightpanda or Playwright unusable | Next engine in the order (§1); note it |
| Team Chrome cannot start (exit 2: no Chrome / Chromium; exit 3: no answer, log in `$TEAM_TOOLS/chrome-profiles/<key>.log`; exit 75: another agent's start of it did not finish, run `status` once) | P, or `not-tested` with the reason for interactive-only criteria |
| Team Chrome crashed or stopped answering mid-task | `team-browser.sh status`; not running → `start` once and rerun only the failed flow; fails again → P for the rest of the task |
| Page doesn't load / dev server fails | Capture the server log, report `BLOCKED T{id}` |
| Flaky step (timing) | Wait for a concrete condition (text/element), rerun once; then classify (`COST-21`) and quarantine a flake (`COST-28`) |
