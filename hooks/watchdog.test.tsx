import { expect, mock, test } from 'claude-code/testing'

const MIN = 60_000
const HOME = '/home/u'
const SWITCH = '/state/.switch/42.json'
const RESUME = '/state/.switch/42.resume.json'
const SID = '0b7c2a4e-1111-4222-8333-944455556666'

// a session with the plugin's files in memory; `mode` puts the session in a team run, hang-up mode, or neither
async function session($: any, on: any, mode: 'team' | 'away' | 'plain' | 'off', extra: Record<string, string> = {}) {
  const clock = mock.clock(on, { now: Date.UTC(2026, 0, 1, 1, 0) })
  const id = SID
  on('session.id', () => ({ value: SID }) as any)
  const files: Record<string, string> = {}
  if (mode === 'team') files[`${HOME}/.local/state/ai-dev-team/team/ai-dev-team-team-${id}`] = JSON.stringify({ state: 'on' })
  if (mode === 'off') files[`${HOME}/.local/state/ai-dev-team/team/ai-dev-team-team-${id}`] = JSON.stringify({ state: 'off' })
  if (mode === 'away') files[`${HOME}/.local/state/ai-dev-team/hang-up/ai-dev-team-hang-up-${id}`] = JSON.stringify({ state: 'active' })
  const env: Record<string, string> = { HOME, AI_DEV_TEAM_SWITCH: SWITCH, AI_DEV_TEAM_ACCOUNT: 'work', TMPDIR: '/tmp', ...extra }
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
  on('session.usage', () => ({ value: { rateLimits: [] } }) as any)
  on('session.model', () => ({ value: 'claude-opus-5-5' }))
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
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  await clock.advance(30_000) // the first tick reads the team switch and hang-up state
  const turn = async (id: string, reason: 'answer' | 'error' | 'aborted' = 'answer', answer = 'done') => {
    await $.turn.start({ text: '', turnId: id } as any)
    await $.turn.complete({ turnId: id, reason, answer, durationMs: 1, isAborted: reason === 'aborted' } as any)
  }
  return { clock, files, sent, aborted, status, turn }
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

test('a plain session or a team switched off is never touched', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'off')
  await s.turn('t1', 'error', '')
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(0)
  expect(s.files[RESUME]).toBe(undefined)
})

test('a vr-ide native session is left to vr-ide', { timeoutMs: 120_000 }, async ($, on) => {
  const s = await session($, on, 'away', { AI_DEV_TEAM_NATIVE: '1' })
  await s.turn('t1', 'error', '')
  await s.clock.advance(30 * MIN)
  expect(s.sent.length).toBe(0)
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
