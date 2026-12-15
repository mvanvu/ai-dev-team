import { expect, mock, test } from 'claude-code/testing'

const LINE = {
  plugin: 'ai-dev-team',
  surface: 'terminal',
  component: 'StatusLine',
  props: { text: null, isManaged: false, isWorking: false, maxRows: 3, columns: 160 },
} as const

test('each quota window takes the colour of its load', async ($, on) => {
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('ui.invalidate', () => ({ value: undefined }))
  await $.session.measure({
    context: {} as any,
    rateLimits: [
      { kind: 'five_hour', percentUsed: 30 },
      { kind: 'seven_day', percentUsed: 85 },
    ],
    changed: ['rateLimits'],
  } as any)
  const ui = await $.ui.mount(LINE as any)
  const low = await ui.find({ type: 'Text', text: '30%' })
  const high = await ui.find({ type: 'Text', text: '85%' })
  expect((low as any)?.props?.color).toBe('green')
  expect((high as any)?.props?.color).toBe('#ff8700')
  await ui.unmount()
})

test('the thresholds: yellow from 50, red from 95', async ($, on) => {
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('ui.invalidate', () => ({ value: undefined }))
  await $.session.measure({
    context: {} as any,
    rateLimits: [
      { kind: 'five_hour', percentUsed: 50 },
      { kind: 'seven_day', percentUsed: 96 },
    ],
    changed: ['rateLimits'],
  } as any)
  const ui = await $.ui.mount(LINE as any)
  expect(((await ui.find({ type: 'Text', text: '50%' })) as any)?.props?.color).toBe('yellow')
  expect(((await ui.find({ type: 'Text', text: '96%' })) as any)?.props?.color).toBe('red')
  await ui.unmount()
})

test('reset times read as a clock, with the day when it is not today', async ($, on) => {
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('ui.invalidate', () => ({ value: undefined }))
  const soon = new Date(Date.now() + 30 * 60_000)
  const later = new Date(Date.now() + 3 * 86_400_000)
  await $.session.measure({
    context: {} as any,
    rateLimits: [
      { kind: 'five_hour', percentUsed: 10, resetsAt: soon.toISOString() },
      { kind: 'seven_day', percentUsed: 20, resetsAt: later.toISOString() },
    ],
    changed: ['rateLimits'],
  } as any)
  const ui = await $.ui.mount(LINE as any)
  const clocks = ((await ui.findAll({ type: 'Text', text: /⏳/ })) as any[]).map(t => t.text)
  const time = /\d{1,2}:\d{2} (AM|PM)$/
  expect(clocks.length).toBe(2)
  expect(time.test(clocks[0]) && !/tomorrow|Sun|Mon|Tue|Wed|Thu|Fri|Sat/.test(clocks[0].replace(/^ ⏳(tomorrow )?/, ''))).toBe(true)
  expect(/⏳(Sun|Mon|Tue|Wed|Thu|Fri|Sat) \d{1,2}:\d{2} (AM|PM)$/.test(clocks[1])).toBe(true)
  await ui.unmount()
})

test('the Fable limit comes from the usage API', async ($, on) => {
  on('session.authorize', () => ({ value: { handle: 'h', kind: 'bearer' } }))
  on('http.fetch', () => ({
    value: {
      status: 200, ok: true, headers: {},
      text: JSON.stringify({
        five_hour: { utilization: 12, resets_at: null },
        limits: [{ kind: 'weekly_scoped', percent: 97, scope: { model: { display_name: 'Fable' } } }],
      }),
    },
  }))
  on('session.model', () => ({ value: 'claude-opus-5-5' }))
  on('env.get', () => ({ value: '' }))
  on('clock.every', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: (e as any).cwd }))
  on('ui.invalidate', () => ({ value: undefined }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  for (let i = 0; i < 50; i++) await Promise.resolve() // the usage fetch the start leaves running
  const ui = await $.ui.mount(LINE as any)
  expect(((await ui.find({ type: 'Text', text: '97%' })) as any)?.props?.color).toBe('red')
  expect(((await ui.find({ type: 'Text', text: /Fable/ })) as any)?.text).toBe('Fable ')
  expect(((await ui.find({ type: 'Text', text: /🤖/ })) as any)?.text).toBe('🤖 Opus 5.5')
  await ui.unmount()
})

