// Runs factory.js end to end with fake agents. Run with: node --test tests/*.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const src = readFileSync(new URL('../skills/factory/factory.js', import.meta.url), 'utf8').replace(/^export const meta =/m, 'const meta =')
const AsyncFunction = Object.getPrototypeOf(async () => {}).constructor
const script = new AsyncFunction('args', 'agent', 'parallel', 'phase', 'log', 'budget', src)

const requirements = [{ id: 'R1', text: 'Parses files' }]
const criteria = [
  { id: 'C1', requirement: 'R1', text: 'Handles empty input', kind: 'output', how: 'run it' },
  { id: 'C2', requirement: 'R1', text: 'Code is clear', kind: 'content', how: 'read it' },
]
const work = { summary: 'done', files: ['a.py'], assumptions: [], blockedOnUser: [], specProblems: [], clock: 0 }

// outputVerdicts[round - 1] and contentVerdicts[round - 1] are the verdicts of C1 and C2 in that round.
const run = async (job, { outputVerdicts = ['pass'], contentVerdicts = [], check = true } = {}) => {
  const labels = []
  const prompts = {}
  const logs = []
  const agent = async (prompt, { label }) => {
    labels.push(label)
    prompts[label] = prompt
    if (label.startsWith('spec')) return { requirements, criteria, assumptions: ['The parser lives in src/parser.py'], clock: 0 }
    if (label === 'check constitution') return {
      ok: true, status: 'ok', message: 'Constitution check passed.', citations: ['2.4'],
      missing_citations: [], unknown_citations: [], clock: 0,
    }
    if (label === 'check assumptions') return check ? {
      checks: [
        { assumption: 'The project uses pytest', status: 'confirmed', evidence: 'pyproject.toml', correction: '' },
        { assumption: 'The parser lives in src/parser.py', status: 'wrong', evidence: 'no such file', correction: 'it lives in lib/parse.py' },
        { assumption: 'Production data is UTF-8', status: 'unverifiable', evidence: 'no access', correction: '' },
      ],
      specChanges: [], clock: 0,
    } : null
    if (label === 'plan') return { specChanges: [], requirements, criteria, approach: 'simple', tasks: [{ title: 'Build', instructions: 'x', covers: ['C1', 'C2'], files: ['a.py'], wave: 1, hard: false }], acceptanceTests: ['tests/test_accept.py'], clock: 0 }
    if (label === 'lock acceptance tests') return { fileHashes: { 'tests/test_accept.py': 'abc123' }, missing: [], note: 'locked', clock: 0 }
    if (label.startsWith('verify acceptance lock')) return { ok: true, criteriaHashNow: 'x', mismatches: [], note: 'ok', clock: 0 }
    if (label.startsWith('prepare clean checkout')) return { summary: '/tmp/clean', files: ['/tmp/clean'], assumptions: [], blockedOnUser: [], specProblems: [], clock: 0 }
    if (label.startsWith('implement') || label.startsWith('fix')) return work
    const round = Number((label.match(/round (\d+)/) || [])[1])
    if (label.startsWith('validate output')) return { results: [{ id: 'C1', verdict: outputVerdicts[round - 1] || 'pass', evidence: 'ran it', category: 'none' }], issues: [], criterionFlags: [], clock: 0 }
    if (label.startsWith('validate content')) return { results: [{ id: 'C2', verdict: contentVerdicts[round - 1] || 'pass', evidence: 'read it', category: 'none' }], issues: [], criterionFlags: round === 1 ? [{ id: 'C2', flag: 'ambiguous', note: 'clear vs terse' }] : [], clock: 0 }
    if (label.startsWith('cross-validate')) return { harness: 'claude (fallback)', model: 'claude', fallback: true, results: [], issues: [], criterionFlags: [], clock: 0 }
    if (label.startsWith('breaker')) return { harness: 'claude (fallback)', model: 'claude', fallback: true, proven: [], discarded: [{ id: 'B0', reason: 'opinion' }], issues: [], clock: 0 }
    if (label === 'diagnose recurrence') return { specIsProblem: false, cause: 'The empty-input path is handled in two places', options: ['merge the two paths', 'accept'], clock: 0 }
    if (label === 'diagnose spec') return { specIsProblem: true, implicatedCriteria: ['C1'], diagnosis: 'C1 is untestable as written', options: ['clarify C1', 'accept partial'], clock: 0 }
    throw new Error(`unexpected agent ${label}`)
  }
  const parallel = fns => Promise.all(fns.map(f => f()))
  const result = await script({ goal: 'g', workdir: '/tmp/w', ...job }, agent, parallel, () => {}, m => logs.push(m), { total: 0 })
  return { result, labels, prompts, logs }
}

