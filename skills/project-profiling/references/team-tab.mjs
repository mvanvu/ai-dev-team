// A tab in the team Chrome's own profile, for checks over CDP (qa-verification references/browser-testing.md, A).
// The tab shares its window, cookies and storage with the other tabs, so size, touch, theme and screenshots are
// set for this tab alone.
//
//   const { openTab, openCopy, profileState } = await import(`${process.env.TEAM_BIN}/team-tab.mjs`)
//   const browser = await chromium.connectOverCDP(endpoint)
//   const tab = await openTab(browser, { width: 390, height: 844, mobile: true, scale: 2, theme: 'dark' })
//   await tab.page.goto(url); await tab.shot('file.png'); await tab.resize({ width: 1280, height: 800 }); await tab.close()
//   const copy = await openCopy(browser, [url])   // a context of its own, signed in; same calls, plus sync()
//   const context = await browser.newContext({ storageState: await profileState(browser, [url]) })
import { spawn, spawnSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { constants } from 'node:os'
import path from 'node:path'

const ports = new WeakMap()
const closeUrls = new Set()

// The DevTools port, which the browser object does not tell: Chrome's own command line names it, or, when Chrome
// picked it (0), the profile whose file holds it. '' for a browser that answers neither.
async function devToolsPort(browser) {
  if (!ports.has(browser)) {
    ports.set(browser, (async () => {
      const session = await browser.newBrowserCDPSession()
      const { commandLine } = await session.send('SystemInfo.getInfo').finally(() => session.detach())
      const flag = (name) => commandLine.match(new RegExp(` --${name}=(.*?)(?= --|$)`))?.[1]
      const port = flag('remote-debugging-port')
      return port === '0' ? readFileSync(path.join(flag('user-data-dir'), 'DevToolsActivePort'), 'utf8').split('\n')[0] : port || ''
    })().catch(() => '').then((port) => {
      if (!port) console.warn('team-tab: no DevTools port found for this browser, so its tabs close with close() only')
      return port
    }))
  }
  return ports.get(browser)
}

// Nothing asynchronous runs any more here, a CDP call included, hence the separate process.
function closeLeftTabs() {
  spawnSync('curl', ['-fsS', '--noproxy', '*', '--max-time', '2', ...closeUrls], { stdio: 'ignore', timeout: 3000 })
}

// A signal ends a script without its exit handlers. Other handlers of that signal decide instead of this one: it runs
// first, or a `once` handler would be gone from the list, and leaves it, since some end the process only when no
// listener but theirs is left. They may do so by the signal itself, so a process of its own waits for that end.
const signals = ['SIGTERM', 'SIGINT', 'SIGHUP']
function exitOnSignal(signal) {
  if (process.listeners(signal).every((l) => l.name === 'exitOnSignal')) process.exit(128 + constants.signals[signal])
  process.off(signal, exitOnSignal)
  const wait = 'while kill -0 "$0" 2>/dev/null; do sleep 0.2; done; exec curl -fsS --noproxy "*" --max-time 2 "$@"'
  spawn('sh', ['-c', wait, String(process.pid), ...closeUrls], { detached: true, stdio: 'ignore' }).on('error', () => {}).unref()
}

function closeAtExit(url) {
  if (!closeUrls.size) {
    process.on('exit', closeLeftTabs)
    for (const signal of signals) process.prependListener(signal, exitOnSignal)
  }
  closeUrls.add(url)
  return () => {
    closeUrls.delete(url)
    if (closeUrls.size) return
    process.off('exit', closeLeftTabs)
    for (const signal of signals) process.off(signal, exitOnSignal)
  }
}

// `size`: { width, height, mobile, scale, theme }, plus `keep`, or none. The tab closes with close(), or when the script
// ends without it (process.exit(), an error nobody caught, a signal other than SIGKILL). `keep: true` leaves it open
// then, for a tab whose sessionStorage holds a sign-in later checks need.
export async function openTab(browser, size, context = browser.contexts()[0]) {
  const { keep, ...device } = size || {}
  const port = keep || context !== browser.contexts()[0] ? '' : await devToolsPort(browser)
  const page = await context.newPage()
  let closed = () => {}
  try {
    const cdp = await context.newCDPSession(page)
    if (port) {
      const { targetInfo } = await cdp.send('Target.getTargetInfo')
      closed = closeAtExit(`http://127.0.0.1:${port}/json/close/${targetInfo.targetId}`)
    }
    // Not page.setViewportSize: it resets the pixel ratio and the phone layout set here.
    const resize = async ({ width, height, mobile = false, scale = 1, theme }) => {
      await cdp.send('Emulation.setDeviceMetricsOverride', { width, height, mobile, deviceScaleFactor: scale })
      await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: mobile, maxTouchPoints: mobile ? 5 : 1 })
      if (theme) await page.emulateMedia({ colorScheme: theme })
    }
    // Chrome draws no frame for a tab behind another one, so a screenshot of it hangs unless a screencast runs.
    // page.screenshot has no such help, and it drops the size set above.
    const shot = async (file) => {
      const { cssContentSize: { width, height } } = await cdp.send('Page.getLayoutMetrics')
      const clip = { x: 0, y: 0, width: Math.ceil(width), height: Math.ceil(height), scale: 1 }
      await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 1, maxWidth: 16, maxHeight: 16 })
      try {
        const { data } = await cdp.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true, clip })
        writeFileSync(file, Buffer.from(data, 'base64'))
      } finally {
        await cdp.send('Page.stopScreencast')
      }
    }
    if (Object.keys(device).length) await resize(device)
    return { page, cdp, resize, shot, close: () => page.close().then(closed) }
  } catch (error) {
    await page.close().then(closed, () => {})
    throw error
  }
}

