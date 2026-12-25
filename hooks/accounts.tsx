import type { Register } from 'claude-code'

// The account line under the prompt and the /ai-dev-team:account command.
// scripts/ai-dev-team (the launcher) owns the account folders and restarts Claude Code on another account; this
// module reads what the launcher put in the environment, writes only switch requests, quota notes, the names a
// rename sets (.names.json) and the auto switch's `enabled` flag (.auto.json) into the accounts folder, and never reads
// a login. Who an account is comes from its credential, never from the
// `oauthAccount` its .claude.json records (written only at a sign-in, so it goes stale when the credential is
// replaced): the session asks the profile API through its own credential handle and keeps the answer (e-mail and
// account id) in its account's quota note, which names the account for every other session and for the launcher.

const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$/
const BAR = 8
const SPENT = 95 // a window at or past this percent counts as spent
const SHORT: Record<string, string> = { five_hour: '5h', seven_day: '7d', fable: 'Fable' }
const USAGE_URL = 'https://api.anthropic.com/api/oauth/usage?cedar_ember=1&skip_spend=1'
const PROFILE_URL = 'https://api.anthropic.com/api/oauth/profile'
const USAGE_EVERY = 5 * 60_000 // the usage API, for the Fable limit and the quota before the first answer
const USAGE_BACKOFF = 10 * 60_000
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const INSTALL = 'https://raw.githubusercontent.com/mvanvu/ai-dev-team/master'
// the launcher stops every agent and background task of the old process, so the resumed turn records and restarts them
const STOPPED = 'Every agent and background task of the previous process was stopped. If any was running, first record ' +
  'where it stood (in an open dev-team run: one line in decisions.md and the board rows of the interrupted tasks), then start it again.'
const MANUAL = `The account was switched by the user's command. ${STOPPED} If nothing was running, only wait for the user.`

type Window = { kind: string; pct: number; resetsAt?: string }
type Auto = { enabled: boolean; tried: Record<string, number>; switches: number[] }

let account = 'default' // the folder id; what the user sees is accountName
let accountName = ''
let sharedGlobal = '' // the shared login's .claude.json, for its e-mail
let root = ''
let switchFile = ''
let windows: Window[] = [] // the session's own rate-limit figures (5h, 7d)
let apiWindows: Window[] = [] // the usage API's (5h, 7d, Fable)
let usageNext = 0
let liveEmail = '' // the e-mail of the credential the session uses, from the profile API
let liveUuid = '' // its account id
const live = { model: '', effort: '' }
let exitTimer: { cancel: () => void } | undefined // the /exit left for an older launcher after a switch request
let pluginVersion = '' // this plugin's version as loaded, shown under the quota line

