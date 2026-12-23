// A tab in the team Chrome's own profile, for checks over CDP (qa-verification references/browser-testing.md, A).
// The tab shares its window, cookies and storage with the other tabs, so size, touch, theme and screenshots are
// set for this tab alone.
//
//   const { openTab, profileState } = await import(`${process.env.TEAM_BIN}/team-tab.mjs`)
//   const browser = await chromium.connectOverCDP(endpoint)
//   const tab = await openTab(browser, { width: 390, height: 844, mobile: true, scale: 2, theme: 'dark' })
//   await tab.page.goto(url); await tab.shot('file.png'); await tab.resize({ width: 1280, height: 800 }); await tab.close()
//   const context = await browser.newContext({ storageState: await profileState(browser, [url]) })
import { writeFileSync } from 'node:fs'

export async function openTab(browser, size) {
  const context = browser.contexts()[0]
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

// The profile's cookies, plus localStorage and IndexedDB of the urls' origins, kept in memory only.
// Playwright reads storage only of origins opened over this connection, so each is opened once, with an empty page.
export async function profileState(browser, urls = []) {
  const context = browser.contexts()[0]
  const origins = new Set(urls.map((url) => new URL(url)).filter((u) => /^https?:$/.test(u.protocol)).map((u) => u.origin))
  if (!origins.size) return context.storageState()
  const { page, cdp, close } = await openTab(browser)
  try {
    await cdp.send('Network.enable')
    await cdp.send('Network.setBypassServiceWorker', { bypass: true })
    await page.route('**/*', (route) => route.fulfill({ contentType: 'text/html', body: '' }))
    for (const origin of origins) await page.goto(origin)
    return await context.storageState({ indexedDB: true })
  } finally {
    await close()
  }
}
