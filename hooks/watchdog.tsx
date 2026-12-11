import type { Register } from 'claude-code'
import { quotaResetAt } from './accounts'
import { hangUpState } from './hang-up-mode'

// Auto-continue watchdog: a dev-team or hang-up session never stays stalled. A turn that an API error ended is sent
// again with a growing delay and no cap; in hang-up mode a session left idle without the final report, a checkpoint
// that never fired and a prompt or dialog nobody answers are moved on too; a main turn with no step for STUCK is
// stopped and continued. While a run is watched, a resume note lets the launcher restart a process that died.
// Any prompt the user types resets the count. Plain sessions, vr-ide native sessions and the team switched off are
// never touched.

const MIN = 60_000
export const WATCHDOG = {
  retryMin: [1, 2, 5, 10, 15], // the delays after an API error, then every `retryEveryMin`, with no cap
  retryEveryMin: 15,
  resetGraceMin: 2, // a usage limit with no other account: after the window resets
  idleMin: 10, // hang-up: idle, no checkpoint, no 🏁 final report
  wakeGraceMin: 5, // hang-up: a ScheduleWakeup that did not fire by its time
  cronIdleMin: 65, // hang-up: idle with a cron armed and nothing heard from it
  stuckMin: 20, // a main turn with no step (its own or an agent's) for this long
  blockingMin: 65, // the same while a tool that waits by design (Monitor, TaskOutput, Workflow) runs
  waitingMin: 5, // hang-up: a prompt or dialog in a turn that nobody answers
  tickMs: 30_000,
}
// errors that waiting does not clear: still retried, at the long period, and flagged
const LASTING = new Set(['authentication_failed', 'oauth_org_not_allowed', 'account_on_hold', 'verification_required',
  'billing_error', 'cloud_credential_error', 'model_not_found', 'invalid_request'])

const TAG = 'ai-dev-team watchdog'
export const NUDGE = {
  error: (kind: string, n: number) => `${TAG}: the previous turn was ended by an API error (${kind}), retry ${n}. ` +
    'Continue the work exactly where it stopped: check running agents and the board first, redo the interrupted step, ' +
    'and do not repeat work already done.',
  idle: `${TAG}: the session has been idle with work open and no checkpoint armed, and the user is away (hang-up). ` +
    'Check running agents and the board, then start the next ready task or arm a checkpoint; end idle only with the ' +
    'final report opening with 🏁.',
  wake: `${TAG}: the armed checkpoint did not fire on time. Run it now: check running agents, post the board line, ` +
    'continue the work and arm the next checkpoint.',
  stuck: `${TAG}: the last step made no progress for ${WATCHDOG.stuckMin} minutes, so the turn was stopped. Find what ` +
    'hung (a command, a test, a server, a browser, a tool call), stop it, record it in the board notes, and continue ' +
    'the work another way.',
  waiting: `${TAG}: a prompt or dialog waited ${WATCHDOG.waitingMin} minutes for the away user, so the turn was ` +
    'stopped. Take the Recommended option, log it in decisions.md, and continue without asking.',
  resume: `${TAG}: Claude Code exited unexpectedly and the launcher restarted it. Every agent and background task of ` +
    'the previous process was stopped: check the board and running work, restart what was lost, and continue where ' +
    'the work stopped.',
}

type Failure = { kind: string; turnId: string; at: number; attempt: number }

const w = {
  off: false, // a vr-ide native session or worker: vr-ide alone runs those
  session: '',
  home: '',
  temp: '',
  account: '',
  resumeFile: '',
  resumeWritten: false,
  team: false, // the dev-team skill was loaded in this session
  teamSwitch: '' as '' | 'on' | 'off',
  mainTurn: '',
  lastMainTurn: '',
  activity: 0,
  status: 'idle' as 'busy' | 'waiting' | 'idle',
  statusSince: 0,
  failure: undefined as Failure | undefined,
  wakeDue: 0,
  cron: false,
  final: false, // the last main answer was the 🏁 final report
  nudges: 0,
  nudgeAt: 0,
  inFlight: new Map<string, string>(), // main-loop tool calls running: id → tool
  aborting: '',
  abortAt: 0,
  pending: '',
}

// the engine's clock as last read, carried on by the process clock between reads
let base = { clock: Date.now(), real: Date.now() }
const now = () => base.clock + Date.now() - base.real
async function sync($: any): Promise<void> {
  const read = await $.clock.now().catch(() => Date.now())
  base = { clock: read, real: Date.now() }
}
const BLOCKING = new Set(['Monitor', 'TaskOutput', 'Workflow'])
const stuckMs = () =>
  ([...w.inFlight.values()].some(tool => BLOCKING.has(tool)) ? WATCHDOG.blockingMin : WATCHDOG.stuckMin) * MIN