// Shows an empty page for every address, to reach an origin's storage in the profile without its app.
async function openEmpty(browser) {
  const tab = await openTab(browser)
  try {
    await tab.cdp.send('Network.enable')
    await tab.cdp.send('Network.setBypassServiceWorker', { bypass: true })
    await tab.page.route('**/*', (route) => route.fulfill({ contentType: 'text/html', body: '' }))
    return tab
  } catch (error) {
    await tab.close().catch(() => {})
    throw error
  }
}

const originsOf = (urls) => new Set(urls.map((url) => new URL(url)).filter((u) => /^https?:$/.test(u.protocol)).map((u) => u.origin))

async function readState(browser, origins, empty) {
  // Playwright reads storage only of origins opened over this connection.
  for (const origin of origins) await empty.page.goto(origin)
  return browser.contexts()[0].storageState({ indexedDB: true })
}

// The profile's cookies, plus localStorage and IndexedDB of the urls' origins, kept in memory only. A context that
// starts from it and renews a one-use sign-in signs the profile out; openCopy hands the new one back.
export async function profileState(browser, urls = []) {
  const empty = await openEmpty(browser)
  try {
    return await readState(browser, originsOf(urls), empty)
  } finally {
    await empty.close()
  }
}

// Runs in the page: tells which localStorage keys and script-visible cookies `run` changes.
const watchWrites = `(run, tell) => {
  const read = () => {
    const seen = {}
    try { for (const [k, v] of Object.entries(localStorage)) seen['item ' + k] = v } catch {}
    try { for (const c of document.cookie.split('; ')) seen['cookie ' + c.split('=')[0]] = c } catch {}
    return seen
  }
  const before = read()
  try { run() } finally {
    const after = read()
    tell(Object.keys({ ...before, ...after }).filter((k) => before[k] !== after[k]))
  }
}`

const wordsOf = (text) => text.replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase().split(/[^a-z]+/)
const idOf = (e) => JSON.stringify([e.kind, e.name, e.domain, e.path, e.partitionKey])
const valueOf = (e) => `${Math.round(e.expires || 0)} ${e.value}`
const cookiesOf = async (context) => (await context.cookies()).map((c) => ({ ...c, kind: 'cookie' }))
const setCookies = (context, all) => context.addCookies(all.map(({ kind, ...cookie }) => cookie))
const itemsOf = async (page, domain) =>
  (await page.evaluate(() => Object.entries(localStorage))).map(([name, value]) => ({ kind: 'item', domain, name, value }))
