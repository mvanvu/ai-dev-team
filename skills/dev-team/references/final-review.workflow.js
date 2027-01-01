export const meta = {
  name: 'dev-team-final-review',
  description: 'Review the feature per dimension, then adversarially verify serious findings',
  phases: [{ title: 'Review' }, { title: 'Verify' }],
}

const FINDINGS = { type: 'object', required: ['findings', 'notReviewed'], properties: {
  findings: { type: 'array', items: { type: 'object',
    required: ['title', 'file', 'severity', 'scenario', 'fix'], properties: {
      title: { type: 'string' }, file: { type: 'string' }, line: { type: 'integer' },
      severity: { type: 'string', enum: ['critical', 'high', 'blocker', 'major', 'medium', 'minor', 'low'] },
      scenario: { type: 'string' }, fix: { type: 'string' } } } },
  notReviewed: { type: 'array', items: { type: 'string' }, description: 'files or directories that you were asked to review, that matter for your dimension and that you did not get to. Not what you left out on purpose or was not yours: generated and lock files, files without a concern for your dimension, paths of other verifiers, what an earlier one covered. [] when you got through your part' } } }
const VERDICT = { type: 'object', required: ['status', 'reason'], properties: {
  status: { type: 'string', enum: ['confirmed', 'refuted', 'uncertain'] },
  reason: { type: 'string' } } }
const VERDICTS = { type: 'object', required: ['verdicts'], properties: { verdicts: { type: 'array', items: {
  ...VERDICT, required: ['number', ...VERDICT.required], properties: { number: { type: 'integer' }, ...VERDICT.properties } } } } }

// Plugin agents are namespaced; the leader passes the prefix it sees in the agent list.
const P = args.agentPrefix ?? 'ai-dev-team:'
// Every dimension is reviewed by the verifier agent type, loading the dimension's skill.
const VERIFIER = `${P}verifier`
const SKILL = { correctness: `${P}code-review-checklist`, security: `${P}security-review-checklist`, ui: `${P}ui-ux-design (Design QA section)` }
const SERIOUS = ['critical', 'high', 'blocker', 'major']
const reviewOnly = args.mode === 'review-only'
const ctx = [
  `Scope: ${args.scope}`,
  args.specPath ? `Spec: ${args.specPath}` : null,
  args.designPath ? `Plan: ${args.designPath}` : null,
  reviewOnly
    ? 'No task was verified in this scope. Do not run test suites or builds; the security dimension may run the stack\'s dependency audit once via $TEAM_BIN/run-heavy.sh (with split paths: the verifier whose paths hold the dependency manifest).'
    : 'Per-task verification and the sign-off already covered each task and ran the full suite: focus on interactions across tasks and on anything per-task verification could not see. Do not run test suites, builds or audits.',
  'Run at most one specific test via $TEAM_BIN/run-heavy.sh to prove a finding.',
  'Read the diff (directory by directory when it is long) and, of other code, only the ranges a change touches; never a whole large file, a generated or lock file, or an earlier verdict file.',
].filter(Boolean).join('\n')

// Shared cap on concurrent agents so the final review stays inside the resource budget.
const LIMIT = Math.max(1, args.maxAgents ?? 4)
let active = 0
const waiting = []
const slot = async run => {
  while (active >= LIMIT) await new Promise(resolve => waiting.push(resolve))
  active++
  try { return await run() } finally { active--; waiting.shift()?.() }
}

// A security, critical, high or blocker finding has an agent of its own to check it; other majors of one file share one.
const alone = f => f.severity !== 'major' || f.dimension === 'security'
const SHARE = 6
const shares = findings => {
  const open = new Map()
  const out = []
  for (const f of findings) {
    let share = alone(f) ? null : open.get(f.file)
    if (!share || share.length === SHARE) {
      share = []
      out.push(share)
      if (!alone(f)) open.set(f.file, share)
    }
    share.push(f)
  }
  return out
}
const HOW = 'Try to refute it by reading the code, callers, guards and tests. confirmed = reachable failure; refuted = prevented; uncertain = cannot decide.'
const verify = (share, schema, prompt) => slot(() => agent(`${prompt}\n${ctx}`,
  { agentType: VERIFIER, model: alone(share[0]) ? 'opus' : 'sonnet', label: `verify:${share[0].file}`, phase: 'Verify', schema, effort: 'high' }))
  .catch(() => null)
