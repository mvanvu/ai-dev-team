import type { Register } from 'claude-code'

// Shows the session's hang-up state among the mode labels at the right of the prompt footer.
// leader-guard.py owns the state file; this module only reads it.
const NEON = '#39FF14'
const LABELS: Record<string, string> = { active: '💡 Hangs up', handoff: '💡 Hangs up (hand-off)' }

export const register: Register = on => {
  let state: string | undefined

  on('session.start', async ($, e, next) => {
    const result = await next(e)
    const home = await $.env.get('HOME')
    const session = await $.session.id()
    const marker = `${home}/.local/state/ai-dev-team/hang-up/ai-dev-team-hang-up-${session}`
    const poll = async () => {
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
    return result
  })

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