export function watchdogScope(): '' | 'away' | 'team' {
  if (w.off) return ''
  if (hangUpState() === 'active') return 'away'
  if (w.teamSwitch === 'off') return ''
  return w.team || w.teamSwitch === 'on' ? 'team' : ''
}

function retryAt(f: Failure): number {
  const step = LASTING.has(f.kind) ? WATCHDOG.retryEveryMin : (WATCHDOG.retryMin[f.attempt] ?? WATCHDOG.retryEveryMin)
  let at = f.at + step * MIN
  if (f.kind === 'rate_limit') {
    const reset = quotaResetAt()
    if (reset && reset > f.at) at = Math.max(at, reset + WATCHDOG.resetGraceMin * MIN)
  }
  return at
}

function idleDue(): { at: number; text: string } {
  const base = Math.max(w.activity, w.nudgeAt)
  if (w.wakeDue > base) return { at: w.wakeDue + WATCHDOG.wakeGraceMin * MIN, text: NUDGE.wake }
  if (w.cron) return { at: base + WATCHDOG.cronIdleMin * MIN, text: NUDGE.wake }
  return { at: base + WATCHDOG.idleMin * MIN, text: NUDGE.idle }
}

const clock = (at: number) => new Date(at).toTimeString().slice(0, 5)

function label($: any, next?: number): void {
  const f = w.failure
  if (!f && !w.nudges) return $.ui.status(undefined)
  const head = f && LASTING.has(f.kind) ? `⚠ ${f.kind}: retrying` : '⟳ auto-continue'
  $.ui.status(`${head} #${w.nudges}${next ? ` · next ${clock(next)}` : ''}`)
}

function fail(kind: string, turnId: string): void {
  if (w.failure && w.failure.turnId === turnId) {
    if (kind !== 'unknown') w.failure.kind = kind
    return
  }
  w.failure = { kind, turnId, at: now(), attempt: w.failure ? w.failure.attempt + 1 : 0 }
}

async function nudge($: any, text: string): Promise<void> {
  w.nudges += 1
  w.nudgeAt = now()
  w.activity = w.nudgeAt
  $.ui.toast(`⟳ ${TAG}: continuing the session (#${w.nudges})`)
  await $.prompt.submit({ text })
}

async function abort($: any, text: string): Promise<void> {
  w.aborting = w.mainTurn
  w.abortAt = now()
  w.pending = text
  await $.turn.abort({ turnId: w.mainTurn })
}

async function readState($: any, path: string): Promise<string> {
  try {
    return String(JSON.parse(await $.fs.read(path)).state || '')
  } catch {
    return ''
  }
}

// the launcher restarts a process that died while a run is watched; the note names the session to resume
async function resumeNote($: any, watched: boolean): Promise<void> {
  if (!w.resumeFile || watched === w.resumeWritten) return
  if (watched) {
    await $.fs.write(w.resumeFile, JSON.stringify({ account: w.account, session: w.session, prompt: NUDGE.resume }))
  } else {
    await $.fs.remove(w.resumeFile).catch(() => undefined)
  }
  w.resumeWritten = watched
}

export async function watchdogTick($: any): Promise<void> {
  await sync($)
  const switchState = await readState($, `${w.home}/.local/state/ai-dev-team/team/ai-dev-team-team-${w.session}`)
  w.teamSwitch = switchState === 'on' || switchState === 'off' ? switchState : ''
  if (!w.team && w.temp && w.session) w.team = await $.fs.exists(`${w.temp}/ai-dev-team-leader-v2-${w.session}`).catch(() => false)
  const scope = watchdogScope()
  await resumeNote($, scope !== '').catch(() => undefined)
  if (!scope) return label($)
  const t = now()
  if (w.aborting) {
    // the stopped turn's end submits the pending prompt; this is the fallback when that end is not heard
    if (t - w.abortAt < MIN) return
    w.aborting = ''
    w.mainTurn = ''
    const text = w.pending
    w.pending = ''
    return nudge($, text)
  }
  if (w.mainTurn) {
    if (scope === 'away' && w.status === 'waiting' && t - w.statusSince >= WATCHDOG.waitingMin * MIN) return abort($, NUDGE.waiting)
    if (w.status !== 'waiting' && t - w.activity >= stuckMs()) return abort($, NUDGE.stuck)
    return label($)
  }
  if (w.status === 'waiting') return label($)
  if (w.failure) {
    const at = retryAt(w.failure)
    if (t < at) return label($, at)
    w.failure.at = t
    return nudge($, NUDGE.error(w.failure.kind, w.failure.attempt + 1))
  }
  if (scope !== 'away' || w.final) return label($)
  const due = idleDue()
  if (t < due.at) return label($)
  if (due.text === NUDGE.wake) w.wakeDue = 0
  return nudge($, due.text)
}