const setItems = (page, all) => page.evaluate((items) => { for (const e of items) localStorage.setItem(e.name, e.value) }, all)

// A signed-in tab in a context of its own, for checks that seed or switch what the app stores. sync() and close()
// carry renewed cookies and localStorage to the other side, except what `init` files and setTheme() wrote.
// `storage`: a state file to start from; the profile is then neither read nor written.
export async function openCopy(browser, urls, { init = [], themes = [], storage } = {}) {
  const profile = browser.contexts()[0]
  const origins = originsOf(urls)
  const themeWords = new Set(['theme', 'dark', 'light', ...themes.map((t) => t.toLowerCase())])
  const written = new Set()
  const known = new Map()
  let themed = false
  let context
  let empty
  const cleanUp = () => Promise.allSettled([context?.close(), empty?.close()])

  // An app may store its theme well after setTheme() returned: such an entry is told by its words.
  const isTestData = (e) => !e.httpOnly && (written.has(`${e.kind} ${e.name}`)
    || (themed && [...wordsOf(e.name), ...wordsOf(e.value)].some((word) => themeWords.has(word))))
  // An entry that changed on both sides stays as the profile has it: a sign-in or sign-out made there meanwhile wins.
  const exchange = async (copied, kept, toProfile, toCopy) => {
    const isNew = (e) => known.get(idOf(e)) !== valueOf(e)
    const changed = copied.filter(isNew)
    const now = new Map(kept.map((e) => [idOf(e), valueOf(e)]))
    const ids = new Set(changed.filter(isTestData).map(idOf))
    const back = changed.filter((e) => !isTestData(e) && now.get(idOf(e)) === known.get(idOf(e)))
    const fresh = kept.filter((e) => isNew(e) && !ids.has(idOf(e)))
    if (back.length) await toProfile(back)
    if (fresh.length) await toCopy(fresh)
    for (const e of [...back, ...fresh]) known.set(idOf(e), valueOf(e))
  }

  try {
    let state = storage
    if (!storage) {
      empty = await openEmpty(browser)
      state = await readState(browser, origins, empty)
      const items = state.origins.flatMap((o) => o.localStorage.map((e) => ({ ...e, kind: 'item', domain: o.origin })))
      for (const e of [...state.cookies.map((c) => ({ ...c, kind: 'cookie' })), ...items]) known.set(idOf(e), valueOf(e))
    }
    context = await browser.newContext({ viewport: null, storageState: state })
    await context.exposeBinding('__teamWrote', (_, names) => { for (const name of names) written.add(name) })
    for (const file of init) {
      const content = `(${watchWrites})(() => {\n${readFileSync(file, 'utf8')}\n}, (names) => __teamWrote(names))`
      await context.addInitScript({ content })
    }
    const tab = await openTab(browser, null, context)
    const { page } = tab

    const sync = async () => {
      if (storage) return
      await exchange(await cookiesOf(context), await cookiesOf(profile), (all) => setCookies(profile, all), (all) => setCookies(context, all))
      const origin = page.isClosed() ? '' : new URL(page.url()).origin
      if (!origins.has(origin)) return
      if (new URL(empty.page.url()).origin !== origin) await empty.page.goto(origin)
      await exchange(await itemsOf(page, origin), await itemsOf(empty.page, origin), (all) => setItems(empty.page, all), (all) => setItems(page, all))
    }
    const setTheme = async (body, theme) => {
      themed = true
      const run = `() => { new Function('theme', ${JSON.stringify(body)})(${JSON.stringify(theme)}) }`
      for (const name of await page.evaluate(`(() => { let names; (${watchWrites})(${run}, (all) => { names = all }); return names })()`)) written.add(name)
    }
    const close = async () => {
      let failed
      try {
        await sync().catch((error) => { failed = error })
        await page.close()
        await sync()
      } finally {
        await cleanUp()
      }
      if (failed) throw failed
    }
    return { ...tab, setTheme, sync, close }
  } catch (error) {
    await cleanUp()
    throw error
  }
}
