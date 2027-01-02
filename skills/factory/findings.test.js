import { describe, it } from 'node:test'
import assert from 'node:assert/strict'
import {
  normalizeFindingText,
  findingSignature,
  signaturesFromRound,
  signaturesMatch,
  detectRecurringFindings,
  recurringSummary,
} from './findings.js'

describe('normalizeFindingText', () => {
  it('lowercases, strips punctuation noise, and collapses space', () => {
    assert.equal(
      normalizeFindingText('  Missing   "auth" header!!  '),
      'missing auth header',
    )
  })

  it('treats curly quotes like straight ones', () => {
    assert.equal(normalizeFindingText("can’t parse"), "can't parse")
  })
})

describe('findingSignature', () => {
  it('keys a criterion by id, category, and defect head', () => {
    const a = findingSignature({
      kind: 'criterion',
      id: 'C2',
      category: 'logic error',
      evidence: 'returns null for empty input',
    })
    const b = findingSignature({
      id: 'C2',
      category: 'logic error',
      evidence: 'Returns null for empty input!!!',
    })
    assert.equal(a, b)
    assert.match(a, /^criterion:C2\|/)
  })

  it('keys free-form issues by category, where, and problem', () => {
    const sig = findingSignature({
      kind: 'issue',
      category: 'edge case',
      where: 'cli.js:40',
      problem: 'crashes on UTF-8 paths',
    })
    assert.match(sig, /^issue:edge case\|/)
  })

  it('honours an explicit reviewer same-finding mark', () => {
    assert.equal(
      findingSignature({ reviewerJudgedSame: 'same root cause as C1' }),
      findingSignature({ reviewerJudgedSame: 'Same root cause as C1.' }),
    )
  })
})

describe('signaturesFromRound', () => {
  it('ignores passes and minor issues', () => {
    const sigs = signaturesFromRound({
      criteria: [
        { id: 'C1', verdict: 'pass', evidence: 'ok' },
        { id: 'C2', verdict: 'fail', category: 'does not work', evidence: 'exit 1' },
        { id: 'C3', verdict: 'unverified', evidence: 'could not run' },
      ],
      issues: [
        { severity: 'minor', category: 'form', where: 'readme', problem: 'typo' },
        { severity: 'major', category: 'logic error', where: 'main', problem: 'off-by-one' },
      ],
    })
    assert.equal(sigs.length, 3)
    assert.ok(sigs.some(s => s.startsWith('criterion:C2|')))
    assert.ok(sigs.some(s => s.startsWith('criterion:C3|')))
    assert.ok(sigs.some(s => s.startsWith('issue:logic error|')))
  })
})

describe('signaturesMatch and detectRecurringFindings', () => {
  it('matches exact signatures', () => {
    const sig = findingSignature({ id: 'C1', category: 'edge case', evidence: 'nil pointer' })
    assert.equal(signaturesMatch(sig, sig), true)
  })

  it('matches the same criterion id when evidence wording drifts after a fix', () => {
    const before = findingSignature({ id: 'C4', category: 'logic error', evidence: 'wrong total for sample A' })
    const after = findingSignature({ id: 'C4', category: 'does not work', evidence: 'sample A still wrong after patch' })
    assert.equal(signaturesMatch(before, after), true)
  })

  it('does not match different criterion ids', () => {
    const a = findingSignature({ id: 'C1', evidence: 'missing file' })
    const b = findingSignature({ id: 'C2', evidence: 'missing file' })
    assert.equal(signaturesMatch(a, b), false)
  })

  it('detects a finding that returns after a fix', () => {
    const fixed = [
      findingSignature({ id: 'C1', category: 'logic error', evidence: 'off by one in sum' }),
      findingSignature({ kind: 'issue', category: 'edge case', where: 'parse', problem: 'empty string' }),
    ]
    const current = [
      findingSignature({ id: 'C1', category: 'logic error', evidence: 'sum still off by one on the same case' }),
      findingSignature({ id: 'C9', category: 'form', evidence: 'new typo' }),
    ]
    const hit = detectRecurringFindings(fixed, current)
    assert.equal(hit.length, 1)
    assert.ok(hit[0].startsWith('criterion:C1|'))
  })

  it('returns empty when nothing from the fix set returns', () => {
    const fixed = [findingSignature({ id: 'C1', evidence: 'old' })]
    const current = [findingSignature({ id: 'C2', evidence: 'new defect' })]
    assert.deepEqual(detectRecurringFindings(fixed, current), [])
  })

  it('returns empty when stop inputs are empty', () => {
    assert.deepEqual(detectRecurringFindings([], ['x']), [])
    assert.deepEqual(detectRecurringFindings(['x'], []), [])
  })
})

describe('recurringSummary', () => {
  it('explains the stop and lists options', () => {
    const s = recurringSummary({ recurred: ['criterion:C1|'], round: 2, maxRounds: 4, open: ['C1 fail'] })
    assert.equal(s.roundsUsed, 2)
    assert.equal(s.roundsRemaining, 2)
    assert.match(s.likelyCause, /structure/i)
    assert.ok(s.options.length >= 3)
    assert.deepEqual(s.whatRecurred, ['criterion:C1|'])
  })
})