// turn.step (one hook for the plugin, in register.tsx): any step, the main loop's or an agent's, is progress
export function watchdogStep(): void {
  w.activity = now()
}

// classic.StopFailure (one hook for the plugin, in register.tsx): an API error ended the main turn
export function watchdogStopFailure(error: string): void {
  fail(error || 'unknown', w.mainTurn || w.lastMainTurn)
}

// run by the plugin's one session.start hook (register.tsx)
export async function watchdogStart($: any): Promise<void> {
  w.off = Boolean((await $.env.get('AI_DEV_TEAM_NATIVE')) || (await $.env.get('AI_DEV_TEAM_WORKER')))
  w.session = await $.session.id()
  w.home = (await $.env.get('HOME')) || (await $.env.get('USERPROFILE')) || ''
  w.temp = (await $.env.get('TMPDIR')) || (await $.env.get('TEMP')) || (await $.env.get('TMP')) || '/tmp'
  w.account = (await $.env.get('AI_DEV_TEAM_ACCOUNT')) || 'default'
  const switchFile = (await $.env.get('AI_DEV_TEAM_SWITCH')) || ''
  w.resumeFile = switchFile ? switchFile.replace(/\.json$/, '') + '.resume.json' : ''
  await sync($)
  // a start (or a reload) begins a fresh watch: nothing is known about turns before it
  Object.assign(w, { resumeWritten: false, team: false, teamSwitch: '', mainTurn: '', lastMainTurn: '', status: 'idle',
    statusSince: now(), failure: undefined, wakeDue: 0, cron: false, final: false, nudges: 0, nudgeAt: 0, aborting: '',
    abortAt: 0, pending: '' })
  w.inFlight.clear()
  w.activity = now()
  $.clock.every(WATCHDOG.tickMs, () => void watchdogTick($).catch(() => undefined))
}

export const registerWatchdog = (on: Parameters<Register>[0]) => {
  on('turn.start', ($, e, next) => {
    w.activity = now()
    if (e.agentId === undefined) {
      w.mainTurn = e.turnId
      w.lastMainTurn = e.turnId
      w.final = false
    }
    return next(e)
  })

  on('turn.complete', ($, e, next) => {
    w.activity = now()
    if (e.agentId === undefined) {
      if (e.turnId === w.mainTurn) {
        w.mainTurn = ''
        w.inFlight.clear()
      }
      if (e.reason === 'error') fail('unknown', e.turnId)
      else if (e.reason === 'answer' || e.reason === 'refusal') w.failure = undefined
      w.final = e.answer.trimStart().startsWith('🏁')
      if (w.aborting && e.turnId === w.aborting) {
        const text = w.pending
        w.aborting = ''
        w.pending = ''
        $.clock.after(2_000, () => void nudge($, text).catch(() => undefined))
      }
    }
    return next(e)
  })

  on('session.state', ($, e, next) => {
    if (e.status !== w.status) {
      w.status = e.status
      w.statusSince = now()
    }
    return next(e)
  })

  on('prompt.submit', ($, e, next) => {
    w.activity = now()
    const kind = (e as any).origin?.kind
    if (kind === 'composer' || kind === 'bridge') {
      // the user is here: start the count again
      w.nudges = 0
      w.failure = undefined
      w.final = false
      $.ui.status(undefined)
    }
    return next(e)
  })

  on('tool.call', async ($, e, next) => {
    w.activity = now()
    const call = e as any
    const id = String(call.tool_use_id || `${call.tool}-${now()}`)
    if (call.agentId === undefined) {
      w.inFlight.set(id, String(call.tool))
      if (call.tool === 'ScheduleWakeup') w.wakeDue = call.stop ? 0 : now() + Number(call.delaySeconds || 0) * 1000
      else if (call.tool === 'CronCreate') w.cron = true
      else if (call.tool === 'CronDelete') w.cron = false
      else if (call.tool === 'Skill' && /^(ai-dev-team:)?dev-team$/.test(String(call.skill || ''))) w.team = true
    }
    try {
      return await next(e)
    } finally {
      w.inFlight.delete(id)
      w.activity = now()
    }
  }).catch(($, e, next) => next(e))
}
