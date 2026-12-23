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
import { readFileSync, writeFileSync } from 'node:fs'

export async function openTab(browser, size, context = browser.contexts()[0]) {
  const page = await context.newPage()
  try {
    const cdp = await context.newCDPSession(page)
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
    if (size) await resize(size)
    return { page, cdp, resize, shot, close: () => page.close() }
  } catch (error) {
    await page.close().catch(() => {})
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
