import { expect, mock, test } from 'claude-code/testing'

const MIN = 60_000
const HOME = '/home/u'
const SWITCH = '/state/.switch/42.json'
const RESUME = '/state/.switch/42.resume.json'
const SID = '0b7c2a4e-1111-4222-8333-944455556666'
const SID2 = '7d1e9f00-2222-4333-8444-a55566667777'
const teamFile = (id: string) => `${HOME}/.local/state/ai-dev-team/team/ai-dev-team-team-${id}`
const hangUpFile = (id: string) => `${HOME}/.local/state/ai-dev-team/hang-up/ai-dev-team-hang-up-${id}`

type Options = {
  env?: Record<string, string>
  rateLimits?: { kind: string; percentUsed: number; resetsAt?: string }[]
  model?: string
  setup?: (on: any) => void
}

// a session with the plugin's files in memory; `mode` puts the session in a team run, hang-up mode, or neither
async function session($: any, on: any, mode: 'team' | 'away' | 'plain' | 'off' | 'away-off', opts: Options = {}) {
  const clock = mock.clock(on, { now: Date.UTC(2026, 0, 1, 1, 0) })
  const sid = { value: SID } // a /clear in the test moves it on
  on('session.id', () => ({ value: sid.value }) as any)
  const files: Record<string, string> = {}
  if (mode === 'team') files[teamFile(SID)] = JSON.stringify({ state: 'on' })
  if (mode === 'off' || mode === 'away-off') files[teamFile(SID)] = JSON.stringify({ state: 'off' })
  if (mode === 'away' || mode === 'away-off') files[hangUpFile(SID)] = JSON.stringify({ state: 'active' })
  const env: Record<string, string> = { HOME, AI_DEV_TEAM_SWITCH: SWITCH, AI_DEV_TEAM_ACCOUNT: 'work', TMPDIR: '/tmp', ...opts.env }
  const sent: string[] = []
  const aborted: string[] = []
  const status: (string | undefined)[] = []
  on('env.get', (_: any, e: any) => ({ value: env[e.name] }))
  on('fs.read', (_: any, e: any) => (e.path in files ? { value: files[e.path] } : { deny: 'ENOENT' }) as any)
  on('fs.write', (_: any, e: any) => ((files[e.path] = e.text), { value: undefined }))
  on('fs.remove', (_: any, e: any) => (delete files[e.path], { value: undefined }))
  on('fs.exists', (_: any, e: any) => ({ value: e.path in files }))
  on('fs.list', () => ({ value: [] }))
  on('http.fetch', () => ({ deny: 'offline' }) as any)
  on('session.authorize', () => ({ deny: 'none' }) as any)
  // every test sets the session's quota figures, so none carries over from the test before
  on('session.usage', () => ({ value: { rateLimits: opts.rateLimits ?? [{ kind: 'five_hour', percentUsed: 1 }] } }) as any)
  on('session.model', () => ({ value: opts.model ?? 'claude-opus-5-5' }))
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }) as any)
  on('ui.status', (_: any, e: any) => (status.push(e.text), { value: undefined }) as any)
  on('prompt.submit', (_: any, e: any) => (/^ai-dev-team watchdog:/.test(e.text) && sent.push(e.text), { text: e.text }) as any)
  on('turn.abort', (_: any, e: any) => (aborted.push(e.turnId), { value: undefined }) as any)
  on('turn.start', (_: any, e: any) => ({ turnId: e.turnId }))
  on('turn.complete', (_: any, e: any) => ({ text: e.answer }))
  on('session.state', (_: any, e: any) => ({ status: e.status }))
  on('classic.StopFailure', () => ({}) as any)
  opts.setup?.(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  await clock.advance(30_000) // the first tick reads the team switch and hang-up state
  const turn = async (id: string, reason: 'answer' | 'error' | 'aborted' = 'answer', answer = 'done') => {
    await $.turn.start({ text: '', turnId: id } as any)
    await $.turn.complete({ turnId: id, reason, answer, durationMs: 1, isAborted: reason === 'aborted' } as any)
  }
  return { clock, files, sent, aborted, status, turn, sid }
}

