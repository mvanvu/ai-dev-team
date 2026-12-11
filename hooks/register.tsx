import type { Register } from 'claude-code'
import { accountsStart, accountsStep, accountsStopFailure, registerAccounts } from './accounts'
import { hangUpStart, registerHangUp } from './hang-up-mode'
import { registerWatchdog, watchdogStart, watchdogStep, watchdogStopFailure } from './watchdog'

// The plugin's one hooks module: the hang-up label in the prompt footer, the account line and /ai-dev-team:account,
// and the auto-continue watchdog of team and hang-up sessions.
export const register: Register = on => {
  registerHangUp(on)
  registerAccounts(on)
  registerWatchdog(on)
  on('turn.step', async function* ($, e, next) {
    accountsStep($, e)
    watchdogStep()
    return yield* next(e)
  })
  on('classic.StopFailure', async ($, e, next) => {
    const result = await next(e)
    watchdogStopFailure(String(e.error || ''))
    await accountsStopFailure($, String(e.error || '')).catch(() => undefined)
    return result
  }).catch(($, e, next) => next(e))
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    await hangUpStart($).catch(() => undefined)
    await accountsStart($).catch(() => undefined)
    await watchdogStart($).catch(() => undefined)
    return result
  })
}
