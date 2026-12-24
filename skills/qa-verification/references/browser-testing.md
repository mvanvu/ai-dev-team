# Browser testing (Lightpanda → team Chrome over CDP → Playwright headless shell)

Use for any acceptance criterion that is only observable in a browser: UI flows, screen states, responsive layout, PWA behavior (install, offline, update prompt), console errors, network calls from the frontend.

## Contents
1. Engine selection & connection
2. Session rules
3. Test procedure
4. Mobile-first viewports
5. PWA checks in the browser
6. Evidence & reporting
7. Failure handling

## 1. Engine selection & connection

Classify each browser criterion first, then pick the engine. Record the engine used per criterion in the QC report.

| Criterion type | Examples | Engine order |
|---|---|---|
| **Headless** — observable from DOM, JS, console or network | flows, form submit/validation, navigation/URL, text and element state, console errors, frontend network calls vs the API contract, auth redirects | **L → A → P → M** |
| **Visual / device** — needs real rendering | responsive layout per viewport, screenshots, animation and transitions, touch targets, service worker, offline/reconnect, update prompt | **A → P → M** (skip L) |
| **Interactive** — needs a real desktop browser or a sign-in that lives in a browser profile | installability via Chrome's install UI, a page of a system outside the project behind SSO or 2FA | **A → P** |

Always on P, whatever the order: criteria that depend on iOS Safari / WKWebView (WebKit), a video or GIF recorded as evidence (`recordVideo`, which a context over CDP may not honour), and the project's own e2e suite, which keeps its own launch configuration so it matches CI.

**L. Lightpanda — lightest, headless criteria only**
Lightpanda is a headless browser without a graphical rendering engine: it runs JS (V8), DOM, XHR/fetch, forms, clicks, cookies and network interception at a fraction of Chrome's cost, but it does not compute visual layout, so it cannot judge visuals, viewports or PWA features.
1. Detect: `command -v lightpanda` (also `~/.local/bin/lightpanda`). Not installed → skip to A and tell the leader once that the user can install it (`brew install lightpanda-io/browser/lightpanda`, or the official installer / release binary from github.com/lightpanda-io/browser). Do not install it yourself.
2. Always set `LIGHTPANDA_DISABLE_TELEMETRY=true`.
3. Drive it in this order:
   - **MCP**: if `mcp__lightpanda__*` tools exist (user configured `lightpanda mcp`), load them in one ToolSearch call and use them.
   - **CDP + Playwright**: start `LIGHTPANDA_DISABLE_TELEMETRY=true lightpanda serve --host 127.0.0.1 --port <free port>` in the background, then run a short script with `playwright-core` — `chromium.connectOverCDP('ws://127.0.0.1:<port>')` — or point the project's Playwright/Puppeteer e2e at that endpoint. Each QA agent uses its own port, so Lightpanda runs do not need to be serialized.
   - **Quick checks**: `lightpanda fetch --dump html|markdown --wait-selector <sel> <url>` to assert rendered DOM/text without a script.
4. Stop the `lightpanda serve` process you started before reporting.
5. Lightpanda has none of the team Chrome's sign-ins: a page the user signed in to there is checked on A.
6. **Never report a defect on Lightpanda alone.** A failure that may come from an unsupported Web API (JS error in a browser API, missing element that depends on layout, `matchMedia`/`IntersectionObserver`/`ResizeObserver`-driven behavior) is re-run on A (P when A cannot start); it is a defect only if it reproduces there. A crash or protocol error in Lightpanda itself → switch to A for the rest of the task.

