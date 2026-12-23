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
  notReviewed: { type: 'array', items: { type: 'string' }, description: 'files or directories that you were asked to review, that matter for your dimension and that you did not get to. Not what you left out on purpose or was not yours: generated and lock files, files without a concern for your dimension, paths of other reviewers, what an earlier reviewer covered. [] when you got through your part' } } }
const VERDICT = { type: 'object', required: ['status', 'reason'], properties: {
  status: { type: 'string', enum: ['confirmed', 'refuted', 'uncertain'] },
  reason: { type: 'string' } } }

// Plugin agents are namespaced; the leader passes the prefix it sees in the agent list.
const P = args.agentPrefix ?? 'ai-dev-team:'
// Every dimension is reviewed by the one reviewer agent type, loading the dimension's skill.
const REVIEWER = `${P}reviewer`
const SKILL = { correctness: `${P}code-review-checklist`, security: `${P}security-review-checklist`, ui: `${P}ui-ux-design (Design QA section)` }
const SERIOUS = ['critical', 'high', 'blocker', 'major']
const reviewOnly = args.mode === 'review-only'
const ctx = [
  `Scope: ${args.scope}`,
  args.specPath ? `Spec: ${args.specPath}` : null,
  args.designPath ? `Plan: ${args.designPath}` : null,
  reviewOnly
    ? 'No QC ran for this scope. Do not run test suites or builds; the security dimension may run the stack\'s dependency audit once via $TEAM_BIN/run-heavy.sh (with split paths: the reviewer whose paths hold the dependency manifest).'
    : 'Per-task review and QC sign-off already covered each task and ran the full suite: focus on interactions across tasks and on anything per-task review could not see. Do not run test suites, builds or audits.',
  'Run at most one specific test via $TEAM_BIN/run-heavy.sh to prove a finding.',
  'Read the diff (directory by directory when it is long) and, of other code, only the ranges a change touches; never a whole large file, a generated or lock file, or an earlier review report.',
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

const verifierModel = f => (f.severity === 'major' && f.dimension !== 'security' ? 'sonnet' : 'opus')

// `args.groups` (rule-checks.sh review-groups) splits a large diff: each dimension gets one reviewer per group.
const groups = args.groups?.length > 1 ? args.groups : [null]
const parts = args.dimensions.flatMap(dimension => groups.map((group, i) => ({
  dimension, paths: group?.paths, label: group ? `review:${dimension}:${i + 1}` : `review:${dimension}`,
  others: groups.flatMap((g, n) => (g && n !== i ? [`- ${g.paths.join(', ')}`] : [])) })))

const groupText = p => p.paths ? [
  `The diff is split between reviewers. Review only your paths, in place of the paths in the scope's command: ${p.paths.map(x => JSON.stringify(x)).join(' ')}. When nothing in them concerns this dimension, return at once.`,
  `The other reviewers' paths:\n${p.others.join('\n')}`,
  `Contracts between the groups; check your side of each against the ranges of the other side, and any other call that crosses the groups:\n${(args.contracts ?? []).map(c => `- ${c}`).join('\n') || '- none named'}`,
].join('\n') : ''

const review = (p, label, extra = '') => slot(() => agent(
  [`Final ${p.dimension} review of the feature. Follow the ${SKILL[p.dimension]} skill.`, ctx, groupText(p), extra,
    'Return JSON only: `findings` (empty array if none) and `notReviewed`.'].filter(Boolean).join('\n'),
  { agentType: REVIEWER, model: 'opus', effort: 'high', label, phase: 'Review', schema: FINDINGS })).catch(() => null)

const WHOLE = ['the whole scope']
const reviewPart = async p => {
  const first = await review(p, p.label)
  if (!first) return { failed: true, findings: [], left: p.paths ?? WHOLE }
  if (!first.notReviewed.length) return { findings: first.findings, left: [] }
  const known = first.findings.map(f => `- ${f.file}: ${f.title}`).join('\n') || '- none'
  const next = await review(p, `${p.label}:rest`,
    `An earlier reviewer covered the rest. Review only:\n${first.notReviewed.map(x => `- ${x}`).join('\n')}\nIts findings, not to be repeated:\n${known}`)
  return { findings: [...first.findings, ...(next?.findings ?? [])], left: next ? next.notReviewed : first.notReviewed }
}

const results = (await pipeline(
  parts,
  reviewPart,
  async (r, p) => ({ ...r, dimension: p.dimension, findings: await parallel(r.findings.map(found => ({ ...found, dimension: p.dimension })).map(f => () =>
    SERIOUS.includes(f.severity)
      ? slot(() => agent(
          `Adversarially verify this finding. Try to refute it by reading the code, callers, guards and tests. confirmed = reachable failure; refuted = prevented; uncertain = cannot decide.\n${JSON.stringify(f)}\n${ctx}`,
          { agentType: REVIEWER, model: verifierModel(f), label: `verify:${f.file}`, phase: 'Verify', schema: VERDICT, effort: 'high' }))
          .catch(() => null)
          .then(v => ({ ...f, verdict: v ?? { status: 'uncertain', reason: 'verifier failed' } }))
      : Promise.resolve({ ...f, verdict: { status: 'unverified', reason: `${f.severity} severity: below the verification bar, not verified` } }))) })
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
