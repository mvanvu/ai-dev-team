#!/usr/bin/env node
// Layout overflow check and screenshot sweep for the ai-dev-team rules COMPACT-1 (no horizontal
// page scroll), COMPACT-2 (nothing sticks out of the viewport, no text clipped without an
// ellipsis), REAL-10 / REAL-11 (default scrollbars, wasted space, with --scrollbars and --empty), COMPACT-7 (horizontal scrollers draw no scrollbar on phones), COMPACT-9 (touch targets on
// phones, with --touch), WCAG 1.4.11 non-text contrast (with --contrast) and the COST sweep
// (every width x every theme in one browser launch, one contact sheet per url).
//
// Usage: node $TEAM_BIN/overflow-check.mjs [options] <url> [<url>...]
//   --widths <list>    comma-separated viewport widths (default 360,390; the sweep uses the profile's ui_widths)
//   --themes <list>    comma-separated themes, e.g. light,dark (default light)
//   --theme-set <js>   function body run in the page after load with `theme` in scope, for apps that
//                      switch theme by attribute or class instead of prefers-color-scheme
//   --scale <list>     also run phone widths (< 768) with the root font size multiplied by each n of the
//                      comma-separated list (default 1.3,2; 1 disables)
//   --allow <selector> ignore elements matching this CSS selector and their descendants (repeatable)
//   --touch <px>       on phone widths, report controls whose hit area is smaller than px x px (44 for the
//                      web, 48 for Android-sized app screens); the hit area is probed with elementFromPoint, so
//                      padding and ::before/::after extensions of the control count; each control is scrolled
//                      to the centre first, so controls below the fold are probed too, and the summary counts
//                      the controls that could not be brought fully on screen
//   --empty <px>       report a column of a multi-column row (flex row or grid) whose content ends more than
//                      px above its neighbours (REAL-11), and empty spacer blocks taller than px (REAL-11)
//   --scrollbars       report scroll containers, the page included, that keep the browser's default scrollbar
//                      (scrollbar-width and scrollbar-color both auto, no ::-webkit-scrollbar style) (REAL-10)
//   --contrast         report boundary-defining elements (form controls, buttons, role=button/checkbox/radio/tab,
//                      cards / tiles / chips / pills / badges / tags by class name, anything with a visible border)
//                      whose edge is below 3:1 against the background behind it (WCAG 1.4.11 non-text contrast):
//                      the best of border vs parent background and own background vs parent background counts;
//                      rgba is composited over what is behind it (down to the canvas, dark under a dark
//                      color-scheme); disabled controls are exempt; a control with
//                      no border, no fill, no text and no icon is reported as invisible; an element over a
//                      background image is skipped. With --sheet, offenders get a dashed magenta outline
//   --shots <dir>      save a full-page screenshot per url / width / theme / scale, and write
//                      <dir>/build-id.txt from `rule-checks.sh build-id` beside this script
//   --sheet            with --shots: also write <dir>/<url>-sheet.png, every width x theme of that url on one image
//   --storage <file>   Playwright storage state (logged-in session)
//   --cdp <endpoint>   connect to the team Chrome (`team-browser.sh status` prints the endpoint) instead of
//                      launching a browser: a tab in its profile, signed in as the profile is, sized for each
//                      width. With --init, --theme-set or --storage, which can change what the app stores, the
//                      tab is in a context of its own, started from the profile's sign-ins; cookies and
//                      localStorage the app renews go back to the profile, what --init and --theme-set wrote does
//                      not (--storage: started from that file, nothing goes back). Check in a tab an app that keeps
//                      token and theme in one localStorage entry (not handed back), or one where an --init file
//                      writes later in a timer or the app derives keys from seeded data (those reach the profile).
//                      Only what this script opened is closed
//   --init <file>      script run in every page before the app loads (Playwright addInitScript), e.g. to seed
//                      localStorage with worst-case content; the profile's ui_seed names it (repeatable)
//   --verbose          one line per offender per cell; by default offenders are grouped across cells
//   --wait <ms>        extra wait after the load event (default 300)
//   --ready <selector> after load, wait up to 15 s for this selector (apps that render after fetching);
//                      on timeout a warning line is printed and the check continues
// A page that ends on another address than the one asked for (a sign-in, a redirect) is named in a `moved` line and
// is no clean cell; pass that address itself when it is the page to check. A login screen shown at the same address
// still counts as clean: name an element of the page with --ready and read the warnings.
// Exit: 0 no offenders (read the `moved` lines), 1 offenders found, 2 Playwright is not installed, 64 usage error.
//
// Playwright is resolved from $PLAYWRIGHT_DIR (a directory containing node_modules), then the
// project in the current directory, then the shared QA tools folder (${XDG_STATE_HOME:-~/.local/state}/ai-dev-team/qa-tools).
// Horizontal scrollers: an element with overflow-x auto/scroll whose overflow-y is not auto/scroll
// (as written in the CSS), or any element with the data-scroll-row attribute; their content may be
// wider than the viewport. A vertical scroller (fixed-shell page body) is checked like the page:
// what sticks out of it is reported, and it is reported itself when it scrolls horizontally.
//
// Other engines (Playwright MCP): evaluate the body of `findOverflow`
// in the page at each width; an empty `offenders` array and `pageScroll: false` pass.
import { createRequire } from 'node:module'
import { execFileSync } from 'node:child_process'
import { accessSync, constants, mkdirSync, readFileSync, realpathSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { openCopy, openTab } from './team-tab.mjs'

const PHONE_MAX = 767

function viewportFor(width) {
  if (width <= PHONE_MAX) return { width, height: width < 380 ? 800 : 844 }
  return { width, height: width < 1200 ? 900 : 1000 }
}

// Runs inside the page. Must stay self-contained: it is serialized by page.evaluate.
// Takes the --allow selectors, or { allow, touch, empty, scrollbars, contrast } to add the touch-target,
// empty-space, scrollbar and non-text contrast probes. The contrast probe marks its offenders with the
// data-oc-contrast attribute (cleared on every call) so a caller can outline them in a screenshot.
export function findOverflow(arg = []) {
  const allow = Array.isArray(arg) ? arg : (arg.allow || [])
  const touch = Array.isArray(arg) ? 0 : (arg.touch || 0)
  const empty = Array.isArray(arg) ? 0 : (arg.empty || 0)
  const scrollbars = Array.isArray(arg) ? false : Boolean(arg.scrollbars)
  const contrast = Array.isArray(arg) ? false : Boolean(arg.contrast)
  // The layout viewport width: on phones window.innerWidth grows when content is too wide
  // (the page zooms out to fit), so it cannot be used to detect the overflow that caused it.
  const vw = document.documentElement.clientWidth
  const describe = (el) => {
    const id = el.id ? `#${el.id}` : ''
    const cls = typeof el.className === 'string' && el.className.trim()
      ? '.' + el.className.trim().split(/\s+/).slice(0, 3).join('.')
      : ''
    const text = (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40)
    return `${el.tagName.toLowerCase()}${id}${cls}${text ? ` "${text}"` : ''}`
  }
  const scrolls = (value) => value === 'auto' || value === 'scroll'
  const clips = (value) => value === 'hidden' || value === 'clip'
  // The computed overflow-y of `overflow-x: auto` alone is auto as well, so the authored value is
  // read by forcing overflow-x to visible for a moment (then overflow-y computes to what was written).
  const rowCache = new Map()
  const isScrollRow = (node) => {
    if (rowCache.has(node)) return rowCache.get(node)
    let row = node.hasAttribute('data-scroll-row')
    if (!row && scrolls(getComputedStyle(node).overflowX)) {
      const style = node.getAttribute('style')
      node.style.setProperty('overflow-x', 'visible', 'important')
      row = !scrolls(getComputedStyle(node).overflowY)
      if (style === null) node.removeAttribute('style')
      else node.setAttribute('style', style)
    }
    rowCache.set(node, row)
    return row
  }
  const ignored = (el) => {
    for (let node = el; node && node !== document.documentElement; node = node.parentElement) {
      if (allow.some((selector) => node.matches(selector))) return true
      if (node.getAttribute('aria-hidden') === 'true' || node.hasAttribute('inert')) return true
      const cs = getComputedStyle(node)
      if (cs.visibility === 'hidden' || cs.display === 'none' || cs.opacity === '0') return true
      // Intended horizontal scrollers (chip rows, carousels, code blocks) may hold wider content.
      if (node !== el && isScrollRow(node)) return true
    }
    return false
  }
  // The part of `rect` left visible by ancestors that clip it (overflow hidden/clip), following the
  // containing-block chain: fixed boxes escape every ancestor without a transform, absolute boxes
  // escape static ones. html and body are not counted: what they cut off falls off the screen,
  // which is the defect itself.
  const visibleRect = (el, rect) => {
    let { left, right, top, bottom } = rect
    let position = getComputedStyle(el).position
    for (let node = el.parentElement; node && node !== document.body && node !== document.documentElement; node = node.parentElement) {
      const cs = getComputedStyle(node)
      const transformed = cs.transform !== 'none' || cs.filter !== 'none' || /paint|layout|strict|content/.test(cs.contain)
      if (position === 'fixed' && !transformed) continue
      if (position === 'absolute' && cs.position === 'static' && !transformed) continue
      const r = node.getBoundingClientRect()
      if (clips(cs.overflowX)) { left = Math.max(left, r.left); right = Math.min(right, r.right) }
      if (clips(cs.overflowY)) { top = Math.max(top, r.top); bottom = Math.min(bottom, r.bottom) }
      position = cs.position
    }
    return { left, right, top, bottom }
  }
  const offenders = []
  for (const el of document.querySelectorAll('body *')) {
    const rect = el.getBoundingClientRect()
    // Zero-size and 1px visually-hidden elements carry no visible layout.
    if (rect.width <= 2 || rect.height <= 2) continue
    // Entirely off-canvas (closed drawer, skip link at left:-9999px): nothing visible sticks out.
    if (rect.right <= 0 || rect.left >= vw) continue
    if (ignored(el)) continue
    const visible = visibleRect(el, rect)
    // Clipped away by an ancestor (inactive carousel slide, collapsed panel).
    if (visible.right - visible.left < 1 || visible.bottom - visible.top < 1) continue
    const cs = getComputedStyle(el)
    const scrollsX = scrolls(cs.overflowX) && el.scrollWidth > el.clientWidth + 1
    if (scrollsX && isScrollRow(el)) {
      if (cs.scrollbarWidth !== 'none' && getComputedStyle(el, '::-webkit-scrollbar').display !== 'none') {
        offenders.push({ rule: 'COMPACT-7', kind: 'visible-horizontal-scrollbar', el: describe(el) })
      }
    } else if (scrollsX) {
      // A vertical scroller (fixed-shell page) that also scrolls sideways: the page scrolls horizontally.
      offenders.push({ rule: 'COMPACT-1', kind: 'scroller-scrolls-horizontally', el: describe(el), right: el.scrollWidth })
    }
    if (visible.right > vw + 1 || visible.left < -1) {
      offenders.push({ rule: 'COMPACT-2', kind: 'outside-viewport', el: describe(el), right: Math.round(rect.right) })
      continue
    }
  }
  // Clipped text (COMPACT-2): a text run that an ancestor with overflow hidden/clip cuts part-way, whether the
  // text is the clipper's own or a descendant's. Text the clipper hides entirely (an inactive slide, a collapsed
  // panel) is not a cut. text-overflow: ellipsis on the clipper excuses only a horizontal cut of nowrap text;
  // -webkit-line-clamp on the way up excuses only a vertical cut. The innermost unexcused clipper is reported.
  const ignoredCache = new Map()
  const isIgnored = (node) => {
    if (!ignoredCache.has(node)) ignoredCache.set(node, ignored(node))
    return ignoredCache.get(node)
  }
  const clippedBy = new Set()
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  const range = document.createRange()
  for (let text = walker.nextNode(); text; text = walker.nextNode()) {
    const owner = text.parentElement
    if (!owner || !text.textContent.trim() || /^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|TEXTAREA|OPTION)$/.test(owner.tagName)) continue
    range.selectNodeContents(text)
    const t = range.getBoundingClientRect()
    if (t.width < 1 || t.height < 1 || isIgnored(owner)) continue
    // Hidden as a whole by an outer clipper (collapsed panel, inactive slide): nothing of it shows.
    const shown = visibleRect(owner, t)
    if (shown.right - shown.left < 1 || shown.bottom - shown.top < 1) continue
    const nowrap = /^(nowrap|pre)$/.test(getComputedStyle(owner).whiteSpace)
    const slack = Math.max(2, parseFloat(getComputedStyle(owner).fontSize) * 0.3)
    let position = getComputedStyle(owner).position
    let clamped = false
    for (let node = owner; node && node !== document.body && node !== document.documentElement; node = node.parentElement) {
      const cs = getComputedStyle(node)
      if (node !== owner) {
        const transformed = cs.transform !== 'none' || cs.filter !== 'none' || /paint|layout|strict|content/.test(cs.contain)
        if (position === 'fixed' && !transformed) continue
        if (position === 'absolute' && cs.position === 'static' && !transformed) continue
        position = cs.position
      }
      // Screen-reader-only text (sr-only, visually-hidden: a 1px clipped box, clip: rect(0 0 0 0), clip-path
      // inset(50%)) is hidden on purpose: no cut to report.
      const tiny = (clips(cs.overflowX) || clips(cs.overflowY)) && (node.clientWidth <= 2 || node.clientHeight <= 2)
      const clipHides = cs.clip && cs.clip !== 'auto'
      const pathHides = cs.clipPath !== 'none' && /inset\(\s*(50|[5-9]\d|100)%|circle\(\s*0/.test(cs.clipPath)
      if (tiny || clipHides || pathHides) break
      clamped = clamped || /\d/.test(cs.webkitLineClamp || '')
      const cx = clips(cs.overflowX) && node.scrollWidth > node.clientWidth + 1
      const cy = clips(cs.overflowY) && node.scrollHeight > node.clientHeight + 1
      if (!cx && !cy) continue
      const r = node.getBoundingClientRect()
      const box = { left: r.left + node.clientLeft, top: r.top + node.clientTop }
      box.right = box.left + node.clientWidth
      box.bottom = box.top + node.clientHeight
      const cutX = cx && t.right > box.left && t.left < box.right && (t.left < box.left - 1 || t.right > box.right + 1)
        && !(cs.textOverflow === 'ellipsis' && nowrap)
      const cutY = cy && t.bottom > box.top && t.top < box.bottom && (t.top < box.top - slack || t.bottom > box.bottom + slack)
        && !clamped
      if (cutX || cutY) {
        if (!clippedBy.has(node)) {
          clippedBy.add(node)
          offenders.push({ rule: 'COMPACT-2', kind: cutX ? 'clipped-horizontally' : 'clipped-vertically', el: describe(node) })
        }
        break
      }
    }
  }
  let touchSkipped = 0
  if (touch > 0) {
    // A control passes when points touch/2 - 1 px left, right, above and below its centre still hit it
    // (or one of its descendants): the hit area, not the drawn size, is what a finger needs.
    const controls = 'a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], [role=link], [role=tab], [role=checkbox], [role=radio], [role=switch], [role=menuitem], [role=option]'
    const vh = document.documentElement.clientHeight
    const reach = touch / 2 - 1
    // Each control is scrolled to the centre before it is probed, so controls below the fold count too; every
    // scroll position touched is put back afterwards. A control that still cannot be fully on screen is counted
    // in touchSkipped.
    const scrolled = new Map()
    const remember = (el) => {
      for (let node = el.parentElement; node; node = node.parentElement) {
        if (!scrolled.has(node)) scrolled.set(node, [node.scrollLeft, node.scrollTop])
      }
      const root = document.scrollingElement || document.documentElement
      if (!scrolled.has(root)) scrolled.set(root, [root.scrollLeft, root.scrollTop])
    }
    try {
      for (const el of document.querySelectorAll(controls)) {
        if (ignored(el) || el.closest('[aria-hidden=true], [inert], [disabled]')) continue
        let rect = el.getBoundingClientRect()
        if (rect.width < 1 || rect.height < 1) continue
        // Inline links inside running text are exempt (WCAG 2.5.8 inline exception).
        if (el.tagName === 'A' && getComputedStyle(el).display === 'inline' && el.parentElement
          && [...el.parentElement.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) continue
        // The drawn control must be fully on screen; a probe point past the screen edge counts as a miss.
        const onScreen = (r) => r.left >= -1 && r.right <= vw + 1 && r.top >= -1 && r.bottom <= vh + 1
        if (!onScreen(rect)) {
          remember(el)
          el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' })
          rect = el.getBoundingClientRect()
        }
        if (!onScreen(rect)) { touchSkipped++; continue }
        const cx = rect.left + rect.width / 2
        const cy = rect.top + rect.height / 2
        const hits = (x, y) => {
          if (x < 0 || y < 0 || x >= vw || y >= vh) return false
          const at = document.elementFromPoint(x, y)
          return Boolean(at) && (at === el || el.contains(at))
        }
        if (!hits(cx, cy)) continue
        const wide = hits(cx - reach, cy) && hits(cx + reach, cy)
        const tall = hits(cx, cy - reach) && hits(cx, cy + reach)
        if (!wide || !tall) {
          offenders.push({ rule: 'COMPACT-9', kind: `touch-target-under-${touch}px`, el: `${describe(el)} (${Math.round(rect.width)}x${Math.round(rect.height)} drawn)` })
        }
      }
    } finally {
      for (const [node, [left, top]] of [...scrolled].reverse()) node.scrollTo({ left, top, behavior: 'instant' })
    }
  }
  if (empty > 0) {
    // A column of a multi-column row whose own content ends far above the row's bottom leaves a band
    // that a neighbour's height does not fill: wasted space next to the taller column.
    const contentBottom = (node) => {
      let bottom = -Infinity
      for (const d of node.querySelectorAll('*')) {
        const r = d.getBoundingClientRect()
        if (r.width > 0 && r.height > 0 && getComputedStyle(d).visibility !== 'hidden') bottom = Math.max(bottom, r.bottom)
      }
      return bottom
    }
    for (const row of document.querySelectorAll('body *')) {
      if (ignored(row)) continue
      const cs = getComputedStyle(row)
      const isRow = (cs.display.includes('flex') && !cs.flexDirection.startsWith('column')) || cs.display.includes('grid')
      if (!isRow) continue
      const kids = [...row.children].filter((k) => { const r = k.getBoundingClientRect(); return r.width >= 64 && r.height > 0 })
      if (kids.length < 2) continue
      // Group the children into visual lines by their top edge; only columns that sit side by side compare.
      const lines = new Map()
      for (const k of kids) {
        const top = Math.round(k.getBoundingClientRect().top)
        lines.set(top, [...(lines.get(top) || []), k])
      }
      for (const line of lines.values()) {
        if (line.length < 2) continue
        const lineBottom = Math.max(...line.map((k) => contentBottom(k)).filter(Number.isFinite))
        for (const k of line) {
          const own = contentBottom(k)
          if (!Number.isFinite(own)) continue
          const band = lineBottom - own
          if (band > empty) offenders.push({ rule: 'REAL-11', kind: `empty-band-${Math.round(band)}px`, el: describe(k) })
        }
      }
    }
    // Spacer blocks: an element with no text, media, control, background, border or generated content that is
    // still taller than the threshold only pushes the layout apart.
    const media = 'img, svg, video, canvas, picture, iframe, input, select, textarea, button, object, embed'
    for (const el of document.querySelectorAll('body *')) {
      if (ignored(el) || el.closest('[hidden]')) continue
      const rect = el.getBoundingClientRect()
      if (rect.height <= empty || rect.width < 1) continue
      if ((el.textContent || '').trim() || el.matches(media) || el.querySelector(media)) continue
      const cs = getComputedStyle(el)
      if (cs.backgroundImage !== 'none' || cs.backgroundColor !== 'rgba(0, 0, 0, 0)' || parseFloat(cs.borderTopWidth) > 0
        || parseFloat(cs.borderBottomWidth) > 0 || cs.boxShadow !== 'none' || cs.position === 'fixed' || cs.position === 'absolute') continue
      if (['::before', '::after'].some((p) => !['none', 'normal'].includes(getComputedStyle(el, p).content))) continue
      if ([...el.querySelectorAll('*')].some((d) => { const c = getComputedStyle(d); return c.backgroundImage !== 'none' || c.backgroundColor !== 'rgba(0, 0, 0, 0)' })) continue
      offenders.push({ rule: 'REAL-11', kind: `spacer-${Math.round(rect.height)}px`, el: describe(el) })
    }
  }
  if (scrollbars) {
    const root = document.scrollingElement || document.documentElement
    const scrollers = root.scrollHeight > root.clientHeight + 1 ? [root] : []
    for (const el of document.querySelectorAll('body *')) {
      if (ignored(el)) continue
      const cs = getComputedStyle(el)
      const canY = scrolls(cs.overflowY) && el.scrollHeight > el.clientHeight + 1
      const canX = scrolls(cs.overflowX) && el.scrollWidth > el.clientWidth + 1
      if (canY || canX) scrollers.push(el)
    }
    for (const el of scrollers) {
      const cs = getComputedStyle(el)
      if (cs.scrollbarWidth === 'none') continue
      // A scrollbar styled through ::-webkit-scrollbar (Chromium, Safari) reports its own width, not auto.
      const webkitStyled = getComputedStyle(el, '::-webkit-scrollbar').width !== 'auto'
      if (cs.scrollbarWidth === 'auto' && cs.scrollbarColor === 'auto' && !webkitStyled) {
        offenders.push({ rule: 'REAL-10', kind: 'default-scrollbar', el: el === document.documentElement || el === document.scrollingElement ? 'page' : describe(el) })
      }
    }
  }
  if (contrast) {
    for (const el of document.querySelectorAll('[data-oc-contrast]')) el.removeAttribute('data-oc-contrast')
    // Colours as [r, g, b, a] (0-255, alpha 0-1). Computed colours are usually rgb()/rgba(); anything else
    // (color(), oklch()) is converted by painting it on a 1x1 canvas.
    const colorCache = new Map()
    let ctx = null
    const parseColor = (value) => {
      if (colorCache.has(value)) return colorCache.get(value)
      let out = null
      const m = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:\s*[,/]\s*([\d.]+%?))?\s*\)$/.exec(value)
      if (m) {
        const a = m[4] === undefined ? 1 : m[4].endsWith('%') ? parseFloat(m[4]) / 100 : parseFloat(m[4])
        out = [Number(m[1]), Number(m[2]), Number(m[3]), a]
      } else {
        ctx = ctx || Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d', { willReadFrequently: true })
        ctx.clearRect(0, 0, 1, 1)
        ctx.fillStyle = '#000'
        ctx.fillStyle = value
        ctx.fillRect(0, 0, 1, 1)
        const d = ctx.getImageData(0, 0, 1, 1).data
        out = [d[0], d[1], d[2], d[3] / 255]
      }
      colorCache.set(value, out)
      return out
    }
    const over = (top, bottom) => {
      const a = top[3]
      return [0, 1, 2].map((k) => top[k] * a + bottom[k] * (1 - a)).concat(1)
    }
    const channel = (v) => { const c = v / 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4 }
    const luminance = (c) => 0.2126 * channel(c[0]) + 0.7152 * channel(c[1]) + 0.0722 * channel(c[2])
    const ratio = (x, y) => { const [hi, lo] = [luminance(x), luminance(y)].sort((p, q) => q - p); return (hi + 0.05) / (lo + 0.05) }
    // The canvas under the page: Chrome paints it #121212 when the root's used color-scheme is dark (the CSS
    // property on html, else the color-scheme meta tag, resolved against prefers-color-scheme), white otherwise.
    const schemes = (() => {
      const css = getComputedStyle(document.documentElement).colorScheme
      const meta = document.querySelector('meta[name="color-scheme"]')
      const value = css && css !== 'normal' ? css : (meta && meta.content) || 'normal'
      return value.split(/\s+/).filter((w) => w === 'light' || w === 'dark')
    })()
    const prefersDark = matchMedia('(prefers-color-scheme: dark)').matches
    const darkCanvas = schemes.includes('dark') && (!schemes.includes('light') || prefersDark)
    const canvasColor = darkCanvas ? [18, 18, 18, 1] : [255, 255, 255, 1]
    // The opaque colour behind an element: ancestors' backgrounds composited bottom-up over the canvas.
    // null when an ancestor paints a background image (the colour behind is unknown).
    const behind = (el) => {
      const layers = []
      for (let node = el.parentElement; node; node = node.parentElement) {
        const cs = getComputedStyle(node)
        if (cs.backgroundImage !== 'none') return null
        const c = parseColor(cs.backgroundColor)
        if (c[3] > 0) layers.push(c)
        if (c[3] >= 1) break
      }
      let base = canvasColor
      for (let i = layers.length - 1; i >= 0; i--) base = over(layers[i], base)
      return base
    }
    const controlSel = 'input:not([type=hidden]), select, textarea, button, [role=button], [role=checkbox], [role=radio], [role=tab]'
    const shapeClass = /(^|[-_])(card|tile|chip|pill|badge|tag)s?(--[\w-]+)?$/i
    const iconSel = 'svg, img, picture, canvas, i, [class*=icon], [data-icon]'
    const sides = ['Top', 'Right', 'Bottom', 'Left']
    for (const el of document.querySelectorAll('body *')) {
      const cs = getComputedStyle(el)
      const borders = sides.map((s) => ({ width: parseFloat(cs[`border${s}Width`]) || 0, style: cs[`border${s}Style`], color: parseColor(cs[`border${s}Color`]) }))
        .filter((b) => b.width >= 1 && b.style !== 'none' && b.style !== 'hidden' && b.color[3] > 0)
      const isControl = el.matches(controlSel)
      const shaped = typeof el.className === 'string' && el.className.split(/\s+/).some((t) => shapeClass.test(t))
      if (!isControl && !shaped && !borders.length) continue
      const rect = el.getBoundingClientRect()
      if (rect.width < 1 || rect.height < 1 || ignored(el) || el.closest('[hidden], [disabled], [aria-disabled=true]')) continue
      if (el.disabled) continue
      // Native checkboxes, radios, ranges and pickers drawn by the browser are not styled by the page.
      if (el.tagName === 'INPUT' && /^(checkbox|radio|range|color|file|image|submit|reset|button)$/.test(el.type) && cs.appearance !== 'none' && !borders.length) continue
      if (cs.backgroundImage !== 'none') continue
      const back = behind(el)
      if (!back) continue
      const bg = parseColor(cs.backgroundColor)
      const fill = bg[3] > 0 ? over(bg, back) : null
      const scores = borders.map((b) => ratio(over(b.color, fill || back), back))
      if (fill) scores.push(ratio(fill, back))
      if (!scores.length) {
        // No border and no fill: nothing draws a boundary. Only an interactive element that shows neither
        // text nor an icon is a defect (nothing tells the user it is there); text-only buttons and links pass.
        const text = (el.textContent || '').trim() || (el.value && el.tagName === 'INPUT' ? String(el.value).trim() : '') || el.getAttribute('placeholder')
        const icon = el.matches(iconSel) || el.querySelector(iconSel)
          || ['::before', '::after'].some((p) => !['none', 'normal'].includes(getComputedStyle(el, p).content))
        if (isControl && !text && !icon) {
          el.setAttribute('data-oc-contrast', '')
          offenders.push({ rule: 'WCAG-1.4.11', kind: 'invisible-control', el: describe(el) })
        }
        continue
      }
      const best = Math.max(...scores)
      if (best < 3) {
        el.setAttribute('data-oc-contrast', '')
        offenders.push({ rule: 'WCAG-1.4.11', kind: `non-text-contrast-${best.toFixed(2)}`, el: describe(el) })
      }
    }
  }
  const pageScroll = document.documentElement.scrollWidth > vw
  return { pageScroll, scrollWidth: document.documentElement.scrollWidth, viewport: vw, offenders, touchSkipped }
}

function parseArgs(argv) {
  const options = {
    widths: [360, 390], themes: ['light'], themeSet: null, scale: [1.3, 2], allow: [],
    shots: null, sheet: false, storage: null, wait: 300, ready: null, urls: [], init: [], verbose: false, touch: 0, empty: 0, scrollbars: false, contrast: false,
  }
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i]
    if (arg === '--widths') options.widths = argv[++i].split(',').map(Number)
    else if (arg === '--themes') options.themes = argv[++i].split(',').map((t) => t.trim()).filter(Boolean)
    else if (arg === '--theme-set') options.themeSet = argv[++i]
    else if (arg === '--sheet') options.sheet = true
    else if (arg === '--scale') options.scale = argv[++i].split(',').map(Number)
    else if (arg === '--allow') options.allow.push(argv[++i])
    else if (arg === '--touch') options.touch = Number(argv[++i])
    else if (arg === '--empty') options.empty = Number(argv[++i])
    else if (arg === '--scrollbars') options.scrollbars = true
    else if (arg === '--contrast') options.contrast = true
    else if (arg === '--shots') options.shots = argv[++i]
    else if (arg === '--storage') options.storage = argv[++i]
    else if (arg === '--cdp') options.cdp = argv[++i]
    else if (arg === '--init') options.init.push(argv[++i])
    else if (arg === '--verbose') options.verbose = true
    else if (arg === '--wait') options.wait = Number(argv[++i])
    else if (arg === '--ready') options.ready = argv[++i]
    else if (arg.startsWith('--')) return null
    else options.urls.push(arg)
  }
  const valid = options.urls.length && options.scale.length && options.scale.every((n) => n > 0) && options.themes.length
    && options.widths.length && options.widths.every((w) => Number.isInteger(w) && w > 0)
    && Number.isFinite(options.wait) && options.wait >= 0 && Number.isFinite(options.touch) && options.touch >= 0 && Number.isFinite(options.empty) && options.empty >= 0 && (options.ready === null || Boolean(options.ready))
    && (!options.sheet || options.shots)
  return valid ? options : null
}