test('a finding that comes back after a fix stops the loop with rounds left', async () => {
  const { result, labels } = await run({ maxRounds: 6 }, { outputVerdicts: ['fail', 'pass', 'fail'], contentVerdicts: ['pass', 'fail', 'pass'] })
  assert.equal(result.status, 'recurring')
  assert.equal(result.history.length, 3)
  assert.equal(result.escalation.roundsUsed, 3)
  assert.equal(result.escalation.maxRounds, 6)
  assert.equal(result.escalation.recurred[0].fid, 'C1')
  assert.match(result.escalation.cause, /two places/)
  assert.ok(labels.includes('diagnose recurrence'))
  assert.ok(labels.includes('diagnose spec'))
  assert.ok(result.specDiagnosis)
  assert.ok(!labels.includes('validate output · round 4'))
})

test('stopOnRecurrence false keeps going and records the recurrence', async () => {
  const { result, labels } = await run({ maxRounds: 6, stopOnRecurrence: false }, { outputVerdicts: ['fail', 'pass', 'fail', 'pass'], contentVerdicts: ['pass', 'fail', 'pass', 'pass'] })
  assert.equal(result.status, 'passed')
  assert.equal(result.recurrences.length, 1)
  assert.equal(result.escalation, null)
  assert.ok(labels.includes('fix · round 3 (Opus)'))
})

test('the approval gate returns before anything is built', async () => {
  const { result, labels } = await run({ approveSpec: true })
  assert.equal(result.status, 'awaiting_approval')
  assert.equal(result.criteria.length, 2)
  assert.deepEqual(result.unverifiedAssumptions.map(c => c.status), ['wrong', 'unverifiable'])
  assert.ok(!labels.some(l => l.startsWith('implement')))
})

test('an approved relaunch keeps the spec frozen and reuses the approved check', async () => {
  const first = await run({ approveSpec: true })
  const { result, labels, prompts } = await run({ approveSpec: true, approved: true, assumptionCheck: first.result.assumptionCheck })
  assert.equal(result.status, 'passed')
  assert.ok(labels.includes('spec (approved)'))
  assert.ok(!labels.includes('check assumptions'))
  assert.match(prompts.plan, /approved the spec\. It is frozen/)
})

test('wrong assumptions are corrected in the brief every agent gets', async () => {
  const { result, prompts, logs } = await run({ assumptions: ['The project uses pytest'] })
  assert.equal(result.status, 'passed')
  assert.match(prompts['check assumptions'], /The project uses pytest/)
  assert.match(prompts['check assumptions'], /The parser lives in src\/parser\.py/)
  assert.match(prompts.plan, /\[wrong\] The parser lives in src\/parser\.py -> in fact: it lives in lib\/parse\.py/)
  assert.match(prompts['implement T1: Build'], /\[unverifiable\] Production data is UTF-8/)
  assert.ok(logs.some(l => /1 confirmed, 1 wrong, 1 unverifiable/.test(l)))
  assert.equal(result.assumptionCheck.length, 3)
})

test('the assumption check can be turned off', async () => {
  const { labels } = await run({ checkAssumptions: false })
  assert.ok(!labels.includes('check assumptions'))
})


test('locked acceptance tests appear in the implementer brief', async () => {
  const { prompts, result } = await run({})
  assert.match(prompts['implement T1: Build'], /LOCKED ACCEPTANCE TESTS/)
  assert.match(prompts['implement T1: Build'], /tests\/test_accept\.py/)
  assert.equal(result.criteriaLock.fileHashes['tests/test_accept.py'], 'abc123')
  assert.ok(result.criterionFlags.some(f => f.flag === 'ambiguous'))
})

