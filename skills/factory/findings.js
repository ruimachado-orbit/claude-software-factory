/**
 * Recurring-finding helpers for the factory validate/fix loop.
 * A finding that was reported, then addressed by a fix agent, then returns
 * with the same criterion / material signature is treated as a structural signal.
 *
 * factory.js embeds the same helpers (Workflow scripts cannot import modules).
 * Keep both copies aligned when changing the algorithm.
 */

export function normalizeFindingText(text) {
  return String(text || '')
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/['’`]/g, "'")
    .replace(/[^\p{L}\p{N}\s'./:_+-]+/gu, ' ')
    .replace(/\s+/g, ' ')
    .replace(/[.]+$/g, '')
    .trim()
    .slice(0, 180)
}

/**
 * Build a stable signature for a validation finding.
 * Criteria use id + category + a normalized defect head; free-form issues use
 * category + where + problem. Callers may pass reviewerJudgedSame to force a match key.
 */
export function findingSignature(finding) {
  if (!finding || typeof finding !== 'object') return ''
  if (finding.reviewerJudgedSame) {
    return `judge:${normalizeFindingText(finding.reviewerJudgedSame)}`
  }
  const category = normalizeFindingText(finding.category || '')
  if (finding.id || finding.kind === 'criterion') {
    const id = String(finding.id || '').trim() || 'unknown'
    const head = normalizeFindingText(finding.problem || finding.evidence || finding.text || '')
    // Criterion id is the primary key; category and a short head catch materially same defects.
    return `criterion:${id}|${category}|${head.slice(0, 80)}`
  }
  const where = normalizeFindingText(finding.where || '')
  const problem = normalizeFindingText(finding.problem || '')
  return `issue:${category}|${where.slice(0, 60)}|${problem.slice(0, 100)}`
}

/**
 * Collect signatures from a round's open defects (failed/unverified criteria + serious issues).
 */
export function signaturesFromRound({ criteria = [], issues = [] } = {}) {
  const out = []
  for (const c of criteria) {
    if (!c || c.verdict === 'pass') continue
    out.push(findingSignature({
      kind: 'criterion',
      id: c.id,
      category: c.category,
      problem: c.evidence || c.text,
      text: c.text,
    }))
  }
  for (const i of issues) {
    if (!i || i.severity === 'minor') continue
    out.push(findingSignature({
      kind: 'issue',
      category: i.category,
      where: i.where,
      problem: i.problem,
    }))
  }
  return [...new Set(out.filter(Boolean))]
}

/**
 * Soft match: same criterion id after a fix counts even when evidence wording drifts,
 * as long as the earlier signature was also a failure of that criterion.
 */
export function signaturesMatch(a, b) {
  if (!a || !b) return false
  if (a === b) return true
  const ca = a.match(/^criterion:([^|]+)\|/)
  const cb = b.match(/^criterion:([^|]+)\|/)
  if (ca && cb && ca[1] === cb[1]) return true
  return false
}

/**
 * Given signatures that a fix round was asked to address, and the signatures
 * seen on the next validation, return those that recurred.
 */
export function detectRecurringFindings(fixedSignatures, currentSignatures) {
  const fixed = [...(fixedSignatures || [])].filter(Boolean)
  const current = [...(currentSignatures || [])].filter(Boolean)
  if (!fixed.length || !current.length) return []
  const hit = []
  for (const cur of current) {
    if (fixed.some(prev => signaturesMatch(prev, cur))) hit.push(cur)
  }
  return [...new Set(hit)]
}

/**
 * Summarise a recurring stop for the main agent / user.
 */
export function recurringSummary({ recurred, round, maxRounds, open = [] } = {}) {
  return {
    whatRecurred: recurred || [],
    roundsUsed: round || 0,
    roundsRemaining: Math.max(0, (maxRounds || 0) - (round || 0)),
    likelyCause: 'The same finding returned after a fix, which usually means the structure or approach is wrong; another local patch is unlikely to settle it.',
    options: [
      'Change the approach or architecture, then relaunch with feedback naming the structural change.',
      'Correct or drop a wrong criterion if the finding shows the acceptance bar itself is the problem.',
      'Supply a missing fact, API, or decision the fix could not invent, then relaunch.',
      'Accept a partial result and finish the rest by hand.',
    ],
    openIssues: open,
  }
}