test('an API error in a team run is sent again after 1, 2 and 5 minutes, until a turn succeeds', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'team')
  await $.turn.start({ text: 'build', turnId: 't1' } as any)
  await $.classic.StopFailure({ error: 'server_error' } as any)
  await $.turn.complete({ turnId: 't1', reason: 'error', answer: '', durationMs: 1, isAborted: false } as any)
  await s.clock.advance(30_000)
  expect(s.sent.length).toBe(0)
  await s.clock.advance(60_000)
  expect(s.sent.length).toBe(1)
  expect(s.sent[0]).toMatch(/API error \(server_error\), retry 1/)
  await s.turn('t2', 'error', '')
  await s.clock.advance(90_000)
  expect(s.sent.length).toBe(1)
  await s.clock.advance(60_000)
  expect(s.sent.length).toBe(2)
  await s.turn('t3', 'error', '')
  await s.clock.advance(4 * MIN)
  expect(s.sent.length).toBe(2)
  await s.clock.advance(90_000)
  expect(s.sent.length).toBe(3)
  await s.turn('t4', 'answer', 'working')
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(3) // a team run with the user present is never nudged for being idle
})

test('a team switched off is never touched', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'off')
  await s.turn('t1', 'error', '')
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(0)
  expect(s.files[RESUME]).toBe(undefined)
})

test('a plain session is never touched', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'plain')
  await s.turn('t1', 'error', '')
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(0)
  expect(s.files[RESUME]).toBe(undefined)
})

test('a plain session stays untouched after the guard denied the dev-team skill', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'plain', {
    setup: on => on('classic.PreToolUse', (_: any, e: any) => (e.tool === 'Skill' ? { deny: 'the team is off' } : {}) as any),
  })
  await $.turn.start({ text: '', turnId: 't1' } as any)
  await $.tool.call({ tool: 'Skill', skill: 'ai-dev-team:dev-team' } as any).catch(() => undefined)
  await $.turn.complete({ turnId: 't1', reason: 'error', answer: '', durationMs: 1, isAborted: false } as any)
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(0)
  expect(s.files[RESUME]).toBe(undefined)
})

test('a launcher session with no switch yet counts as on, like the guard', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'plain', { env: { AI_DEV_TEAM_LAUNCHER: '1' } })
  expect(JSON.parse(s.files[RESUME] || '{}')).toEqual(expect.objectContaining({ session: SID }))
  await s.turn('t1', 'error', '')
  await s.clock.advance(90_000)
  expect(s.sent.length).toBe(1)
})

test('/ai-dev-team:off wins over hang-up mode', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'away-off')
  await s.turn('t1', 'error', '')
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(0)
  expect(s.files[RESUME]).toBe(undefined)
})

test('the resume note goes when the watch ends', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'team')
  expect(s.files[RESUME]).toBeTruthy()
  s.files[teamFile(SID)] = JSON.stringify({ state: 'off' })
  await s.clock.advance(30_000)
  expect(s.files[RESUME]).toBe(undefined)
})

test('/clear: the new session id is watched on its own switch, and the resume note follows it', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'team')
  expect(JSON.parse(s.files[RESUME]!).session).toBe(SID)
  s.sid.value = SID2 // /clear: same process, new id, no session.start
  await s.clock.advance(30_000)
  expect(s.files[RESUME]).toBe(undefined) // a plain session's default is off
  await s.turn('t1', 'error', '')
  await s.clock.advance(5 * MIN)
  expect(s.sent.length).toBe(0)
  s.files[teamFile(SID2)] = JSON.stringify({ state: 'on' })
  await s.clock.advance(30_000)
  expect(JSON.parse(s.files[RESUME]!).session).toBe(SID2)
})

