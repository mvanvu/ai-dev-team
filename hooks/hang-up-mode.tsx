import type { Register } from 'claude-code'
import { homeDir } from './accounts'

// Shows the session's hang-up state among the mode labels at the right of the prompt footer.
// The guard (tools/team_tool/guard/) owns the state file; this module only reads it.
const NEON = '#39FF14'
const LABELS: Record<string, string> = { active: '💡 Hangs up', handoff: '💡 Hangs up (hand-off)' }

let state: string | undefined

// the session's hang-up state as last read: 'active', 'handoff' or undefined (the watchdog reads it)
export const hangUpState = (): string | undefined => state

// run by the plugin's one session.start hook (register.tsx)
export async function hangUpStart($: any): Promise<void> {
  const home = await homeDir($)
  const poll = async () => {
    // the id is read on every poll: a /clear or an in-session resume goes on under a new one, with no session.start
    const session = await $.session.id()
    const marker = `${home}/.local/state/ai-dev-team/hang-up/ai-dev-team-hang-up-${session}`
    let found: string | undefined
    try {
      found = JSON.parse(await $.fs.read(marker)).state
    } catch {
      found = undefined
    }
    const known = found && found in LABELS ? found : undefined
    if (known !== state) {
      state = known
      $.ui.invalidate('ui.render')
    }
  }
  await poll()
  $.clock.every(2000, poll)
}

export const registerHangUp = (on: Parameters<Register>[0]) => {
  on('ui.render', { component: 'SessionMode' }, ($, e, next) => {
    const label = state ? LABELS[state] : undefined
    if (!label) return next(e)
    const { Box, Text } = $.ui.resolve(e)
    return (
      <Box flexDirection="row">
        <Text color={NEON} weight="bold">{label}</Text>
        {e.props.modes.length > 0 ? <Text dimColor>{` & ${e.props.modes.join(' & ')}`}</Text> : null}
      </Box>
    )
  }).catch(($, e, next) => {
    // a surface that refuses the tree still gets the plain dim label
    const label = state ? LABELS[state] : undefined
    return label ? next({ ...e, props: { ...e.props, modes: [label, ...e.props.modes] } }) : next(e)
  })
}