function loadChromium() {
  // Resolve from the project being tested (or its QA tools folder), not from this script's folder.
  const bases = [
    process.env.PLAYWRIGHT_DIR && path.resolve(process.env.PLAYWRIGHT_DIR),
    process.cwd(),
    path.join(process.env.XDG_STATE_HOME || path.join(os.homedir(), '.local', 'state'), 'ai-dev-team', 'qa-tools'),
  ].filter(Boolean)
  for (const base of bases) {
    const require = createRequire(path.join(base, 'package.json'))
    for (const name of ['playwright', '@playwright/test', 'playwright-core']) {
      try {
        return require(name).chromium
      } catch {
        // try the next package name or folder
      }
    }
  }
  return null
}

// File-name stem per url from path + query + hash, so hash routes and query strings do not collide.
// file: URLs drop the directory they share (and the home directory), so names carry no machine path.
function shotNames(urls) {
  const names = new Map()
  const used = new Set()
  const files = urls.map((url) => new URL(url)).filter((u) => u.protocol === 'file:').map((u) => u.pathname.split('/').slice(0, -1))
  let common = files[0] || []
  for (const dirs of files) {
    let i = 0
    while (i < common.length && i < dirs.length && common[i] === dirs[i]) i++
    common = common.slice(0, i)
  }
  urls.forEach((url, index) => {
    const parsed = new URL(url)
    let pathname = parsed.pathname
    if (parsed.protocol === 'file:') {
      const parts = pathname.split('/')
      const keep = files.length > 1 ? parts.slice(common.length) : parts.slice(-2)
      pathname = keep.join('/')
    }
    let name = `${pathname}${parsed.search}${parsed.hash}`.replace(/\W+/g, '_').replace(/^_+|_+$/g, '').slice(0, 120)
    if (!name || used.has(name)) name = `${name ? `${name}-` : 'url'}${index + 1}`
    used.add(name)
    names.set(url, name)
  })
  return names
}

