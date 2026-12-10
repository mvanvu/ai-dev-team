import type { Register } from 'claude-code'

// The account line under the prompt and the /team-account command.
// scripts/team-claude (the launcher) owns the account folders and restarts Claude Code on another account; this
// module reads what the launcher put in the environment, writes only switch requests and quota notes into the
// accounts folder, and never reads a login.

const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$/
const BAR = 8
const SPENT = 95 // a window at or past this percent counts as spent
const AUTO_MAX = 4 // automatic switches per hour
const RETRY_MS = 60 * 60 * 1000 // an account an automatic switch left is not picked again within this
const SHORT: Record<string, string> = { five_hour: '5h', seven_day: '7d' }
const INSTALL = 'https://raw.githubusercontent.com/mvanvu/ai-dev-team/master'
const CONTINUE = 'The account was switched after a usage limit; continue the work where it stopped.'

type Window = { kind: string; pct: number; resetsAt?: string }
type Auto = { enabled: boolean; tried: Record<string, number>; switches: number[] }

let account = 'default'
let root = ''
let switchFile = ''
let windows: Window[] = []

function left(resetsAt?: string): string {
  const ms = resetsAt ? Date.parse(resetsAt) - Date.now() : NaN
  if (!(ms > 0)) return ''
  const h = Math.floor(ms / 3_600_000)
  const m = Math.floor((ms % 3_600_000) / 60_000)
  return h >= 24 ? `${Math.floor(h / 24)}d${h % 24}h` : h > 0 ? `${h}h${m}m` : `${m}m`
}

function line(): string {
  const head = `👤 ${account}${switchFile ? '' : ' (not via team-claude)'}`
  const shown = windows.filter(w => SHORT[w.kind])
  if (shown.length === 0) return `${head} │ quota after the first answer`
  return [head, ...shown.map(w => {
    const pct = Math.max(0, Math.min(100, Math.round(w.pct)))
    const filled = Math.round((pct / 100) * BAR)
    const until = left(w.resetsAt)
    return `${SHORT[w.kind]} ${'█'.repeat(filled)}${'░'.repeat(BAR - filled)} ${pct}%${pct >= 80 ? ' 🔥' : ''}${until ? ` ⏳${until}` : ''}`
  })].join(' │ ')
}

async function readJson<T>($: any, path: string, fallback: T): Promise<T> {
  try {
    return { ...fallback, ...JSON.parse(await $.fs.read(path)) }
  } catch {
    return fallback
  }
}

async function accounts($: any): Promise<{ name: string; signedIn: boolean }[]> {
  const found = [{ name: 'default', signedIn: true }]
  if (!root) return found
  let entries: { name: string; kind: string }[] = []
  try {
    entries = await $.fs.list(root)
  } catch {
    return found
  }
  for (const entry of entries) {
    if (entry.kind !== 'dir' || !NAME.test(entry.name) || entry.name === 'default') continue
    const signedIn = await $.fs.exists(`${root}/${entry.name}/.team-signed-in`).catch(() => false)
    found.push({ name: entry.name, signedIn })
  }
  return found
}

async function saveQuota($: any): Promise<void> {
  if (!root || windows.length === 0) return
  await $.fs.write(`${root}/.quota/${account}.json`, JSON.stringify({ at: Date.now(), windows })).catch(() => undefined)
}

async function measure($: any, rateLimits: readonly { kind: string; percentUsed: number; resetsAt?: string }[]): Promise<void> {
  windows = rateLimits.map(r => ({ kind: r.kind, pct: r.percentUsed, resetsAt: r.resetsAt }))
  $.ui.status(line())
  await saveQuota($)
}

// the launcher sees the request when this process exits, and resumes the same session on `target`
async function requestSwitch($: any, target: string, prompt = ''): Promise<string> {
  if (!switchFile) {
    return `Switching needs the launcher: start Claude Code with team-claude (install line: /team-account setup).`
  }
  const session = await $.session.id()
  await $.fs.write(switchFile, JSON.stringify({ account: target, session, prompt }))
  $.ui.toast(`⇄ switching to ${target}…`)
  $.clock.after(400, () => {
    void $.command.run({ command: 'exit' }).catch(() => $.ui.toast(`Type /exit: team-claude then resumes on ${target}.`))
  })
  return `Switching to ${target}: Claude Code restarts on it and resumes this conversation.`
}

async function spent($: any, name: string): Promise<number | undefined> {
  const note = await readJson<{ windows: Window[] }>($, `${root}/.quota/${name}.json`, { windows: [] })
  let worst = 0
  for (const w of note.windows) {
    const resets = w.resetsAt ? Date.parse(w.resetsAt) : NaN
    if (w.pct >= SPENT && !(resets <= Date.now())) return undefined
    if (!(resets <= Date.now())) worst = Math.max(worst, w.pct)
  }
  return worst
}