test('/clear out of hang-up mode: the new session is not nudged', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'away')
  s.sid.value = SID2
  await s.clock.advance(30_000)
  await s.turn('t1', 'answer', 'Waiting for the reviewer.')
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(0)
})

test('hang-up: a dialog left open while the main loop is idle is moved on once', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'away')
  await s.turn('t1', 'answer', 'Agents running.')
  await $.session.state({ status: 'waiting', waitingFor: 'dialog open' } as any)
  await s.clock.advance(4 * MIN)
  expect(s.sent.length).toBe(0)
  await s.clock.advance(90_000)
  expect(s.sent.length).toBe(1)
  expect(s.sent[0]).toMatch(/main loop was idle/)
  await s.clock.advance(20 * MIN)
  expect(s.sent.length).toBe(1)
})

test('hang-up: a turn the dialog nudge started while the dialog stays open is never stopped in a loop', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'away')
  await s.turn('t1', 'answer', 'Agents running.')
  await $.session.state({ status: 'waiting', waitingFor: 'dialog open' } as any)
  await s.clock.advance(5 * MIN + 30_000)
  expect(s.sent.length).toBe(1)
  await $.turn.start({ text: '', turnId: 't2' } as any) // the nudge starts a main turn; the dialog stays open
  await s.clock.advance(15 * MIN) // a stuck stop may come only after 20 minutes with no step
  expect(s.aborted).toEqual([])
  expect(s.sent.length).toBe(1)
})

test('hang-up: a main turn stopped for an open dialog is stopped once per waiting spell', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'away')
  await $.turn.start({ text: '', turnId: 't1' } as any)
  await $.session.state({ status: 'waiting', waitingFor: 'dialog open' } as any)
  await s.clock.advance(5 * MIN + 30_000)
  expect(s.aborted).toEqual(['t1'])
  await $.turn.complete({ turnId: 't1', reason: 'aborted', answer: '', durationMs: 1, isAborted: true } as any)
  await s.clock.advance(5_000)
  expect(s.sent.length).toBe(1)
  await $.turn.start({ text: '', turnId: 't2' } as any) // the waiting prompt's turn, the dialog still open
  await s.clock.advance(15 * MIN)
  expect(s.aborted).toEqual(['t1'])
})

test('hang-up: once the waiting move is used, a main turn hanging behind an open dialog is still stopped', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'away')
  await s.turn('t1', 'answer', 'Agents running.')
  await $.session.state({ status: 'waiting', waitingFor: 'dialog open' } as any)
  await s.clock.advance(5 * MIN + 30_000)
  expect(s.sent.length).toBe(1) // the spell's one move
  await $.turn.start({ text: '', turnId: 't2' } as any) // its turn then hangs, the dialog still open
  await s.clock.advance(19 * MIN)
  expect(s.aborted).toEqual([])
  await s.clock.advance(90_000)
  expect(s.aborted).toEqual(['t2'])
  await $.turn.complete({ turnId: 't2', reason: 'aborted', answer: '', durationMs: 1, isAborted: true } as any)
  await s.clock.advance(5_000)
  expect(s.sent[1]).toMatch(/no progress for 20 minutes/)
  await $.turn.start({ text: '', turnId: 't3' } as any)
  await s.clock.advance(10 * MIN)
  expect(s.aborted).toEqual(['t2']) // one stop per stalled stretch
})

test('a usage limit is not held back by a spent Fable window when the session runs another model', { timeoutMs: 120_000 }, async ($, on) => {
  const later = new Date(Date.now() + 5 * 86_400_000).toISOString()
  const s = await session($, on, 'team', { rateLimits: [{ kind: 'five_hour', percentUsed: 40 }, { kind: 'fable', percentUsed: 97, resetsAt: later }] })
  await $.turn.start({ text: '', turnId: 't1' } as any)
  await $.classic.StopFailure({ error: 'rate_limit' } as any)
  await $.turn.complete({ turnId: 't1', reason: 'error', answer: '', durationMs: 1, isAborted: false } as any)
  await s.clock.advance(90_000)
  expect(s.sent.length).toBe(1)
})

