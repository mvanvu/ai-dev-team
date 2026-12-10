import type { Register } from 'claude-code'
import { accountsStart, registerAccounts } from './accounts'
import { hangUpStart, registerHangUp } from './hang-up-mode'

// The plugin's one hooks module: the hang-up label in the prompt footer, and the account line and /ai-dev-team:account.
export const register: Register = on => {
  registerHangUp(on)
  registerAccounts(on)
  on('session.start', async ($, e, next) => {
    const result = await next(e)
    await hangUpStart($).catch(() => undefined)
    await accountsStart($).catch(() => undefined)
    return result
  })
}