**A. Team Chrome over CDP — first engine for visual and interactive criteria, after L for headless ones**
A desktop Chrome the team owns, one per project: its own profile under `$TEAM_TOOLS/chrome-profiles/` and its own DevTools port on 127.0.0.1, started detached from Claude Code. It keeps running and keeps its sign-ins across an account switch, a restart or a new session, needs no extension or Claude sign-in, and one project's run never stops or signs in another project's browser. The user's everyday Chrome is not driven: since version 136 Chrome refuses DevTools on its default profile. It runs hidden (headless) and takes no desktop focus; only `team-browser.sh open` shows a window (item 2). A watcher started with it stops it after 30 minutes without use and kills it when it hangs; the next `start` has the sign-ins again, session cookies included on Linux (not checked on macOS and Windows, where a sign-in held by a session cookie may end with the last tab).
1. Before every browser check: `$TEAM_BIN/team-browser.sh status` (with the brief's `TEAM_STATE` exported, which names the project) → prints `endpoint: http://127.0.0.1:<port>` and `mode: window | headless` when it runs. One that runs is used, never a second browser beside it. Not running → `$TEAM_BIN/team-browser.sh start`, run directly — like `open`, exempt from `run-heavy.sh` (`COST-1`), which would stop the browser when the command ends; a check on a system the brief names as keeping the window (item 2) asks the leader to open it instead. Exit 2 (no Chrome, Chromium or curl on the machine) or 3 → P, and tell the leader the user can install one.
2. A flow behind a sign-in to a system outside the project (`BASE-29`, after the user's yes): open the page in a tab (item 3) first. Only when that tab, once loaded, shows the sign-in screen: report the url to the leader at once and check the other criteria meanwhile; never type the user's credentials. App test logins (`test_logins`) are typed by the script, as on P.
   - The leader, once no agent uses the browser: `team-browser.sh stop`, `team-browser.sh open <url>` (a window on that page), and the user is asked to sign in there, once per system. After the sign-in `stop` again: the next `start` is hidden and has the sign-in, for every later check and run of this project. `open` exits 4 when the browser still runs hidden, or without a display: then the criterion is `not-tested`, needing the user's sign-in from a session with a display.
   - **Keeps the window for the rest of the run**: a site that refuses a headless browser, whose sign-in is gone after the switch to hidden, or that keeps it in `sessionStorage`. The leader opens it again with `open <url>` (never `start`, which hides it), leaves it up and names the system in the later briefs; the user is not asked a second time for a system already signed in, unless its sign-in itself was lost.
3. Connect with Playwright from `PLAYWRIGHT_DIR`: `const browser = await chromium.connectOverCDP(endpoint)`, and open **a tab in the browser's own profile**, with its cookies and sign-ins, through `openTab(browser, { width: 390, height: 844, mobile: true, scale: 2, theme: 'dark' })` from `$TEAM_BIN/team-tab.mjs`, the only way to open one (`COST-5`, checked by the guard and `rule-checks.sh raw-tabs`; a name that holds the profile's context is not reused for one of the script's own): it sets size, touch and theme for that tab alone and closes it also when the script exits early, fails or is ended by a signal (its head shows the calls).
   - One script uses one tab for all its flows and sizes (`resize` between them); a second one only when a flow needs two pages at once.
   - Size and screenshots go through its `resize` and `shot`: `page.screenshot` can hang on a tab behind another one, and it resets the phone layout. `tap()` needs a context with `hasTouch`; `click()` works.
   - The profile's context is shared: nothing is called on it but `pages`, `newCDPSession` and `storageState` (no `newPage`, `route`, `addInitScript`, `setOffline`, `clearCookies` or `close`; the page has its own `route` and `addInitScript`). What a check stores there (theme, language) is put back in `finally`, or the check runs in a context of its own.
   - A sign-in kept in `sessionStorage` lives in one tab only: that tab, opened with `openTab`'s `keep: true` or by `team-browser.sh open`, stays open and later checks use it (`contexts()[0].pages()`).
   - **A context of its own** (`browser.newContext({...devices['Pixel 7']})`) is for: another role than the one signed in; sign-in, sign-out and first-visit checks; service worker, cache, offline and update-prompt checks; seeded storage; two agents that would change each other's stored state. When it needs the sign-in: `openCopy(browser, [url], { init: [file] })` (same module), a tab that starts with the profile's cookies and the localStorage and IndexedDB of those origins (no `sessionStorage`, service workers or caches). Its `sync()`, after each page load, and `close()` hand a renewed sign-in back to the profile, without what the `init` files and `setTheme()` wrote; not handed back: a sign-in renewed in IndexedDB, or a token in one localStorage entry with the theme; not caught, so it reaches the profile: what an `init` file writes later in a timer, or keys the app derives from seeded data. Check such an app in a tab. For a context with other options, `storageState: await profileState(browser, [url])` hands nothing back, so a system that renews its token on each use may sign the profile out. That state stays in memory, never in a file.
   - Layout sweeps: `overflow-check.mjs --cdp <endpoint>` runs in one such tab, or with `--init` or `--theme-set` in one `openCopy`, for every width. A `moved` line names a page that ended elsewhere, such as on the sign-in screen: those cells prove nothing about the page asked for, though the exit code can be 0.
   - Close your own tab or context in `finally`, then `browser.close()` (it disconnects; the browser keeps running). Never close another tab. The same script shape as P (one script per task, a list of flows), run through `run-heavy.sh`.
4. Playwright MCP may drive it when the user fixed the port (`AI_DEV_TEAM_CDP_PORT`) and started that MCP server with `--cdp-endpoint http://127.0.0.1:<that port>`.
5. Evidence on A is screenshots per step; a video or GIF runs on P.

**P. Playwright with Chromium headless shell — when A cannot start, and for WebKit, video and the project's e2e suite**
`chromium-headless-shell` is Chromium's rendering engine without the browser UI, extensions or profile: real layout, screenshots, service workers and DevTools protocol at a much lower cost than desktop Chrome. Playwright uses it for `headless: true` launches.
1. Runner, in this order:
   - The project's Playwright e2e setup (project profile) — add or run specs there for the task's criteria; a project with screens and no suite gets one first (dev-team `BASE-55`).
   - Use `PLAYWRIGHT_DIR` from the brief (the profile's `playwright_dir`); never search the file system for a Playwright install. Reach states through the profile's `ui_flows` scripts. One task's checks run from one script that takes a list of flows (shared helpers in one `lib.mjs`, one browser launch, one result line per flow), extended for the next check, never a new script and a new browser launch per check; waits use Playwright's own waits, never `until pgrep … sleep` (`COST-3`).
   - Otherwise a QC script outside the project manifest, kept in `$TEAM_WS/qa-artifacts/`, run with Playwright from `PLAYWRIGHT_DIR`. No `PLAYWRIGHT_DIR` in the brief, or no Playwright there: report `QC_BLOCKED` to the leader, who installs it (`BASE-17`); never install it yourself or add dependencies to the project for QA scripts.
2. Launch `chromium.launch({ headless: true })` (do not set a `channel`, which would switch to full Chrome). Use a `browser.newContext()` per scenario with the mobile device descriptor (`devices['Pixel 7']`, `devices['iPhone 15']`) for mobile runs.
   Full Chrome in new headless mode (`channel: 'chromium'` or `--headless=new`) only when a criterion depends on what the shell lacks (built-in PDF viewer, a browser feature the shell omits) or the shell's result differs from the user's Chrome; say why in the report. The shell renders layout and screenshots like Chrome.
3. **WebKit** for criteria that depend on iOS Safari / WKWebView behavior (PWA on iOS, Capacitor iOS, safe areas, iOS-only CSS), from the same `PLAYWRIGHT_DIR`; WebKit missing there goes to the leader like Playwright itself (`BASE-17`). If WebKit's system libraries are missing (install needs root via `--with-deps`), report those criteria `not-run` with the command the user must run; do not use `sudo`.
4. Run scripts and e2e through `$TEAM_BIN/run-heavy.sh` (they launch a browser process); close the browser in a `finally` block.
5. Capabilities used: `page.setViewportSize`, `page.screenshot({ fullPage: true })`, `context` option `recordVideo` for multi-step flows, `page.on('console' | 'pageerror' | 'requestfailed' | 'response')`, `context.setOffline(true|false)`, `context.serviceWorkers()` (Chromium), `page.route()` to block an API host. Native dialogs never freeze it: handle with `page.on('dialog', (d) => d.accept())` when a flow needs one.

**M. Playwright MCP** — when P cannot run here (no Node/npm, no network for the browser download) and `mcp__plugin_playwright_playwright__*` tools exist: load `browser_navigate`, `browser_snapshot`, `browser_click`, `browser_type`, `browser_fill_form`, `browser_resize`, `browser_take_screenshot`, `browser_console_messages`, `browser_network_requests`, `browser_evaluate` in one ToolSearch call and run the same procedure. It is another browser with none of the team Chrome's sign-ins, and it may show a window on the user's desktop unless its server runs with `--headless`.

**None available**: mark browser-only criteria `not-tested`, state the reason, and tell the leader what the user can enable: Lightpanda (headless criteria), Chrome / Chromium for the team browser (A), or Node + `npx playwright install chromium --only-shell` (P).

## 2. Session rules
- Browser budget, launches and cleanup: `ai-dev-team:dev-team` → `references/resource-budget.md` §2 and §3.
- The team Chrome (A) is shared by the project's agents: each opens its own tab with `openTab` and closes it; the browser stays up until the leader's `team-browser.sh stop` before the final report (`COST-5`; the guard sends a `🏁` report back while it runs). A tab left open (a script ended by SIGKILL, `keep: true`) stays until then, or until the watcher stops an idle browser; when the browser slows the leader runs `stop` between waves, while no agent uses it (the next check starts it again, sign-ins kept; `open` for a system that keeps the window, §1 A item 2), which closes only this project's browser. Agents never stop it, and its profile is never deleted or copied (it holds sign-ins).
- Native dialogs (`alert` / `confirm` / `prompt`) are handled with `page.on('dialog')` on A and P.
- Filter console output for `error|warn|Uncaught` instead of dumping everything.
- If a tool fails 2–3 times in a row or the page does not respond, stop and report instead of looping.
- Use only test accounts and test data; never enter real credentials or payment details.

## 3. Test procedure
1. Start the app with the dev/preview command from the project profile (background process). Note the URL. For PWA checks, use the **production preview** build (service workers are often disabled in dev).
2. For each acceptance criterion in scope, write the steps before executing them (given/when/then → concrete clicks/inputs/expected observations) and classify it (section 1).
3. Execute on the chosen engine: navigate → interact → verify the **outcome** (text, state, URL, network call, screenshot), not just that a click happened.
   - L/P/M: Playwright locators (`getByRole`, `getByText`) and `expect`-style assertions in the script, or the MCP equivalents.
   - A: the same Playwright locators and assertions over the CDP connection.
4. After each flow: check console errors/warnings and network traffic (failed requests, unexpected 4xx/5xx, request/response shapes vs the design contract).
5. Evidence for multi-step flows: screenshots per step on A, or a Playwright video (`recordVideo`) on P. Name files meaningfully (e.g. `T3_checkout_mobile.webm`) under `$TEAM_WS/qa-artifacts/`.
6. Stop the dev server and any browser process you started — except the team Chrome (A), which the leader stops at the end of the run.

## 4. Mobile-first viewports
Run every UI criterion at mobile first, then desktop (`page.setViewportSize` / device descriptors on P, `resize` of `team-tab.mjs` on A, `browser_resize` on M). Every width tier and every theme is checked in one sweep run — `ai-dev-team:dev-team` → `references/resource-budget.md` §3. The profile's `ui_widths` replace this default list:
- Mobile: 390×844 (also 360×800 for narrow Android when layout is tight); use `isMobile` + `hasTouch` device descriptors on P
- Tablet (if the spec mentions it): 768×1024
- Desktop: 1280×800
Check at each size the correct shell (bottom nav vs sidebar) and the UI-spec states (step 4 of the skill). Overflow, touch targets and empty space are the `SWEEP` and `COMPACT` checks with worst-case content, mobile cells also at font scale 130% and 200% (`resource-budget.md` §3, `ai-dev-team:pwa-headless-ui` → `references/compact-layout.md` §7).

## 5. PWA checks in the browser (A in a context of its own, P when A cannot start)
- Manifest and service worker: `page.evaluate(() => navigator.serviceWorker.getRegistration())` resolves with an active worker (or `context.serviceWorkers()`); `link[rel=manifest]` present.
- Offline and reconnect: after first load, `context.setOffline(true)` (or block the API host with `page.route`) → app shell renders and screens show the designed offline banner/screen; `context.setOffline(false)` → the app reconnects to the same screen by itself (`ai-dev-team:pwa-headless-ui` → `references/connectivity.md` §10).
- Update prompt: rebuild with a change, reload → prompt appears and applies.
- Installability: verified on A via Chrome's install UI, which needs the window (`team-browser.sh open <app url>`, by the leader as in §1 A item 2), or recorded as `manual` if not automatable.

## 6. Evidence & reporting
Add to the QC report per criterion: engine used (L/A/P-chromium/P-webkit/M, plus the confirming engine when an L failure was re-run), viewport/device, steps, observed result, artifact path (video/screenshot/GIF), console/network findings. Browser defects use the standard defect format with the artifact as evidence.

## 7. Failure handling
| Situation | Action |
|---|---|
| Lightpanda not installed, crashes, or lacks an API the page needs | Continue on A (P when A cannot start); note it in the report |
| Playwright browser cannot be installed (no network, no Node) | Use M; note it in the report |
| WebKit system libraries missing | Report the WebKit criteria `not-run` with the install command for the user |
| Team Chrome cannot start (exit 2: no Chrome / Chromium; exit 3: no answer, log in `$TEAM_TOOLS/chrome-profiles/<key>.log`; exit 75: another agent's start of it did not finish — run `status` once) | Use P, or `not-tested` for interactive-only criteria with the reason |
| Team Chrome crashed or stopped answering mid-task | `team-browser.sh status`; not running → `start` once and rerun only the failed flow; fails again → P for the rest of the task |
| A tab of the team Chrome shows a sign-in screen only the user can pass | §1 A item 2; check the other criteria meanwhile |
| Page doesn't load / dev server fails | Capture the server log, report `QC_BLOCKED` |
| Flaky step (timing) | Wait for a concrete condition (text/element) and rerun once; then classify (`COST-21`) and quarantine a flake (`COST-28`) |
| Waiting for a queued heavy command | Run `run-heavy.sh` in the foreground — it queues by itself; no `sleep` or `pgrep` loops (`COST-3`) |