test('tampered acceptance tests stop the loop before more fixes', async () => {
  const labels = []
  const agent = async (prompt, { label }) => {
    labels.push(label)
    if (label.startsWith('spec')) return { requirements, criteria, assumptions: [], clock: 0 }
    if (label === 'check constitution') return { ok: true, status: 'no_constitution', message: 'skipped', citations: [], missing_citations: [], unknown_citations: [], clock: 0 }
    if (label === 'plan') return { specChanges: [], requirements, criteria, approach: 'simple', tasks: [{ title: 'Build', instructions: 'x', covers: ['C1', 'C2'], files: ['a.py'], wave: 1, hard: false }], acceptanceTests: ['t.py'], clock: 0 }
    if (label === 'lock acceptance tests') return { fileHashes: { 't.py': '1' }, missing: [], note: '', clock: 0 }
    if (label.startsWith('verify acceptance lock')) return { ok: false, criteriaHashNow: 'x', mismatches: ['t.py digest changed'], note: 'tampered', clock: 0 }
    if (label.startsWith('implement') || label.startsWith('fix')) return work
    if (label === 'diagnose spec') return { specIsProblem: false, implicatedCriteria: [], diagnosis: 'tests were edited', options: ['restore lock'], clock: 0 }
    throw new Error(`unexpected ${label}`)
  }
  const result = await script({ goal: 'g', workdir: '/tmp/w', checkAssumptions: false, maxRounds: 3 }, agent, fns => Promise.all(fns.map(f => f())), () => {}, () => {}, { total: 0 })
  assert.equal(result.status, 'criteria_tampered')
  assert.ok(labels.includes('verify acceptance lock · round 1'))
  assert.ok(!labels.some(l => l.startsWith('validate output')))
  assert.ok(result.specDiagnosis)
})