const verified = async share => {
  const none = { status: 'uncertain', reason: 'the check failed' }
  if (share.length === 1) {
    const v = await verify(share, VERDICT, `Adversarially verify this finding. ${HOW}\n${JSON.stringify(share[0])}`)
    return [{ ...share[0], verdict: v ?? none }]
  }
  const got = await verify(share, VERDICTS,
    `Adversarially verify each of these findings on its own; one verdict says nothing about the next. ${HOW} Return one verdict with its own reason per number.\n${share.map((f, i) => `${i + 1}. ${JSON.stringify(f)}`).join('\n')}`)
  // a missing, doubled or shifted number may move a verdict to another finding, so then none of them counts
  const sorted = [...(got?.verdicts ?? [])].sort((a, b) => a.number - b.number)
  const matched = sorted.length === share.length && sorted.every((v, i) => v.number === i + 1)
  return share.map((f, i) => ({ ...f, verdict: matched ? { status: sorted[i].status, reason: sorted[i].reason }
    : got ? { status: 'uncertain', reason: 'the verdict numbers do not match the findings' } : none }))
}

// `args.groups` (rule-checks.sh review-groups) splits a large diff: each dimension gets one verifier per group.
const groups = args.groups?.length > 1 ? args.groups : [null]
const parts = args.dimensions.flatMap(dimension => groups.map((group, i) => ({
  dimension, paths: group?.paths, label: group ? `review:${dimension}:${i + 1}` : `review:${dimension}`,
  others: groups.flatMap((g, n) => (g && n !== i ? [`- ${g.paths.join(', ')}`] : [])) })))

const groupText = p => p.paths ? [
  `The diff is split between verifiers. Review only your paths, in place of the paths in the scope's command: ${p.paths.map(x => JSON.stringify(x)).join(' ')}. When nothing in them concerns this dimension, return at once.`,
  `The other verifiers' paths:\n${p.others.join('\n')}`,
  `Contracts between the groups; check your side of each against the ranges of the other side, and any other call that crosses the groups:\n${(args.contracts ?? []).map(c => `- ${c}`).join('\n') || '- none named'}`,
].join('\n') : ''

const review = (p, label, extra = '') => slot(() => agent(
  [`Final review ${p.dimension}: the whole feature. Follow the ${SKILL[p.dimension]} skill.`, ctx, groupText(p), extra,
    'Return JSON only: `findings` (empty array if none) and `notReviewed`.'].filter(Boolean).join('\n'),
  { agentType: VERIFIER, model: 'opus', effort: 'high', label, phase: 'Review', schema: FINDINGS })).catch(() => null)

const WHOLE = ['the whole scope']
const reviewPart = async p => {
  const first = await review(p, p.label)
  if (!first) return { failed: true, findings: [], left: p.paths ?? WHOLE }
  if (!first.notReviewed.length) return { findings: first.findings, left: [] }
  const known = first.findings.map(f => `- ${f.file}: ${f.title}`).join('\n') || '- none'
  const next = await review(p, `${p.label}:rest`,
    `An earlier verifier covered the rest. Review only:\n${first.notReviewed.map(x => `- ${x}`).join('\n')}\nIts findings, not to be repeated:\n${known}`)
  return { findings: [...first.findings, ...(next?.findings ?? [])], left: next ? next.notReviewed : first.notReviewed }
}

const results = (await pipeline(
  parts,
  reviewPart,
  async (r, p) => {
    const found = r.findings.map(f => ({ ...f, dimension: p.dimension }))
    const below = found.filter(f => !SERIOUS.includes(f.severity)).map(f => ({ ...f, verdict: { status: 'unverified', reason: `${f.severity} severity: below the verification bar, not verified` } }))
    const judged = await parallel(shares(found.filter(f => SERIOUS.includes(f.severity))).map(share => () => verified(share)))
    return { ...r, dimension: p.dimension, findings: [...judged.flat(), ...below] }
  }
)).map((r, i) => r ?? { failed: true, dimension: parts[i].dimension, findings: [], left: parts[i].paths ?? WHOLE })

const missing = args.dimensions.filter(d => results.filter(r => r.dimension === d).every(r => r.failed)).length
if (missing) log(`${missing} review dimension(s) failed and are missing from the result`)
const notReviewed = results.filter(r => r.left.length).map(r => ({ dimension: r.dimension, files: r.left }))
for (const n of notReviewed) log(`not reviewed (${n.dimension}): ${n.files.join(', ')}`)
const all = results.flatMap(r => r.findings)
const confirmed = all.filter(f => f.verdict.status === 'confirmed')
const uncertain = all.filter(f => f.verdict.status === 'uncertain')
// `minor` holds every finding below the verification bar (medium, minor, low); each keeps its own severity.
const minor = all.filter(f => f.verdict.status === 'unverified')
const bySeverity = minor.reduce((n, f) => ({ ...n, [f.severity]: (n[f.severity] ?? 0) + 1 }), {})
log(`${all.length} findings: ${confirmed.length} confirmed, ${uncertain.length} uncertain, ${minor.length} unverified (${Object.entries(bySeverity).map(([s, n]) => `${n} ${s}`).join(', ') || 'none'})`)
return { confirmed, uncertain, minor, missingDimensions: missing, notReviewed }