test('an account without a name shows its Claude e-mail; rename names it', async ($, on) => {
  const files: Record<string, string> = {
    '/h/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'me@example.com' } }),
    '/s/work/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'work@example.com' } }),
    '/s/work/.team-signed-in': '',
  }
  const env: Record<string, string> = { HOME: '/h', AI_DEV_TEAM_ROOT: '/s', AI_DEV_TEAM_SWITCH: '/s/.switch/1.json' }
  on('env.get', (_, e) => ({ value: env[e.name] }))
  on('fs.read', (_, e) => (e.path in files ? { value: files[e.path] } : { deny: 'ENOENT' }) as any)
  on('fs.write', (_, e) => ((files[e.path] = e.text), { value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.list', () => ({ value: [{ name: 'work', kind: 'dir', size: 0, mtimeMs: 0, isLink: false }] }))
  on('session.usage', () => ({ value: { rateLimits: [] } as any }))
  on('session.model', () => ({ value: '' }))
  on('session.authorize', () => ({ value: null }))
  on('clock.every', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: (e as any).cwd }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  const ui = await $.ui.mount(LINE as any)
  expect(((await ui.find({ type: 'Text', text: /👤/ })) as any)?.text).toBe('👤 me@example.com ⭐')
  await ui.unmount()

  const listed = await $.command.run({ command: 'ai-dev-team:account', args: 'list' } as any)
  expect(listed.text).toContain('● me@example.com ⭐, the shared login')
  expect(listed.text).toContain('○ work@example.com')
  await $.command.run({ command: 'ai-dev-team:account', args: 'rename Personal' } as any)
  await $.command.run({ command: 'ai-dev-team:account', args: 'rename work@example.com = Work' } as any)
  expect(JSON.parse(files['/s/.names.json']!)).toEqual({ default: 'Personal', work: 'Work' })
  const again = await $.ui.mount(LINE as any)
  expect(((await again.find({ type: 'Text', text: /👤/ })) as any)?.text).toBe('👤 Personal ⭐')
  await again.unmount()
})

test('the line is named by the credential, never by a stale record, and the note keeps its identity', async ($, on) => {
  const files: Record<string, string> = {
    '/h/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'me@example.com' } }),
  }
  const env: Record<string, string> = { HOME: '/h', AI_DEV_TEAM_ROOT: '/s', AI_DEV_TEAM_SWITCH: '/s/.switch/1.json' }
  on('env.get', (_, e) => ({ value: env[e.name] }))
  on('fs.read', (_, e) => (e.path in files ? { value: files[e.path] } : { deny: 'ENOENT' }) as any)
  on('fs.write', (_, e) => ((files[e.path] = e.text), { value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.list', () => ({ value: [] }))
  on('session.usage', () => ({ value: { rateLimits: [] } as any }))
  on('session.model', () => ({ value: '' }))
  on('session.authorize', () => ({ value: { handle: 'h', kind: 'bearer' } }))
  on('http.fetch', (_, e) => ({
    value: {
      status: 200, ok: true, headers: {},
      text: /profile/.test((e as any).url) ? JSON.stringify({ account: { email: 'other@example.com', uuid: 'u-other' } }) : '{}',
    },
  }))
  on('clock.every', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('session.start', (_, e) => ({ cwd: (e as any).cwd }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  for (let i = 0; i < 300; i++) await Promise.resolve() // the usage and profile fetches the start leaves running
  const ui = await $.ui.mount(LINE as any)
  expect(((await ui.find({ type: 'Text', text: /👤/ })) as any)?.text).toBe('👤 other@example.com ⭐')
  expect(await ui.find({ type: 'Text', text: /⚠|me@example/ })).toBeFalsy()
  await ui.unmount()
  expect(JSON.parse(files['/s/.quota/default.json']!)).toMatchObject({ email: 'other@example.com', uuid: 'u-other', windows: [] })
  await $.session.measure({ context: {} as any, rateLimits: [{ kind: 'five_hour', percentUsed: 40 }], changed: ['rateLimits'] } as any)
  expect(JSON.parse(files['/s/.quota/default.json']!)).toMatchObject({ email: 'other@example.com', uuid: 'u-other', windows: [{ kind: 'five_hour', pct: 40 }] })
  const list = await $.command.run({ command: 'ai-dev-team:account', args: 'list' } as any)
  expect(list.text).not.toContain('me@example.com')
})

test('the account command reads the login again: a /login in the session shows at once, with no old figures', async ($, on) => {
  const files: Record<string, string> = {
    '/h/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'me@example.com' } }),
  }
  let login = 'other@example.com'
  const env: Record<string, string> = { HOME: '/h', AI_DEV_TEAM_ROOT: '/s', AI_DEV_TEAM_SWITCH: '/s/.switch/1.json' }
  on('env.get', (_, e) => ({ value: env[e.name] }))
  on('fs.read', (_, e) => (e.path in files ? { value: files[e.path] } : { deny: 'ENOENT' }) as any)
  on('fs.write', (_, e) => ((files[e.path] = e.text), { value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.list', () => ({ value: [] }))
  on('session.usage', () => ({ value: { rateLimits: [] } as any }))
  on('session.model', () => ({ value: '' }))
  on('session.authorize', () => ({ value: { handle: 'h', kind: 'bearer' } }))
  on('http.fetch', (_, e) => ({
    value: {
      status: 200, ok: true, headers: {},
      text: /profile/.test((e as any).url) ? JSON.stringify({ account: { email: login } }) : '{}',
    },
  }))
  on('clock.every', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('session.measure', (_, e) => ({ changed: e.changed }))
  on('session.start', (_, e) => ({ cwd: (e as any).cwd }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  for (let i = 0; i < 300; i++) await Promise.resolve()
  await $.session.measure({ context: {} as any, rateLimits: [{ kind: 'five_hour', percentUsed: 70 }], changed: ['rateLimits'] } as any)

  const wrong = await $.command.run({ command: 'ai-dev-team:account', args: 'me@example.com' } as any)
  expect(wrong.text).toBe('No account me@example.com. Sign it in first, in a terminal: ai-dev-team login "me@example.com"')

  login = 'me@example.com' // the user signed in again inside the session
  const right = await $.command.run({ command: 'ai-dev-team:account', args: 'me@example.com' } as any)
  expect(right.text).toBe('This session already runs on me@example.com.')
  const ui = await $.ui.mount(LINE as any)
  expect(((await ui.find({ type: 'Text', text: /👤/ })) as any)?.text).toBe('👤 me@example.com ⭐')
  expect(await ui.find({ type: 'Text', text: /⚠/ })).toBeFalsy()
  expect(await ui.find({ type: 'Text', text: /70%/ })).toBeFalsy()
  await ui.unmount()
})

test("the session's account goes by its live login, so another folder with the stale e-mail is switched to", async ($, on) => {
  const files: Record<string, string> = {
    '/h/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'me@example.com' } }),
    '/s/me/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'me@example.com' } }),
    '/s/me/.team-signed-in': '',
  }
  const env: Record<string, string> = { HOME: '/h', AI_DEV_TEAM_ROOT: '/s', AI_DEV_TEAM_SWITCH: '/s/.switch/1.json' }
  on('env.get', (_, e) => ({ value: env[e.name] }))
  on('fs.read', (_, e) => (e.path in files ? { value: files[e.path] } : { deny: 'ENOENT' }) as any)
  on('fs.write', (_, e) => ((files[e.path] = e.text), { value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.list', () => ({ value: [{ name: 'me', kind: 'dir', size: 0, mtimeMs: 0, isLink: false }] }))
  on('session.usage', () => ({ value: { rateLimits: [] } as any }))
  on('session.model', () => ({ value: '' }))
  on('session.id', () => ({ value: 'sid' }))
  on('session.authorize', () => ({ value: { handle: 'h', kind: 'bearer' } }))
  on('http.fetch', (_, e) => ({
    value: {
      status: 200, ok: true, headers: {},
      text: /profile/.test((e as any).url) ? JSON.stringify({ account: { email: 'other@example.com' } }) : '{}',
    },
  }))
  on('clock.every', () => ({ value: undefined }))
  on('clock.after', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: (e as any).cwd }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  for (let i = 0; i < 300; i++) await Promise.resolve()

  const listed = await $.command.run({ command: 'ai-dev-team:account', args: 'list' } as any)
  expect(listed.text).toContain('● other@example.com ⭐, the shared login')
  const moved = await $.command.run({ command: 'ai-dev-team:account', args: 'me@example.com' } as any)
  expect(moved.text).toBe('Switching to me@example.com: running agents and tasks are stopped, then Claude Code restarts on it and resumes this conversation.')
  const request = JSON.parse(files['/s/.switch/1.json']!)
  expect(request.account).toBe('me')
  expect(request.prompt).toContain('record where it stood')
})

test('the shared login carries a star and folds a folder of its Claude account, which switches by id only', async ($, on) => {
  const files: Record<string, string> = {
    '/h/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'me@example.com' } }),
    '/s/me/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'me@example.com' } }),
    '/s/me/.team-signed-in': '',
  }
  const env: Record<string, string> = { HOME: '/h', AI_DEV_TEAM_ROOT: '/s', AI_DEV_TEAM_SWITCH: '/s/.switch/1.json' }
  on('env.get', (_, e) => ({ value: env[e.name] }))
  on('fs.read', (_, e) => (e.path in files ? { value: files[e.path] } : { deny: 'ENOENT' }) as any)
  on('fs.write', (_, e) => ((files[e.path] = e.text), { value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.list', () => ({ value: [{ name: 'me', kind: 'dir', size: 0, mtimeMs: 0, isLink: false }] }))
  on('session.usage', () => ({ value: { rateLimits: [] } as any }))
  on('session.model', () => ({ value: '' }))
  on('session.id', () => ({ value: 'sid' }))
  on('session.authorize', () => ({ value: { handle: 'h', kind: 'bearer' } }))
  on('http.fetch', (_, e) => ({
    value: {
      status: 200, ok: true, headers: {},
      text: /profile/.test((e as any).url) ? JSON.stringify({ account: { email: 'me@example.com' } }) : '{}',
    },
  }))
  on('clock.every', () => ({ value: undefined }))
  on('clock.after', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: (e as any).cwd }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  for (let i = 0; i < 300; i++) await Promise.resolve()

  const listed = await $.command.run({ command: 'ai-dev-team:account', args: 'list' } as any)
  expect(listed.text).toContain('● me@example.com ⭐, the shared login, also in folder me │')
  expect(listed.text).not.toContain('○ me@example.com')
  expect(listed.text).toContain('repeated accounts: ai-dev-team tidy')
  expect(listed.text).toContain('👤 me@example.com ⭐ ')
  const fits = await $.command.run({ command: 'ai-dev-team:account', args: 'me@example.com' } as any)
  expect(fits.text).toBe('"me@example.com" fits more than one account: default, me. Type the id.')
  expect(files['/s/.switch/1.json']).toBeUndefined()
  const moved = await $.command.run({ command: 'ai-dev-team:account', args: 'me' } as any)
  expect(moved.text).toContain('Switching to me@example.com')
  expect(JSON.parse(files['/s/.switch/1.json']!).account).toBe('me')
})

test('one e-mail in two organizations stays two accounts', async ($, on) => {
  const files: Record<string, string> = {
    '/h/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'me@example.com', organizationUuid: 'personal' } }),
    '/s/me/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'me@example.com', organizationUuid: 'team' } }),
    '/s/me/.team-signed-in': '',
  }
  const env: Record<string, string> = { HOME: '/h', AI_DEV_TEAM_ROOT: '/s', AI_DEV_TEAM_SWITCH: '/s/.switch/1.json' }
  on('env.get', (_, e) => ({ value: env[e.name] }))
  on('fs.read', (_, e) => (e.path in files ? { value: files[e.path] } : { deny: 'ENOENT' }) as any)
  on('fs.write', (_, e) => ((files[e.path] = e.text), { value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.list', () => ({ value: [{ name: 'me', kind: 'dir', size: 0, mtimeMs: 0, isLink: false }] }))
  on('session.usage', () => ({ value: { rateLimits: [] } as any }))
  on('session.model', () => ({ value: '' }))
  on('session.id', () => ({ value: 'sid' }))
  on('session.authorize', () => ({ value: { handle: 'h', kind: 'bearer' } }))
  on('http.fetch', (_, e) => ({
    value: {
      status: 200, ok: true, headers: {},
      text: /profile/.test((e as any).url) ? JSON.stringify({ account: { email: 'me@example.com' } }) : '{}',
    },
  }))
  on('clock.every', () => ({ value: undefined }))
  on('clock.after', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: (e as any).cwd }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  for (let i = 0; i < 300; i++) await Promise.resolve()

  const listed = await $.command.run({ command: 'ai-dev-team:account', args: 'list' } as any)
  expect(listed.text).toContain('● me@example.com ⭐ [default], the shared login │')
  expect(listed.text).toContain('○ me@example.com [me]')
  expect(listed.text).not.toContain('also in folder')
  expect(listed.text).not.toContain('ai-dev-team tidy')
})

test('the plugin version shows under the quota line', async ($, on) => {
  on('env.get', () => ({ value: '' }))
  on('fs.read', (_, e) => (e.path.endsWith('/.claude-plugin/plugin.json')
    ? { value: JSON.stringify({ name: 'ai-dev-team', version: '9.8.7' }) } : { deny: 'ENOENT' }) as any)
  on('session.usage', () => ({ value: { rateLimits: [] } as any }))
  on('session.model', () => ({ value: '' }))
  on('session.authorize', () => ({ value: null }))
  on('clock.every', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: (e as any).cwd }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  const ui = await $.ui.mount(LINE as any)
  expect(((await ui.find({ type: 'Text', text: /^ai-dev-team v/ })) as any)?.text).toBe('ai-dev-team v9.8.7')
  await ui.unmount()
  const one = await $.ui.mount({ ...LINE, props: { ...LINE.props, maxRows: 1 } } as any)
  expect(await one.find({ type: 'Text', text: /^ai-dev-team v/ })).toBe(undefined)
  await one.unmount()
})

test('auto on|off changes only the flag, keeping what the launcher records there', async ($, on) => {
  const files: Record<string, string> = {
    '/s/.auto.json': JSON.stringify({ enabled: true, tried: { work: 123 }, switches: [456] }),
  }
  const env: Record<string, string> = { HOME: '/h', AI_DEV_TEAM_ROOT: '/s', AI_DEV_TEAM_SWITCH: '/s/.switch/1.json' }
  on('env.get', (_, e) => ({ value: env[e.name] }))
  on('fs.read', (_, e) => (e.path in files ? { value: files[e.path] } : { deny: 'ENOENT' }) as any)
  on('fs.write', (_, e) => ((files[e.path] = e.text), { value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.list', () => ({ value: [] }))
  on('session.usage', () => ({ value: { rateLimits: [] } as any }))
  on('session.model', () => ({ value: '' }))
  on('session.authorize', () => ({ value: null }))
  on('clock.every', () => ({ value: undefined }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('session.start', (_, e) => ({ cwd: (e as any).cwd }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  await $.command.run({ command: 'ai-dev-team:account', args: 'auto off' } as any)
  expect(JSON.parse(files['/s/.auto.json']!)).toEqual({ enabled: false, tried: { work: 123 }, switches: [456] })
})

test('cancel right after a switch request stops the /exit left for an older launcher', async ($, on) => {
  const clock = mock.clock(on, { now: Date.UTC(2026, 0, 1, 1, 0) })
  const files: Record<string, string> = {
    '/h/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'me@example.com' } }),
    '/s/work/.claude.json': JSON.stringify({ oauthAccount: { emailAddress: 'work@example.com' } }),
    '/s/work/.team-signed-in': '',
  }
  const env: Record<string, string> = { HOME: '/h', AI_DEV_TEAM_ROOT: '/s', AI_DEV_TEAM_SWITCH: '/s/.switch/1.json' }
  const ran: string[] = []
  on('env.get', (_, e) => ({ value: env[e.name] }))
  on('fs.read', (_, e) => (e.path in files ? { value: files[e.path] } : { deny: 'ENOENT' }) as any)
  on('fs.write', (_, e) => ((files[e.path] = e.text), { value: undefined }))
  on('fs.remove', (_, e) => (delete files[e.path], { value: undefined }))
  on('fs.exists', (_, e) => ({ value: e.path in files }))
  on('fs.list', () => ({ value: [{ name: 'work', kind: 'dir', size: 0, mtimeMs: 0, isLink: false }] }))
  on('session.usage', () => ({ value: { rateLimits: [] } as any }))
  on('session.model', () => ({ value: '' }))
  on('session.id', () => ({ value: 'sid' }))
  on('session.authorize', () => ({ value: null }))
  on('ui.invalidate', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('command.run', { command: 'exit' }, (_, e) => (ran.push(e.command), { text: '' }) as any)
  on('session.start', (_, e) => ({ cwd: (e as any).cwd }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true } as any)
  const moved = await $.command.run({ command: 'ai-dev-team:account', args: 'work' } as any)
  expect(moved.text).toContain('Switching to work@example.com')
  expect(files['/s/.switch/1.json']).toBeTruthy()
  const cancelled = await $.command.run({ command: 'ai-dev-team:account', args: 'cancel' } as any)
  expect(cancelled.text).toBe('Switch cancelled.')
  expect(files['/s/.switch/1.json']).toBeUndefined()
  await clock.advance(10_000)
  expect(ran).toEqual([])
})