test('user token budget stops with a clear budget verdict', async () => {
  let calls = 0
  const agent = async (prompt, { label }) => {
    if (label.startsWith('spec')) return { requirements, criteria, assumptions: [], clock: 0 }
    if (label === 'plan') return { specChanges: [], requirements, criteria, approach: 'simple', tasks: [{ title: 'Build', instructions: 'x', covers: ['C1', 'C2'], files: ['a.py'], wave: 1, hard: false }], acceptanceTests: [], clock: 0 }
    if (label === 'lock acceptance tests') return { fileHashes: {}, missing: [], note: '', clock: 0 }
    if (label.startsWith('implement') || label.startsWith('fix')) return work
    if (label.startsWith('prepare clean checkout')) return { summary: '/tmp/c', files: ['/tmp/c'], assumptions: [], blockedOnUser: [], specProblems: [], clock: 0 }
    if (label.startsWith('validate')) return { results: [{ id: 'C1', verdict: 'fail', evidence: 'x', category: 'none' }, { id: 'C2', verdict: 'fail', evidence: 'x', category: 'none' }].filter(r => prompt.includes(r.id) || true).slice(0, 1), issues: [], criterionFlags: [], clock: 0 }
    // content and output each need their criterion — simplify:
    if (label.startsWith('validate output')) return { results: [{ id: 'C1', verdict: 'fail', evidence: 'x', category: 'none' }], issues: [], criterionFlags: [], clock: 0 }
    if (label.startsWith('validate content')) return { results: [{ id: 'C2', verdict: 'fail', evidence: 'x', category: 'none' }], issues: [], criterionFlags: [], clock: 0 }
    if (label.startsWith('cross-validate')) return { harness: 'claude (fallback)', model: 'claude', fallback: true, results: [], issues: [], criterionFlags: [], clock: 0 }
    if (label.startsWith('breaker')) return { harness: 'claude (fallback)', model: 'claude', fallback: true, proven: [], discarded: [], issues: [], clock: 0 }
    if (label === 'diagnose spec') return { specIsProblem: false, implicatedCriteria: [], diagnosis: 'out of budget', options: ['raise budget'], clock: 0 }
    throw new Error(`unexpected ${label}`)
  }
  // remaining drops after first validation cycle
  let rem = 500000
  const budget = { total: 500000, remaining: () => rem }
  const wrap = async (...a) => {
    const r = await (async () => {
      const orig = agent
      return orig(...a)
    })()
    if (String(a[1].label).startsWith('validate content')) rem = 1000
    return r
  }
  // Simpler: budget already exhausted at start of round 2 via remaining
  rem = 500000
  const agent2 = async (prompt, { label }) => {
    if (label.startsWith('spec')) return { requirements, criteria, assumptions: [], clock: 0 }
    if (label === 'check constitution') return { ok: true, status: 'no_constitution', message: 'skipped', citations: [], missing_citations: [], unknown_citations: [], clock: 0 }
    if (label === 'plan') return { specChanges: [], requirements, criteria, approach: 's', tasks: [{ title: 'Build', instructions: 'x', covers: ['C1', 'C2'], files: ['a.py'], wave: 1, hard: false }], acceptanceTests: [], clock: 0 }
    if (label === 'lock acceptance tests') return { fileHashes: {}, missing: [], note: '', clock: 0 }
    if (label.startsWith('implement')) return work
    if (label.startsWith('prepare clean checkout')) { rem = 1000; return { summary: '/tmp/c', files: ['/tmp/c'], assumptions: [], blockedOnUser: [], specProblems: [], clock: 0 } }
    if (label.startsWith('validate output')) return { results: [{ id: 'C1', verdict: 'fail', evidence: 'x', category: 'none' }], issues: [], criterionFlags: [], clock: 0 }
    if (label.startsWith('validate content')) return { results: [{ id: 'C2', verdict: 'fail', evidence: 'x', category: 'none' }], issues: [], criterionFlags: [], clock: 0 }
    if (label.startsWith('cross-validate')) return { harness: 'claude (fallback)', model: 'claude', fallback: true, results: [], issues: [], criterionFlags: [], clock: 0 }
    if (label.startsWith('breaker')) return { harness: 'claude (fallback)', model: 'claude', fallback: true, proven: [], discarded: [], issues: [], clock: 0 }
    if (label.startsWith('fix')) return work
    if (label === 'diagnose spec') return { specIsProblem: false, implicatedCriteria: [], diagnosis: 'budget', options: ['raise --budget'], clock: 0 }
    throw new Error(`unexpected ${label}`)
  }
  const result = await script({ goal: 'g', workdir: '/tmp/w', checkAssumptions: false, maxRounds: 4, budget: 400000 }, agent2, fns => Promise.all(fns.map(f => f())), () => {}, () => {}, budget)
  assert.equal(result.status, 'budget')
  assert.deepEqual(result.budget, { tokens: 400000 })
  assert.ok(result.specDiagnosis)
})

test('clean-checkout path is used for the usage validator', async () => {
  const { prompts, labels } = await run({})
  assert.ok(labels.includes('prepare clean checkout · round 1'))
  assert.match(prompts['validate output · round 1'], /CLEAN CHECKOUT/)
  assert.match(prompts['validate output · round 1'], /\/tmp\/clean/)
})

test('constitution_violation stops before the plan when the check fails', async () => {
  const labels = []
  const agent = async (prompt, { label }) => {
    labels.push(label)
    if (label.startsWith('spec')) return { requirements, criteria, assumptions: [], clock: 0 }
    if (label === 'check constitution') return {
      ok: false, status: 'constitution_violation', message: 'missing citations',
      citations: [], missing_citations: ['(none cited)'], unknown_citations: [], clock: 0,
    }
    throw new Error(`unexpected ${label}`)
  }
  const result = await script({ goal: 'g', workdir: '/tmp/w', checkAssumptions: false }, agent, fns => Promise.all(fns.map(f => f())), () => {}, () => {}, { total: 0 })
  assert.equal(result.status, 'constitution_violation')
  assert.ok(!labels.includes('plan'))
  assert.ok(result.constitutionCheck)
})

test('max_rounds triggers spec-first diagnosis', async () => {
  const { result, labels } = await run({ maxRounds: 1 }, { outputVerdicts: ['fail'], contentVerdicts: ['fail'] })
  assert.equal(result.status, 'max_rounds')
  assert.ok(labels.includes('diagnose spec'))
  assert.equal(result.specDiagnosis.specIsProblem, true)
})