// when a window resets, on the local clock: "3:40 PM", "tomorrow 9:00 AM", "Mon 9:00 AM", "Dec 17 9:00 AM"
function resetClock(resetsAt?: string): string {
  const at = resetsAt ? new Date(resetsAt) : null
  if (!at || isNaN(at.getTime()) || at.getTime() <= Date.now()) return ''
  const h = at.getHours()
  const time = `${h % 12 || 12}:${String(at.getMinutes()).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const days = Math.round((day(at) - day(new Date())) / 86_400_000)
  if (days <= 0) return time
  if (days === 1) return `tomorrow ${time}`
  if (days < 7) return `${DAYS[at.getDay()]} ${time}`
  return `${MONTHS[at.getMonth()]} ${at.getDate()} ${time}`
}

// "claude-opus-5-5[1m]" -> "Opus 5.5 [1m]"
function shortModel(id: string): string {
  const bare = id.replace(/^claude-/, '').replace(/-\d{8}$/, '')
  const m = bare.match(/^([a-z]+)-(\d+)-(\d+)(.*)$/)
  if (!m) return bare
  return `${m[1]!.charAt(0).toUpperCase()}${m[1]!.slice(1)} ${m[2]}.${m[3]}${m[4] ? ` ${m[4]}` : ''}`
}

// green below 50%, yellow from 50, orange from 80, red from 95
function loadColor(pct: number): string {
  return pct >= 95 ? 'red' : pct >= 80 ? '#ff8700' : pct >= 50 ? 'yellow' : 'green'
}

// 5h and 7d from the session's own figures when it has them (fresher), else from the usage API; then Fable
function shownWindows(): { name: string; pct: number; until: string }[] {
  const pick = (kind: string) => windows.find(w => w.kind === kind) ?? apiWindows.find(w => w.kind === kind)
  return ['five_hour', 'seven_day', 'fable'].map(pick).filter((w): w is Window => !!w).map(w => ({
    name: SHORT[w.kind] ?? w.kind,
    pct: Math.max(0, Math.min(100, Math.round(w.pct))),
    until: resetClock(w.resetsAt),
  }))
}

// the quota after an account in the list: " │ 5h 42% ⏳3:40 PM · 7d 12% · Fable 30%", the note's age past an hour, or
// "quota unknown" without windows (same text as `ai-dev-team list`)
function quotaText(list: Window[] | undefined, at: number | undefined): string {
  const parts = ['five_hour', 'seven_day', 'fable'].map(kind => {
    const w = list?.find(x => x.kind === kind)
    if (!w) return ''
    const resets = w.resetsAt ? new Date(w.resetsAt).getTime() : NaN
    if (!isNaN(resets) && resets <= Date.now()) return `${SHORT[kind]} 0%`
    const clock = resetClock(w.resetsAt)
    return `${SHORT[kind]} ${Math.max(0, Math.min(100, Math.round(w.pct)))}%${clock ? ` ⏳${clock}` : ''}`
  }).filter(Boolean)
  if (!parts.length) return ' │ quota unknown'
  const hours = typeof at === 'number' ? Math.floor((Date.now() - at) / 3_600_000) : 0
  const age = hours >= 1 ? ` (as of ${hours > 48 ? `${Math.floor(hours / 24)}d` : `${hours}h`} ago)` : ''
  return ` │ ${parts.join(' · ')}${age}`
}

async function fetchUsage($: any, now = false): Promise<void> {
  if (!now && Date.now() < usageNext) return
  usageNext = Date.now() + USAGE_EVERY
  const auth = await $.session.authorize().catch(() => null)
  if (!auth || auth.kind !== 'bearer') return
  // the quota first, so the line fills before the name is checked
  await fetchWindows($, auth.handle)
  await fetchProfile($, auth.handle).catch(() => undefined)
}

async function fetchWindows($: any, handle: string): Promise<void> {
  const res = await $.http
    .fetch(USAGE_URL, { auth: handle, headers: { 'anthropic-beta': 'oauth-2025-04-20' }, timeoutMs: 10_000 })
    .catch(() => null)
  if (!res || !res.ok) {
    usageNext = Date.now() + USAGE_BACKOFF
    return
  }
  let data: any
  try {
    data = JSON.parse(res.text)
  } catch {
    return
  }
  const found: Window[] = []
  for (const kind of ['five_hour', 'seven_day']) {
    const lim = data?.[kind]
    if (lim && lim.utilization !== undefined && lim.utilization !== null) {
      found.push({ kind, pct: Number(lim.utilization), resetsAt: lim.resets_at ?? undefined })
    }
  }
  for (const lim of Array.isArray(data?.limits) ? data.limits : []) {
    if (lim?.kind === 'weekly_scoped' && /fable/i.test(String(lim.scope?.model?.display_name ?? '')) && lim.percent !== undefined) {
      found.push({ kind: 'fable', pct: Number(lim.percent), resetsAt: lim.resets_at ?? undefined })
    }
  }
  apiWindows = found
  $.ui.invalidate('ui.render')
}

// the account the credential belongs to: the line is named by it, and a quota note carries it
async function fetchProfile($: any, handle: string): Promise<void> {
  const res = await $.http
    .fetch(PROFILE_URL, { auth: handle, headers: { 'anthropic-beta': 'oauth-2025-04-20' }, timeoutMs: 10_000 })
    .catch(() => null)
  if (!res || !res.ok) return
  let found: any
  try {
    found = JSON.parse(res.text)?.account
  } catch {
    return
  }
  const email = found?.email
  if (typeof email !== 'string' || !email) return
  // a new login (/login in the session): the session's own figures belong to the previous credential
  const changed = email !== liveEmail
  if (liveEmail && changed) windows = []
  liveEmail = email
  liveUuid = typeof found?.uuid === 'string' ? found.uuid : ''
  if (changed) await saveQuota($)
  await refreshName($)
}

// the label set with rename wins; else the credential's e-mail, else the id
async function refreshName($: any): Promise<void> {
  const email = liveEmail || (await emailOf($, account).catch(() => ''))
  const labels = await readJson<Record<string, string>>($, `${root}/.names.json`, {})
  accountName = labels[account] || email || account
  $.ui.invalidate('ui.render')
}

// the plain-text form, for /ai-dev-team:account list
function line(): string {
  const model = live.model ? ` │ 🤖 ${shortModel(live.model)}${live.effort ? ` · ${live.effort}` : ''}` : ''
  const head = `👤 ${accountName || account}${star(account)}${switchFile ? '' : ' (not via ai-dev-team)'}${model}`
  const shown = shownWindows()
  if (shown.length === 0) return `${head} │ quota after the first answer`
  return [head, ...shown.map(w => {
    const filled = Math.round((w.pct / 100) * BAR)
    return `${w.name} ${'█'.repeat(filled)}${'░'.repeat(BAR - filled)} ${w.pct}%${w.pct >= 80 ? ' 🔥' : ''}${w.until ? ` ⏳${w.until}` : ''}`
  })].join(' │ ')
}

async function readJson<T>($: any, path: string, fallback: T): Promise<T> {
  try {
    return { ...fallback, ...JSON.parse(await $.fs.read(path)) }
  } catch {
    return fallback
  }
}

type Account = { id: string; name: string; email: string; signedIn: boolean }
const RESERVED = new Set(['list', 'auto', 'cancel', 'setup', 'rename', 'login', 'remove', 'help'])

// the e-mail of the account's credential: its quota note, which a session on it wrote from the profile API; before any
// session wrote one, the `oauthAccount` its .claude.json recorded at the sign-in
async function emailOf($: any, id: string): Promise<string> {
  const note = await readJson<{ email?: unknown }>($, `${root}/.quota/${id}.json`, {})
  if (typeof note.email === 'string' && note.email) return note.email
  const data = await readJson<any>($, id === 'default' ? sharedGlobal : `${root}/${id}/.claude.json`, {})
  const email = data?.oauthAccount?.emailAddress
  return typeof email === 'string' ? email : ''
}

// every account with its name: the label set with rename, else its Claude e-mail, else its id (tools/team_tool/accounts)
async function accounts($: any): Promise<Account[]> {
  const labels = await readJson<Record<string, string>>($, `${root}/.names.json`, {})
  const ids = ['default']
  if (root) {
    let entries: { name: string; kind: string }[] = []
    try {
      entries = await $.fs.list(root)
    } catch {
      entries = []
    }
    for (const entry of entries) {
      if (entry.kind === 'dir' && NAME.test(entry.name) && entry.name !== 'default') ids.push(entry.name)
    }
  }
  const found: Account[] = []
  for (const id of ids) {
    // this session's account goes by the login it really uses, so its folder's stale e-mail names no other account
    const email = id === account && liveEmail ? liveEmail : await emailOf($, id)
    const signedIn = id === 'default' || (await $.fs.exists(`${root}/${id}/.team-signed-in`).catch(() => false))
    found.push({ id, name: labels[id] || email || id, email, signedIn })
  }
  return found
}

// the organization the account's sign-in recorded; '' when none is
async function orgOf($: any, id: string): Promise<string> {
  const data = await readJson<any>($, id === 'default' ? sharedGlobal : `${root}/${id}/.claude.json`, {})
  const org = data?.oauthAccount?.organizationUuid
  return typeof org === 'string' ? org : ''
}

// folders signed in to the login of the shared login: the same e-mail, and the same organization when both are known
// (one e-mail can sign in to two organizations, each with its own quota), as tools/team_tool/accounts tells them apart
async function sharedTwins($: any, list: Account[]): Promise<string[]> {
  const shared = list.find(a => a.id === 'default')
  if (!shared?.email) return []
  const org = await orgOf($, 'default')
  const twins: string[] = []
  for (const a of list) {
    if (a.id === 'default' || a.email.toLowerCase() !== shared.email.toLowerCase()) continue
    const own = await orgOf($, a.id)
    if (!org || !own || own === org) twins.push(a.id)
  }
  return twins
}

// an id match wins; else every account the name or e-mail fits, so a shared e-mail is never resolved by order
function findAccounts(list: Account[], query: string): Account[] {
  const q = query.trim().replace(/\s+/g, ' ').toLowerCase()
  if (!q) return []
  const exact = list.filter(a => a.id.toLowerCase() === q)
  return exact.length ? exact : list.filter(a => [a.name, a.email].some(v => v.toLowerCase() === q))
}

function findAccount(list: Account[], query: string): Account | undefined {
  const found = findAccounts(list, query)
  return found.length === 1 ? found[0] : undefined
}

function clash(list: Account[], query: string): string {
  const found = findAccounts(list, query)
  return found.length > 1 ? `"${query}" fits more than one account: ${found.map(a => a.id).join(', ')}. Type the id.` : ''
}

// the shared login is marked with a yellow star wherever an account is named
const star = (id: string): string => (id === 'default' ? ' ⭐' : '')

async function rename($: any, id: string, wanted: string): Promise<string> {
  const name = wanted.trim().replace(/\s+/g, ' ')
  if (!name || name.length > 40 || RESERVED.has(name.toLowerCase()) || /[\x00-\x1f]/.test(name)) {
    return `"${name}" cannot be a name (1-40 characters, not a command word).`
  }
  const list = await accounts($)
  // a folder of the shared login has no row of its own: the star row carries the name, and the folder's label goes
  const asked = id
  const twins = await sharedTwins($, list)
  if (twins.includes(id)) id = 'default'
  if (findAccounts(list, name).some(a => a.id !== id && a.id !== asked && !(id === 'default' && twins.includes(a.id)))) return `"${name}" already names another account.`
  const path = `${root}/.names.json`
  const labels = await readJson<Record<string, string>>($, path, {})
  delete labels[asked]
  labels[id] = name
  await $.fs.write(path, JSON.stringify(labels, null, 2))
  if (asked === account) accountName = name
  $.ui.invalidate('ui.render')
  return `Renamed to ${name}.`
}

// the note names the account by its credential (e-mail and account id) and carries its quota; written once the
// profile API answered, so it never names the account by a stale record
async function saveQuota($: any): Promise<void> {
  if (!root || !liveEmail) return
  const path = `${root}/.quota/${account}.json`
  const old = await readJson<{ email?: string; windows?: Window[] }>($, path, {})
  // a note of the same login keeps its figures until this session has its own
  const kept = old.email === liveEmail && Array.isArray(old.windows) ? old.windows : []
  const note = { at: Date.now(), email: liveEmail, uuid: liveUuid, windows: windows.length ? windows : kept }
  await $.fs.write(path, JSON.stringify(note)).catch(() => undefined)
}

// turn.step (one hook for the plugin, in register.tsx): the main loop's model and effort; a subagent's request is not the session's
export function accountsStep($: any, e: { agentId?: string; model: string; effort?: unknown }): void {
  if (e.agentId !== undefined) return
  const effort = e.effort === undefined ? '' : String(e.effort)
  if (live.model !== e.model || live.effort !== effort) {
    live.model = e.model
    live.effort = effort
    $.ui.invalidate('ui.render')
  }
}

// the quota windows that limit the session's model: 5h and 7d always, the Fable window only for a Fable model
function applying(): Window[] {
  const fable = /fable/i.test(live.model)
  return [...windows, ...apiWindows].filter(w => w.kind !== 'fable' || fable)
}

// when the spent quota windows of the session's model have all reset, in ms; undefined when none is spent
export function quotaResetAt(): number | undefined {
  let at: number | undefined
  for (const w of applying()) {
    const resets = w.resetsAt ? Date.parse(w.resetsAt) : NaN
    if (w.pct >= SPENT && resets > Date.now()) at = Math.max(at ?? 0, resets)
  }
  return at
}

// the fullest quota window of the session's model that has not reset, in percent (0 when none is known)
export function quotaLoad(): number {
  let load = 0
  for (const w of applying()) {
    const resets = w.resetsAt ? Date.parse(w.resetsAt) : NaN
    if (!(resets <= Date.now())) load = Math.max(load, w.pct)
  }
  return load
}

// the user's home as the guard (Python's expanduser) reads it: USERPROFILE first on Windows, HOME elsewhere
export async function homeDir($: any): Promise<string> {
  const info = await $.session.info().catch(() => undefined)
  const home = (await $.env.get('HOME').catch(() => '')) || ''
  const profile = (await $.env.get('USERPROFILE').catch(() => '')) || ''
  return info?.platform === 'windows' ? profile || home : home || profile
}

async function measure($: any, rateLimits: readonly { kind: string; percentUsed: number; resetsAt?: string }[]): Promise<void> {
  if (rateLimits.length === 0) return
  windows = rateLimits.map(r => ({ kind: r.kind, pct: r.percentUsed, resetsAt: r.resetsAt }))
  $.ui.invalidate('ui.render')
  await saveQuota($)
}

// the launcher sees the request when this process exits, and resumes the same session on `target`
async function requestSwitch($: any, target: string, prompt = '', shown = target): Promise<string> {
  if (!switchFile) {
    return `Switching needs the launcher: start Claude Code with ai-dev-team (install line: /ai-dev-team:account setup).`
  }
  const session = await $.session.id()
  await $.fs.write(switchFile, JSON.stringify({ account: target, session, prompt }))
  $.ui.toast(`⇄ switching to ${shown}…`)
  // the launcher stops the process itself; /exit is left for an older launcher, whose exit may still ask about tasks
  exitTimer?.cancel()
  exitTimer = $.clock.after(8_000, () => {
    exitTimer = undefined
    void $.command.run({ command: 'exit' }).catch(() => $.ui.toast(`Type /exit: ai-dev-team then resumes on ${shown}.`))
  })
  return `Switching to ${shown}: running agents and tasks are stopped, then Claude Code restarts on it and resumes this conversation.`
}

// run by the plugin's one session.start hook (register.tsx)
export async function accountsStart($: any): Promise<void> {
  account = (await $.env.get('AI_DEV_TEAM_ACCOUNT')) || 'default'
  switchFile = (await $.env.get('AI_DEV_TEAM_SWITCH')) || ''
  const home = await homeDir($)
  root = (await $.env.get('AI_DEV_TEAM_ROOT')) || `${home}/.local/state/ai-dev-team/accounts`
  const configDir = await $.env.get('CLAUDE_CONFIG_DIR')
  sharedGlobal = (await $.env.get('AI_DEV_TEAM_GLOBAL')) || (configDir && account === 'default' ? `${configDir}/.claude.json` : `${home}/.claude.json`)
  await refreshName($)
  pluginVersion = await $.fs.read(`${$.plugin.root}/.claude-plugin/plugin.json`)
    .then((text: string) => String(JSON.parse(text).version ?? ''))
    .catch(() => '')
  const usage = await $.session.usage().catch(() => undefined)
  await measure($, usage?.rateLimits ?? [])
  live.model = await $.session.model().catch(() => '')
  void fetchUsage($).catch(() => undefined)
  $.clock.every(60_000, () => {
    $.ui.invalidate('ui.render') // the day words of the reset times
    void fetchUsage($).catch(() => undefined)
  })
}

export const registerAccounts = (on: Parameters<Register>[0]) => {
  // the account line under the prompt, below the person's own status line when there is one
  on('ui.render', { component: 'StatusLine' }, async ($, e, next) => {
    // what the engine and the mods beneath draw here (the person's status line among it) stays above
    const beneath = await next(e)
    if (e.props.maxRows < 1) return beneath
    const { Box, Text } = $.ui.resolve(e)
    const shown = shownWindows()
    const compact = e.props.columns < 130 // a narrow terminal keeps the percents and drops the bars
    return (
      <Box flexDirection="column">
        {beneath}
        <Box flexDirection="row">
          <Text color="cyan" weight="bold">{`👤 ${accountName || account}${star(account)}`}</Text>
          {switchFile ? null : <Text dimColor> (not via ai-dev-team)</Text>}
          {live.model ? <Text color="gray"> │ </Text> : null}
          {live.model ? <Text color="magenta" weight="bold">{`🤖 ${shortModel(live.model)}`}</Text> : null}
          {live.model && live.effort ? <Text color="magenta">{` · ${live.effort}`}</Text> : null}
          {shown.length === 0 ? <Text dimColor> │ quota after the first answer</Text> : null}
          {shown.map(w => {
            const filled = Math.round((w.pct / 100) * BAR)
            const color = loadColor(w.pct)
            return (
              <Box key={w.name} flexDirection="row">
                <Text color="gray"> │ </Text>
                <Text color="cyan" weight="bold">{`${w.name} `}</Text>
                {compact ? null : <Text color={color}>{'█'.repeat(filled)}</Text>}
                {compact ? null : <Text color="gray">{`${'░'.repeat(BAR - filled)} `}</Text>}
                <Text color={color} weight="bold">{`${w.pct}%`}</Text>
                {w.pct >= 80 ? <Text> 🔥</Text> : null}
                {w.until ? <Text color="cyan">{` ⏳${w.until}`}</Text> : null}
              </Box>
            )
          })}
        </Box>
        {pluginVersion && e.props.maxRows > 1 ? <Text dimColor>{`ai-dev-team v${pluginVersion}`}</Text> : null}
      </Box>
    )
  }).catch(($, e, next) => next(e))


  on('session.measure', async ($, e, next) => {
    await measure($, e.rateLimits)
    return next(e)
  })

  on('command.run', { command: 'ai-dev-team:account' }, async ($, e) => {
    const words = e.args.trim().split(/\s+/).filter(Boolean)
    const [verb = 'list', arg = ''] = words
    const rest = words.slice(1).join(' ')
    if (verb === 'list') {
      await fetchUsage($, true).catch(() => undefined)
      const all = await accounts($)
      // a folder of the shared login's Claude account is no row of its own: the star row names it (they share a quota)
      const twinIds = await sharedTwins($, all)
      const list = all.filter(a => !twinIds.includes(a.id))
      const current = (a: Account) => a.id === account || (a.id === 'default' && twinIds.includes(account))
      const quotas = await Promise.all(list.map(async a => {
        const live = ['five_hour', 'seven_day', 'fable']
          .map(kind => windows.find(w => w.kind === kind) ?? apiWindows.find(w => w.kind === kind))
          .filter((w): w is Window => !!w)
        if (current(a) && live.length) return quotaText(live, Date.now())
        const notes = await Promise.all((a.id === 'default' ? ['default', ...twinIds] : [a.id]).map(id =>
          readJson<{ at?: number; email?: unknown; windows?: Window[] }>($, `${root}/.quota/${id}.json`, {})))
        const note = notes.filter(n => typeof n.email === 'string' && n.email.toLowerCase() === a.email.toLowerCase() && Array.isArray(n.windows))
          .sort((x, y) => (y.at ?? 0) - (x.at ?? 0))[0]
        return note ? quotaText(note.windows, note.at) : quotaText(undefined, undefined)
      }))
      // the id beside a name two accounts share, so `ai-dev-team remove <id>` or `ai-dev-team tidy` can tell them apart
      const rows = list.map((a, i) =>
        `${current(a) ? '●' : '○'} ${a.name}${star(a.id)}${a.email && a.email !== a.name ? ` (${a.email})` : ''}` +
        `${list.filter(b => b.name === a.name).length > 1 ? ` [${a.id}]` : ''}` +
        `${a.id === 'default' ? ', the shared login' : ''}` +
        `${a.id === 'default' && twinIds.length ? `, also in folder${twinIds.length > 1 ? 's' : ''} ${twinIds.join(', ')}` : ''}` +
        `${a.signedIn ? '' : `, not signed in: ai-dev-team login "${a.name}"`}${quotas[i]}`)
      // ai-dev-team tidy removes extra folders of one Claude account, a folder of the shared login's included
      const folders = list.filter(a => a.id !== 'default' && a.email).map(a => a.email.toLowerCase())
      // which login is the later one stands in the credential files, which this module does not read
      const later = twinIds.length
        ? '; one with a later login than the shared one stays, and ai-dev-team default moves that login there' : ''
      const twins = twinIds.length || new Set(folders).size < folders.length
        ? [`repeated accounts: ai-dev-team tidy in a terminal removes the extra folders${later}`] : []
      const auto = await readJson<Auto>($, `${root}/.auto.json`, { enabled: true, tried: {}, switches: [] })
      return { text: [...rows, ...twins, `auto switch on a usage limit: ${auto.enabled ? 'on' : 'off'}`, line()].join('\n') }
    }
    if (verb === 'setup') {
      return {
        text: [
          'Install ai-dev-team (and update the plugin) with one command, then open a new terminal:',
          `Linux / macOS:  curl -fsSL ${INSTALL}/install.sh | bash`,
          `Windows:        irm ${INSTALL}/install.ps1 | iex`,
          'Then start Claude Code with ai-dev-team, and sign another account in once: ai-dev-team login [<name>]',
        ].join('\n'),
      }
    }
    if (verb === 'cancel') {
      // the launcher stops the process within seconds of seeing the request, so this only wins when typed at once
      const pending = !!exitTimer
      exitTimer?.cancel()
      exitTimer = undefined
      if (switchFile) await $.fs.remove(switchFile).catch(() => undefined)
      return { text: pending ? 'Switch cancelled.' : 'No switch pending.' }
    }
    if (verb === 'auto') {
      if (arg !== 'on' && arg !== 'off') return { text: 'Usage: /ai-dev-team:account auto on|off' }
      // only the flag changes: what the accounts tool's pick() keeps there (tried, switches) is read just before the write
      const path = `${root}/.auto.json`
      const auto = await readJson<Record<string, unknown>>($, path, {})
      await $.fs.write(path, JSON.stringify({ ...auto, enabled: arg === 'on' }))
      return { text: `Automatic switch on a usage limit: ${arg}.` }
    }
    if (verb === 'rename') {
      // rename <new name> names this session's account; rename <account> = <new name> names another
      const [left = '', right = ''] = rest.includes('=') ? rest.split('=', 2).map(v => v.trim()) : ['', rest]
      if (!right) return { text: 'Usage: /ai-dev-team:account rename <new name>, or rename <account> = <new name>' }
      const list = await accounts($)
      const target = left ? findAccount(list, left) : { id: account }
      if (!target) return { text: clash(list, left) || `No account ${left}.` }
      return { text: await rename($, target.id, right) }
    }
    const query = words.join(' ')
    await fetchUsage($, true).catch(() => undefined)
    const list = await accounts($)
    const ambiguous = clash(list, query)
    if (ambiguous) return { text: ambiguous }
    const known = findAccount(list, query)
    if (!known) return { text: `No account ${query}. Sign it in first, in a terminal: ai-dev-team login "${query}"` }
    if (known.id === account) return { text: `This session already runs on ${known.name}.` }
    if (!known.signedIn) return { text: `${known.name} is not signed in: ai-dev-team login "${known.name}"` }
    return { text: await requestSwitch($, known.id, MANUAL, known.name) }
  }).catch(($, e, next) => next(e)) // a failed answer falls back to the skill's own text
}