test('a usage limit on a Fable model waits for the Fable window', { timeoutMs: 120_000 }, async ($, on) => {
  const later = new Date(Date.now() + 5 * 86_400_000).toISOString()
  const s = await session($, on, 'team', {
    model: 'claude-fable-1-0',
    rateLimits: [{ kind: 'five_hour', percentUsed: 40 }, { kind: 'fable', percentUsed: 97, resetsAt: later }],
  })
  await $.turn.start({ text: '', turnId: 't1' } as any)
  await $.classic.StopFailure({ error: 'rate_limit' } as any)
  await $.turn.complete({ turnId: 't1', reason: 'error', answer: '', durationMs: 1, isAborted: false } as any)
  await s.clock.advance(10 * MIN)
  expect(s.sent.length).toBe(0)
})

test("a nearly spent launcher account waits past watch-limit's silence before a retry", { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'team', { rateLimits: [{ kind: 'five_hour', percentUsed: 92 }] })
  await s.turn('t1', 'error', '')
  await s.clock.advance(150_000)
  expect(s.sent.length).toBe(0)
  await s.clock.advance(60_000)
  expect(s.sent.length).toBe(1)
})

test('hang-up: an idle session is moved on after 10 minutes, never after the 🏁 final report', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'away')
  await s.turn('t1', 'answer', 'Waiting for the reviewer.')
  await s.clock.advance(9 * MIN)
  expect(s.sent.length).toBe(0)
  await s.clock.advance(90_000)
  expect(s.sent.length).toBe(1)
  expect(s.sent[0]).toMatch(/idle with work open/)
  await s.turn('t2', 'answer', '🏁 All tasks done.')
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(1)
})

test('hang-up: a checkpoint that did not fire is run 5 minutes after its time', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'away')
  await $.turn.start({ text: '', turnId: 't1' } as any)
  await $.tool.call({ tool: 'ScheduleWakeup', delaySeconds: 1800, prompt: 'watchdog checkpoint', reason: 'agents' } as any).catch(() => undefined)
  await $.turn.complete({ turnId: 't1', reason: 'answer', answer: 'Agents running.', durationMs: 1, isAborted: false } as any)
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(0)
  await s.clock.advance(6 * MIN)
  expect(s.sent.length).toBe(1)
  expect(s.sent[0]).toMatch(/checkpoint did not fire/)
})

test('a main turn with no step for 20 minutes is stopped and continued', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'team')
  await $.turn.start({ text: '', turnId: 't1' } as any)
  await s.clock.advance(19 * MIN)
  expect(s.aborted.length).toBe(0)
  await s.clock.advance(90_000)
  expect(s.aborted).toEqual(['t1'])
  await $.turn.complete({ turnId: 't1', reason: 'aborted', answer: '', durationMs: 1, isAborted: true } as any)
  await s.clock.advance(5_000)
  expect(s.sent.length).toBe(1)
  expect(s.sent[0]).toMatch(/no progress for 20 minutes/)
})

test('hang-up: a prompt nobody answers for 5 minutes stops the turn', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'away')
  await $.turn.start({ text: '', turnId: 't1' } as any)
  await $.session.state({ status: 'waiting', waitingFor: 'dialog open' } as any)
  await s.clock.advance(4 * MIN)
  expect(s.aborted.length).toBe(0)
  await s.clock.advance(90_000)
  expect(s.aborted).toEqual(['t1'])
})

test('a watched run keeps the launcher resume note, and the user typing resets the count', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'team')
  expect(JSON.parse(s.files[RESUME] || '{}')).toEqual(expect.objectContaining({ account: 'work', session: SID }))
  await s.turn('t1', 'error', '')
  await s.clock.advance(90_000)
  expect(s.sent.length).toBe(1)
  await s.turn('t2', 'error', '')
  await $.prompt.submit({ text: 'what now?', origin: { kind: 'composer' } } as any)
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(1)
})