async function autoSwitch($: any): Promise<void> {
  if (!switchFile) return
  const path = `${root}/.auto.json`
  const auto = await readJson<Auto>($, path, { enabled: true, tried: {}, switches: [] })
  if (!auto.enabled) return
  const now = Date.now()
  auto.switches = auto.switches.filter(t => now - t < 3_600_000)
  if (auto.switches.length >= AUTO_MAX) {
    $.ui.toast(`Usage limit on ${account}: ${AUTO_MAX} automatic switches this hour already, so none now.`)
    return
  }
  auto.tried[account] = now
  windows = windows.map(w => (w.kind === 'five_hour' ? { ...w, pct: Math.max(w.pct, 100) } : w))
  await saveQuota($)
  let best: { name: string; load: number } | undefined
  for (const a of await accounts($)) {
    if (a.name === account || !a.signedIn || now - (auto.tried[a.name] ?? 0) < RETRY_MS) continue
    const load = await spent($, a.name)
    if (load !== undefined && (!best || load < best.load)) best = { name: a.name, load }
  }
  if (!best) {
    await $.fs.write(path, JSON.stringify(auto)).catch(() => undefined)
    $.ui.toast(`Usage limit on ${account}: no other signed-in account has quota left.`)
    return
  }
  auto.switches.push(now)
  await $.fs.write(path, JSON.stringify(auto)).catch(() => undefined)
  await requestSwitch($, best.name, `${CONTINUE} (${account} → ${best.name}; if a dev-team run is open, add one line to decisions.md first.)`)
}

// run by the plugin's one session.start hook (register.tsx)
export async function accountsStart($: any): Promise<void> {
  account = (await $.env.get('TEAM_CLAUDE_ACCOUNT')) || 'default'
  switchFile = (await $.env.get('TEAM_CLAUDE_SWITCH')) || ''
  root = (await $.env.get('TEAM_CLAUDE_ROOT')) || `${(await $.env.get('HOME')) || (await $.env.get('USERPROFILE'))}/.local/state/ai-dev-team/accounts`
  await $.command.register({
    name: 'team-account',
    description: 'Claude account of this session: /team-account [list | <name> | auto on|off | cancel | setup]',
    immediate: true,
  })
  const usage = await $.session.usage().catch(() => undefined)
  await measure($, usage?.rateLimits ?? [])
  $.clock.every(60_000, () => $.ui.status(line()))
}

export const registerAccounts = (on: Parameters<Register>[0]) => {
  on('session.measure', async ($, e, next) => {
    await measure($, e.rateLimits)
    return next(e)
  })

  on('classic.StopFailure', async ($, e, next) => {
    const result = await next(e)
    if (e.error === 'rate_limit') await autoSwitch($).catch(() => undefined)
    return result
  }).catch(($, e, next) => next(e))

  on('command.run', { command: 'team-account' }, async ($, e) => {
    const [verb = 'list', arg = ''] = e.args.trim().split(/\s+/).filter(Boolean)
    if (verb === 'list') {
      const rows = (await accounts($)).map(a =>
        `${a.name === account ? '●' : '○'} ${a.name}${a.signedIn ? '' : ' (not signed in: team-claude login ' + a.name + ')'}`)
      const auto = await readJson<Auto>($, `${root}/.auto.json`, { enabled: true, tried: {}, switches: [] })
      return { text: [...rows, `auto switch on a usage limit: ${auto.enabled ? 'on' : 'off'}`, line()].join('\n') }
    }
    if (verb === 'setup') {
      return {
        text: [
          'Install team-claude (and update the plugin) with one command, then open a new terminal:',
          `Linux / macOS:  curl -fsSL ${INSTALL}/install.sh | bash`,
          `Windows:        irm ${INSTALL}/install.ps1 | iex`,
          'Then start Claude Code with team-claude, and sign another account in once: team-claude login <name>',
        ].join('\n'),
      }
    }
    if (verb === 'cancel') {
      if (switchFile) await $.fs.remove(switchFile).catch(() => undefined)
      return { text: 'No switch pending.' }
    }
    if (verb === 'auto') {
      if (arg !== 'on' && arg !== 'off') return { text: 'Usage: /team-account auto on|off' }
      const path = `${root}/.auto.json`
      const auto = await readJson<Auto>($, path, { enabled: true, tried: {}, switches: [] })
      auto.enabled = arg === 'on'
      await $.fs.write(path, JSON.stringify(auto))
      return { text: `Automatic switch on a usage limit: ${arg}.` }
    }
    const target = verb
    if (target === account) return { text: `This session already runs on ${target}.` }
    const known = (await accounts($)).find(a => a.name === target)
    if (!known) return { text: `No account ${target}. Sign it in first, in a terminal of its own: team-claude login ${target}` }
    if (!known.signedIn) return { text: `${target} is not signed in: team-claude login ${target}` }
    return { text: await requestSwitch($, target) }
  })
}