// The part of an address that names a page: hash routes count; the query, a plain anchor and a last slash do not.
function pageOf(href) {
  const url = new URL(href)
  const route = /^#!?\//.test(url.hash) ? url.hash.split('?')[0] : ''
  return { site: url.protocol + url.host, name: `${url.pathname}${route}`.replace(/[/#!]+$/, '') || '/' }
}

// Where the page ended when that is not the page asked for, else ''.
function movedTo(asked, now) {
  const [from, to] = [pageOf(asked), pageOf(now)]
  if (from.site !== to.site) return `${to.site.replace(':', '://')}${to.name}`
  return from.name === to.name ? '' : to.name
}

// Records which build the screenshots show, so later agents can tell whether a sweep is stale.
function writeBuildId(dir) {
  const script = path.join(path.dirname(fileURLToPath(import.meta.url)), 'rule-checks.sh')
  try {
    accessSync(script, constants.X_OK)
    const id = execFileSync(script, ['build-id'], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim()
    if (id) writeFileSync(path.join(dir, 'build-id.txt'), `${id}\n`)
  } catch {
    // no script or no build id: the shots stay without one
  }
}

async function main() {
  const options = parseArgs(process.argv.slice(2))
  if (!options) {
    console.error('usage: overflow-check.mjs [--widths list] [--themes list] [--theme-set js] [--scale n] [--allow selector] [--touch px] [--empty px] [--scrollbars] [--contrast] [--shots dir [--sheet]] [--storage file] [--cdp endpoint] [--init file] [--wait ms] [--ready selector] [--verbose] <url>...')
    process.exit(64)
  }
  const chromium = loadChromium()
  if (!chromium) {
    console.error('COMPACT-1 COMPACT-2 COMPACT-7 not-run: playwright not found; install it in ~/.local/state/ai-dev-team/qa-tools (cd there && npm init -y && npm i -D playwright && npx playwright install chromium --only-shell), never in the project, or set PLAYWRIGHT_DIR')
    process.exit(2)
  }
  if (options.shots) mkdirSync(options.shots, { recursive: true })
  const fontScales = [1, ...new Set(options.scale.filter((n) => n !== 1))]
  const names = shotNames(options.urls)
  const shotName = (url) => names.get(url)
  const sheetCells = new Map()
  // over CDP, close() only disconnects: the team Chrome stays up for the run
  const browser = options.cdp ? await chromium.connectOverCDP(options.cdp) : await chromium.launch()
  let failures = 0
  // Grouped report: the same offender in many cells is one line listing the cells.
  const groups = new Map()
  const report = (key, label) => {
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(label)
  }
  let clean = 0
  let touchSkipped = 0
  const moved = new Map()
  let movedCells = 0
  const openPage = async ({ mobile, scale, ...viewport }, state, init = []) => {
    const context = await browser.newContext({ viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: scale, ...(state ? { storageState: state } : {}) })
    const close = () => context.close()
    try {
      for (const file of init) await context.addInitScript({ path: file })
      const page = await context.newPage()
      return { page, close, shot: (file) => page.screenshot({ path: file, fullPage: true }) }
    } catch (error) {
      await close().catch(() => {})
      throw error
    }
  }
  let shared = null
  try {
    // over CDP one tab for every width, so a sign-in the app renews on each load is never used twice
    if (options.cdp) shared = await (options.init.length || options.themeSet || options.storage ? openCopy(browser, options.urls, options) : openTab(browser))
    for (const width of options.widths) {
      const phone = width <= PHONE_MAX
      const size = { ...viewportFor(width), mobile: phone, scale: phone ? 2 : 1 }
      const tab = shared || await openPage(size, options.storage, options.init)
      // closed even when a cell fails: over CDP the team Chrome outlives this script
      try {
        const { page } = tab
        if (shared) {
          // a hash route opened again in the same tab would not load anew at the new width
          await page.goto('about:blank')
          await shared.resize(size)
        }
        for (const url of options.urls) {
          for (const theme of options.themes) {
            await page.emulateMedia({ colorScheme: theme === 'dark' ? 'dark' : 'light' })
            // 'load', not 'networkidle': pages that poll or stream never go idle.
            await page.goto(url, { waitUntil: 'load' })
            if (options.ready) {
              try {
                await page.waitForSelector(options.ready, { timeout: 15000 })
              } catch {
                console.log(`warning ${url} @ ${width}px ${theme}: --ready ${options.ready} not found after 15 s, checking anyway`)
              }
            }
            if (options.themeSet && shared) await shared.setTheme(options.themeSet, theme)
            else if (options.themeSet) {
              await page.evaluate(({ body, theme }) => new Function('theme', body)(theme), { body: options.themeSet, theme })
            }
            for (const scale of phone ? fontScales : [1]) {
              // Approximates the OS font scale for rem-based layouts.
              await page.evaluate((s) => { document.documentElement.style.fontSize = s === 1 ? '' : `${16 * s}px` }, scale)
              await page.waitForTimeout(options.wait)
              const result = await page.evaluate(findOverflow, { allow: options.allow, touch: phone ? options.touch : 0, empty: options.empty, scrollbars: options.scrollbars, contrast: options.contrast })
              const label = `${url} @ ${width}px ${theme} scale ${scale}`
              const elsewhere = movedTo(url, page.url())
              touchSkipped += result.touchSkipped || 0
              if (options.verbose && result.touchSkipped) console.log(`COMPACT-9 ${label}: ${result.touchSkipped} control(s) not probed (could not be scrolled fully on screen)`)
              const cell = `${width} ${theme}${scale === 1 ? '' : ` x${scale}`}`
              if (options.shots) {
                const file = path.join(options.shots, `${shotName(url)}-${width}-${theme}-x${scale}.png`)
                // Contrast offenders get a dashed outline in the shot (and so in the sheet), removed right after.
                const outline = options.contrast && result.offenders.some((o) => o.rule === 'WCAG-1.4.11')
                if (outline) {
                  await page.evaluate(() => {
                    const style = document.createElement('style')
                    style.id = '__oc_contrast_outline'
                    style.textContent = '[data-oc-contrast]{outline:3px dashed #f0f !important;outline-offset:2px !important}'
                    document.head.append(style)
                  })
                }
                await tab.shot(file)
                if (outline) await page.evaluate(() => document.getElementById('__oc_contrast_outline')?.remove())
                if (scale === 1) {
                  if (!sheetCells.has(url)) sheetCells.set(url, [])
                  sheetCells.get(url).push({ width, theme, file, elsewhere, ok: !elsewhere && !result.pageScroll && !result.offenders.length })
                }
              }
              if (result.pageScroll) {
                failures++
                if (options.verbose) console.log(`COMPACT-1 ${label}: page scrolls horizontally (scrollWidth ${result.scrollWidth} > ${result.viewport})`)
                else report(`COMPACT-1 ${url}: page scrolls horizontally`, cell)
              }
              for (const offender of result.offenders) {
                failures++
                if (options.verbose) console.log(`${offender.rule} ${label}: ${offender.kind} ${offender.el}`)
                else report(`${offender.rule} ${url}: ${offender.kind} ${offender.el}`, cell)
              }
              if (elsewhere) {
                movedCells++
                const line = `moved ${url}: ended on ${elsewhere}, not counted as clean`
                if (options.verbose) console.log(`${line} @ ${cell}`)
                else moved.set(line, [...(moved.get(line) || []), cell])
              } else if (!result.pageScroll && !result.offenders.length) {
                clean++
                if (options.verbose) console.log(`COMPACT-1 COMPACT-2 COMPACT-7 ok ${label}`)
              }
            }
            // a page that navigates right now is read again after the next cell and at the end
            if (shared?.sync) await shared.sync().catch(() => {})
          }
        }
      } finally {
        if (!shared) await tab.close().catch(() => {})
      }
    }
    if (options.sheet) {
      // One image per url, one block per theme: phone widths at 1:1 CSS pixels so text stays
      // readable, wider ones at half size; a red frame marks a cell with offenders.
      const sheetSize = { width: 2000, height: 1000, mobile: false, scale: 1 }
      const sheet = await (shared ? openTab(browser, sheetSize) : openPage(sheetSize))
      try {
        for (const [url, cells] of sheetCells) {
          const blocks = options.themes.map((theme) => `<h2>${theme}</h2><div class="row">${cells.filter((c) => c.theme === theme).map((c) =>
            `<figure class="${c.ok ? '' : 'bad'}"><figcaption>${c.width}px${c.elsewhere ? ` — ended on ${c.elsewhere}` : c.ok ? '' : ' — offenders'}</figcaption><img style="width:${c.width <= PHONE_MAX ? c.width : Math.round(c.width / 2)}px" src="data:image/png;base64,${readFileSync(c.file).toString('base64')}"></figure>`).join('')}</div>`).join('')
          await sheet.page.setContent(`<style>body{margin:8px;font:14px sans-serif;background:#888}h2{margin:8px 0 4px;font-size:16px}.row{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-start}figure{margin:0;background:#fff;padding:4px}figure.bad{outline:4px solid red}img{display:block}</style><p>${url}</p>${blocks}`)
          await sheet.shot(path.join(options.shots, `${shotName(url)}-sheet.png`))
        }
      } finally {
        await sheet.close().catch(() => {})
      }
    }
  } finally {
    await shared?.close().catch((error) => console.error(`warning: a sign-in the app renewed may not be back in the profile: ${error.message}`))
    await browser.close()
  }
  if (!options.verbose) {
    for (const [key, cells] of groups) console.log(`${key} — ${cells.length} cell(s): ${cells.join(', ')}`)
    for (const [line, cells] of moved) console.log(`${line} — ${cells.length} cell(s): ${cells.join(', ')}`)
    console.log(`summary: ${clean} clean cell(s), ${groups.size} distinct offender(s), ${failures} occurrence(s)`
      + (movedCells ? `, ${movedCells} cell(s) ended on another page` : '')
      + (options.touch ? `, ${touchSkipped} touch probe(s) skipped (control not fully on screen after scrolling)` : ''))
  }
  if (options.shots) writeBuildId(options.shots)
  process.exit(failures ? 1 : 0)
}

// Run as a command (not imported): compare real paths, which also holds on Windows and through a symlinked TEAM_BIN.
const realPath = (file) => { try { return realpathSync(file) } catch { return path.resolve(file) } }
if (process.argv[1] && realPath(process.argv[1]) === realPath(fileURLToPath(import.meta.url))) {
  main().catch((error) => {
    console.error(error)
    process.exit(70)
  })
}
