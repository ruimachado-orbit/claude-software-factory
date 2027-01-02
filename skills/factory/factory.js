export const meta = {
  name: 'factory',
  description: 'Spec, plan, implementation and validation in a loop, until every spec criterion passes',
  phases: [
    { title: 'Spec', detail: 'Opus writes requirements and acceptance criteria (imports .specify/ / .factory constitution when present)', model: 'opus' },
    { title: 'Plan', detail: 'Opus checks assumptions and constitution citations, challenges the spec, freezes it, locks acceptance tests, and splits the work', model: 'opus' },
    { title: 'Implement', detail: 'Sonnet carries out the tasks; locked acceptance tests are read-only', model: 'sonnet' },
    { title: 'Validate', detail: 'Parallel: content review, clean-checkout usage, cross-model review, breaker (adversarial proofs), optional mutation' },
    { title: 'Fix', detail: 'Sonnet fixes, Opus escalates; recurring findings, budget, or a bad spec stop the loop' },
    { title: 'Ship', detail: 'Opt-in --ship: PR, CI, merge, deploy, smoke; rollback on failure (never without the flag)' },
  ],
}

const job = typeof args === 'string' ? JSON.parse(args) : args
if (!job || !job.goal || !job.workdir) throw new Error('args needs at least goal and workdir')

const MAX_ROUNDS = Math.max(1, Number(job.maxRounds) || 4)
const MAX_TASKS = 4
const SPEC = job.specPath || `${job.workdir}/specs/spec.md`
const PLAN_FILE = SPEC.replace(/[^/]*$/, 'plan.md')
const SPEC_DIR = SPEC.replace(/[^/]*$/, '').replace(/\/$/, '')
const QUALITY = `${SPEC_DIR}/quality.json`
const MUTATE = job.mutate || ''
// Safeguards. A recurring finding stops the loop unless stopOnRecurrence is false.
// approveSpec pauses before implementation until the main agent relaunches with approved: true.
const STOP_ON_RECURRENCE = job.stopOnRecurrence !== false
const APPROVE_SPEC = !!job.approveSpec && !job.approved
const CHECK_ASSUMPTIONS = job.checkAssumptions !== false
// Breaker is on by default; --no-breaker / breaker:false disables it.
const ENABLE_BREAKER = job.breaker !== false && !job.noBreaker
const BREAKER_ROUNDS = Math.max(1, Number(job.breakerRounds) || 1)
const BREAKER_BUDGET = job.breakerBudget || null
const WANT_SHIP = !!job.ship
const SHIP_DRY_RUN = !!job.shipDryRun || !!job.dryRun

// --budget <N> or --budget $<dollars>: stop gracefully before the next round when the limit is reached.
const parseUserBudget = (raw) => {
  if (raw == null || raw === '') return null
  const s = String(raw).trim()
  if (!s) return null
  if (s[0] === '$') {
    const usd = Number(s.slice(1).replace(/,/g, ''))
    return Number.isFinite(usd) && usd > 0 ? { usd } : null
  }
  if (/^usd\s*/i.test(s)) {
    const usd = Number(s.replace(/^usd\s*/i, '').replace(/,/g, ''))
    return Number.isFinite(usd) && usd > 0 ? { usd } : null
  }
  const tokens = Number(String(s).replace(/_/g, '').replace(/,/g, ''))
  return Number.isFinite(tokens) && tokens > 0 ? { tokens } : null
}
const USER_BUDGET = parseUserBudget(job.budget ?? job.tokenBudget ?? job.maxCost)
const list = xs => (xs && xs.length ? xs.map(x => `- ${x}`).join('\n') : '- none')
const str = { type: 'string' }
const strs = { type: 'array', items: str }
const obj = (properties, required = Object.keys(properties)) => ({ type: 'object', properties, required })

const clock = { type: 'integer', description: 'output of `date +%s`, run as your very last command' }

const verifiedSection = (checks) => checks && checks.length ? `
ASSUMPTIONS ABOUT THE EXISTING PROJECT, CHECKED AGAINST THE CODE (trust these over anything above that contradicts them)
${list(checks.map(c => `[${c.status}] ${c.assumption}${c.status === 'wrong' && c.correction ? ` -> in fact: ${c.correction}` : ''}${c.status === 'unverifiable' ? ' (could not be checked; do not rely on it without checking)' : ''}`))}
` : ''

let BRIEF = `GOAL
${job.goal}

THE USER'S OWN WORDS
${job.request || 'not supplied'}

SPEC (the source of truth for this job)
${SPEC}

WORKING DIRECTORY
${job.workdir}

CONTEXT
${job.context || 'none'}

CONSTRAINTS
${list(job.constraints)}
${job.assumptions && job.assumptions.length ? `
ASSUMPTIONS OF THE MAIN AGENT
${list(job.assumptions)}
` : ''}
PROJECT DECISION FILES (read them before assuming anything; if one does not exist, say so and carry on)
- ${job.workdir}/specs/design-principles.md: tradeoffs, defaults, things that must never happen
- ${job.workdir}/specs/project-goals.md: priorities and how each one is measured
- ${job.workdir}/specs/empirical-research.md: how an idea is tested before it is built
${job.workdir}/specs/memory.md holds facts and traps of this project, not decisions.
SPEC-KIT (optional): if ${job.workdir}/.specify/ exists (spec.md, plan.md, constitution.md or memory/constitution.md), treat those as the project's starting spec, plan and standing principles. There is no required installer: only read the files when they are present.${job.specify ? '\nSPEC-KIT CONTENT ALREADY READ BY THE MAIN AGENT\n' + job.specify + '\n' : ''}
CONSTITUTION: if ${job.workdir}/.factory/constitution.md exists (or was imported from .specify/), it is human-owned standing law. Cite articles (e.g. Article 2.1) in every spec. The factory never edits the constitution file.${job.constitution ? '\nCONSTITUTION SUMMARY\n' + job.constitution + '\n' : ''}
${job.decisions ? '\nDECISIONS ALREADY READ BY THE MAIN AGENT\n' + job.decisions + '\n' : ''}
LANGUAGE OF THE DELIVERABLE
${job.language || 'the language of the goal'}
${job.feedback && job.feedback.length ? `
FEEDBACK ON THE PREVIOUS RUN (work already exists in the working directory; address these gaps, do not start over)
${list(job.feedback)}
` : ''}${job.lessons && job.lessons.length ? `
LESSONS FROM EARLIER JOBS (apply one only where it really fits; the user's request and the spec come first)
${list(job.lessons.map(l => `[${l.id}] ${l.when}: ${l.rule}`))}
` : ''}${job.codegraph ? `
FINDING YOUR WAY IN THE CODE
Before opening files, run \`python3 "${job.codegraph}" "${job.workdir}" overview\`, then \`focus <file>\` for what a file defines, imports and is used by, or \`find <name>\` for a definition. Open only the files your task needs, and check the dependents of anything you change.
` : ''}
RULES
- Nobody can answer questions. Take the most sensible reading and report it as an assumption.
- Work only inside the working directory, using a system temp directory for scratch files.
- Respect the project constitution; cite articles; never amend .factory/constitution.md.
- Do not commit, push, deploy, publish, send messages or delete anything you did not create, unless the goal explicitly asks for it.
- Never invent facts, figures, sources or results. State what you could not establish.`

const CRITERIA_SCHEMA = {
  type: 'array', minItems: 1,
  items: obj({
    id: { type: 'string', description: 'C1, C2, ...' },
    requirement: { type: 'string', description: 'id of the requirement it proves: R1, R2, ...' },
    text: { type: 'string', description: 'observable condition that is clearly true or false' },
    kind: { type: 'string', enum: ['content', 'output'] },
    how: { type: 'string', description: 'how to check it: the command, or what to open and look for' },
  }),
}
const REQUIREMENTS = { type: 'array', minItems: 1, items: obj({ id: { type: 'string', description: 'R1, R2, ...' }, text: str }) }

const SPEC_OUT = obj({ requirements: REQUIREMENTS, criteria: CRITERIA_SCHEMA, assumptions: strs, clock })

const PLAN = obj({
  specChanges: { type: 'array', items: str, description: 'corrections you made to the spec; empty if it was sound' },
  requirements: REQUIREMENTS,
  criteria: CRITERIA_SCHEMA,
  approach: str,
  tasks: {
    type: 'array', minItems: 1, maxItems: MAX_TASKS,
    items: obj({
      title: { type: 'string', description: 'at most 6 words' },
      instructions: str,
      covers: { type: 'array', items: str, description: 'ids of the criteria this task must satisfy' },
      files: { type: 'array', items: str, description: 'files this task alone may write' },
      wave: { type: 'integer', minimum: 1, description: 'tasks in one wave run in parallel; later waves see earlier results' },
      hard: { type: 'boolean', description: 'true only when the task needs deep reasoning during implementation' },
    }),
  },
  acceptanceTests: {
    type: 'array', items: str,
    description: 'paths (relative to workdir) of acceptance/criteria test files written or designated at plan time; these are locked read-only for implementers',
  },
  clock,
})

const WORK = obj({
  summary: str,
  files: strs,
  assumptions: strs,
  blockedOnUser: { type: 'array', items: str, description: 'only what the user alone can supply, such as a credential; otherwise empty' },
  specProblems: { type: 'array', items: str, description: 'a requirement or criterion that is contradictory, impossible or wrong, and why; otherwise empty' },
  clock,
})

const CATEGORY = {
  type: 'string', enum: ['none', 'missing requirement', 'logic error', 'edge case', 'does not work', 'unsupported fact', 'inconsistency', 'form', 'nenhuma', 'requisito em falta', 'erro de lógica', 'caso limite', 'não funciona', 'facto sem suporte', 'incoerência', 'forma'],
  description: 'kind of defect; none only when the verdict is pass or unverified',
}

const VERDICT = obj({
  results: {
    type: 'array',
    items: obj({
      id: str,
      verdict: { type: 'string', enum: ['pass', 'fail', 'unverified'] },
      evidence: { type: 'string', description: 'command and its result, or file and passage' },
      category: CATEGORY,
    }),
  },
  issues: {
    type: 'array', description: 'defects not covered by a failed criterion',
    items: obj({
      severity: { type: 'string', enum: ['blocker', 'major', 'minor'] },
      category: CATEGORY,
      where: str, problem: str, fix: str,
      recurs: { type: 'string', description: 'id of a finding listed as fixed in an earlier round when this is materially the same defect back again; otherwise omit' },
    }, ['severity', 'category', 'where', 'problem', 'fix']),
  },
  criterionFlags: {
    type: 'array',
    description: 'criteria that are ambiguous or untestable as written; empty when every criterion is clear and checkable',
    items: obj({
      id: str,
      flag: { type: 'string', enum: ['ambiguous', 'untestable'] },
      note: str,
    }),
  },
  clock,
})

// ---------- Recurring findings ----------
// A finding that was reported, went away after a fix, and then comes back means the structure is
// probably wrong: another local patch is unlikely to settle it. Kept free of agent calls so that
// the tests in tests/ can load this block on its own.
// recurrence:begin
const STOPWORDS = new Set('the and for with that this from are was were not but has have had its into when then than any all can could should would does did only also still there their which what where while after before been being about over under same more most less very just like such other them they these those some will shall may might must your our'.split(' '))
const normalizeText = (s) => String(s || '').toLowerCase()
  .replace(/\(cross review\)/g, ' ')
  .replace(/\b(?:lines?|l)\s*\d+(?:\s*-\s*\d+)?\b/g, ' ')
  .replace(/:\d+(?::\d+)?\b/g, ' ')
  .replace(/[^\p{L}\p{N}_./-]+/gu, ' ')
  .replace(/\s+/g, ' ').trim()
const findingWords = (s) => new Set(normalizeText(s).split(' ').filter(w => w.length > 2 && !STOPWORDS.has(w) && !/^\d+$/.test(w)))
const overlap = (a, b) => {
  const x = findingWords(a), y = findingWords(b)
  if (!x.size || !y.size) return 0
  let n = 0
  for (const w of x) if (y.has(w)) n++
  return n / Math.min(x.size, y.size)
}
const place = (where) => normalizeText(where).split(' ').filter(Boolean).sort().join(' ')
// Criteria match by id. Issues match when they are at the same place and say materially the same thing.
const sameFinding = (a, b) => {
  if (a.kind !== b.kind) return false
  if (a.kind === 'criterion') return a.id === b.id
  const pa = place(a.where), pb = place(b.where)
  const samePlace = pa === pb || (pa && pb && overlap(a.where, b.where) >= 0.8)
  return !!samePlace && overlap(a.problem, b.problem) >= 0.5
}
const newLedger = () => ({ entries: [], next: 1 })
// current: findings of this round, each { kind: 'criterion', id, text } or { kind: 'issue', where, problem, recurs? }.
// passed: ids of criteria that passed this round. complete: every validator reported this round.
// A criterion counts as fixed only when it passed; an issue only when it is absent from a complete round.
// Returns the findings of this round that had been fixed earlier and came back.
const trackFindings = (ledger, round, current, { passed = [], complete = true } = {}) => {
  const recurred = []
  const seen = new Set()
  for (const f of current) {
    const e = (f.recurs && ledger.entries.find(x => x.fid === f.recurs && x.kind === f.kind && !seen.has(x)))
      || ledger.entries.find(x => !seen.has(x) && sameFinding(x, f))
    if (!e) {
      const fresh = { ...f, fid: f.kind === 'criterion' ? f.id : `F${ledger.next++}`, firstRound: round, rounds: [round], fixedIn: [], fixedAt: null }
      delete fresh.recurs
      ledger.entries.push(fresh)
      seen.add(fresh)
      continue
    }
    seen.add(e)
    if (e.fixedAt) recurred.push({ fid: e.fid, kind: e.kind, id: e.id, firstRound: e.firstRound, fixedIn: e.fixedAt, recurredIn: round, before: e.kind === 'criterion' ? e.text : `${e.where}: ${e.problem}`, now: f.kind === 'criterion' ? (f.text || e.text) : `${f.where}: ${f.problem}` })
    e.rounds.push(round)
    e.fixedAt = null
    if (f.kind === 'issue') { e.where = f.where; e.problem = f.problem }
  }
  const ok = new Set(passed)
  for (const e of ledger.entries) {
    if (seen.has(e) || e.fixedAt) continue
    if (e.kind === 'criterion' ? ok.has(e.id) : complete) { e.fixedAt = round; e.fixedIn.push(round) }
  }
  return recurred
}
const fixedFindings = (ledger) => ledger.entries.filter(e => e.fixedAt).map(e => `${e.fid}: ${e.kind === 'criterion' ? `criterion ${e.id} failed in round ${e.firstRound}` : `${e.where}: ${e.problem}`} (fixed in round ${e.fixedAt})`)
// recurrence:end

// Pure-JS digest for locking criteria / acceptance-test manifests (no Node crypto in the Workflow sandbox).
const fnv1a = (s) => {
  let h = 0x811c9dc5
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return (h >>> 0).toString(16).padStart(8, '0')
}
const stableCriteria = (cs) => (cs || []).map(c => ({
  id: c.id, requirement: c.requirement, text: c.text, kind: c.kind, how: c.how,
})).sort((a, b) => String(a.id).localeCompare(String(b.id)))
const criteriaDigest = (cs) => fnv1a(JSON.stringify(stableCriteria(cs)))

const outOfBudget = () => {
  // Workflow token budget (always leave a small reserve for the final return).
  if (budget.total && budget.remaining() < 60000) return true
  if (USER_BUDGET?.tokens && budget.total) {
    const spent = budget.total - budget.remaining()
    if (spent >= USER_BUDGET.tokens - 60000) return true
  }
  // Optional USD budget when the host exposes budget.cost / budget.spentUsd.
  const spentUsd = typeof budget.spentUsd === 'function' ? budget.spentUsd()
    : (budget.cost != null ? Number(budget.cost) : null)
  if (USER_BUDGET?.usd && spentUsd != null && Number.isFinite(spentUsd) && spentUsd >= USER_BUDGET.usd) return true
  return false
}
const assumptions = []
const history = []
let changes = []
let blocked = []
let specProblems = []

// One entry per agent. ok: true, false, or null when its work could not be judged.
const agents = []
const track = (label, role, model, result) => {
  const a = { label, role, model, ok: result ? true : false, covers: [] }
  agents.push(a)
  return a
}

// Scripts have no clock, so the agents report theirs.
let latest = 0
let specAt = 0
const tick = (r) => {
  const c = r && r.clock
  if (c && (!job.startedAt || (c >= job.startedAt - 5 && c < job.startedAt + 604800))) latest = Math.max(latest, c)
}
const since = (from) => {
  if (!from || !latest || latest < from) return ''
  const s = latest - from
  return s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m${String(s % 60).padStart(2, '0')}s` : `${Math.floor(s / 3600)}h${String(Math.floor(s % 3600 / 60)).padStart(2, '0')}m`
}
const short = (t, n = 90) => (t.length > n ? `${t.slice(0, n - 1)}…` : t)
const scoreboard = () => {
  const judged = agents.filter(a => a.ok !== null)
  const good = judged.filter(a => a.ok).length
  const lead = since(specAt)
  log(`Agents succeeded: ${good}/${judged.length} (${Math.round(100 * good / Math.max(1, judged.length))}%)${lead ? ` · lead time since the spec: ${lead}` : ''}`)
}

const absorb = (w) => {
  tick(w)
  if (!w) return
  specProblems.push(...w.specProblems)
  assumptions.push(...w.assumptions)
  blocked.push(...w.blockedOnUser)
  changes.push(`${w.summary} [${w.files.join(', ')}]`)
}

// ---------- Spec ----------
phase('Spec')
const spec = job.approved ? await agent(`The user has read and approved the specification at ${SPEC}. It is frozen: do not change it or any other file. Read it and return its requirements, acceptance criteria and assumptions exactly as they stand in the file.

${BRIEF}`,
  { label: 'spec (approved)', phase: 'Spec', model: 'sonnet', schema: SPEC_OUT })
  : await agent(`You write the specification for this job. ${job.feedback && job.feedback.length ? 'A spec already exists at the path below. Amend it to cover the feedback and record each change under Changelog; keep existing ids stable.' : 'If a spec already exists at the path below, treat it as the user\'s decision: complete it, do not replace it.'} Inspect the working directory first. The spec is the only file you write.
If ${job.workdir}/.specify/ exists, read its spec.md, plan.md and constitution (constitution.md or memory/constitution.md) first: use them as the starting point and standing project principles (fold the constitution into design constraints). Do not require any spec-kit tooling—only the files.
If ${job.workdir}/.factory/constitution.md exists, read it and cite the articles the spec respects (e.g. Article 2.1) under Assumptions or Requirements. Never edit the constitution file.

${BRIEF}

CRITERIA ALREADY GIVEN (keep every one, reworded only to make it checkable)
${list(job.criteria)}

COMMANDS THAT MUST SUCCEED (cover each with an output criterion)
${list(job.checks)}

Write ${SPEC} in ${job.language ? `the language described as "${job.language}"` : "the language of the user's words"}, short enough to be read in a few minutes, with these sections:
1. Problem and user: who needs this and what they will do with it.
2. Scenarios: the main ones, plus the awkward ones that matter, as given / when / then.
3. Requirements R1, R2, ...: what must be true, not how to build it.
4. Acceptance criteria C1, C2, ...: each names the requirement it proves, its kind and how to check it. Together they mean "the person who asked would accept this". Usually 4 to 10, and every requirement has at least one.
   - content: is it correct, complete, faithful to the goal, supported by its sources, well made. Judged by reading.
   - output: does the final artifact work as delivered. Judged by running, building, rendering or opening it.
   Include at least one of each kind.
5. Out of scope.
6. Assumptions (include constitution article citations when a constitution exists).
7. Changelog.

Do not add requirements nobody asked for. Return the same requirements and criteria you wrote in the file.`,
  { label: 'spec', phase: 'Spec', model: 'opus', effort: 'high', schema: SPEC_OUT })
track('spec', 'Spec', 'opus', spec)
if (!spec) return { status: 'error', reason: 'the spec writer did not return a spec', workdir: job.workdir, specPath: SPEC, agents, history }
tick(spec)
specAt = latest
assumptions.push(...spec.assumptions)
log(`Spec written: ${spec.requirements.length} requirements, ${spec.criteria.length} criteria · ${SPEC}`)

// Machine check: specs must cite constitution articles when a constitution exists.
{
  const CONST_CHECK = obj({
    ok: { type: 'boolean' },
    status: str,
    message: str,
    citations: strs,
    missing_citations: strs,
    unknown_citations: strs,
    clock,
  })
  const checker = await agent(`Check the written spec against the project constitution using the local helper (stdlib only).

Working directory: ${job.workdir}
Spec path: ${SPEC}

1. Run: python3 "${job.constitutionHelper || ''}" --workdir "${job.workdir}" check --text "${SPEC}"
   If constitutionHelper is empty, look for constitution.py next to factory.js / in the skill directory, or skip with ok=true and status no_constitution when the file is missing.
2. If the command prints JSON with ok=false or status constitution_violation, return that result (ok=false).
3. Do not edit the constitution. You may only report.

Return the check fields. If no constitution exists, ok=true and status=no_constitution.`,
    { label: 'check constitution', phase: 'Spec', model: 'sonnet', schema: CONST_CHECK })
  if (checker) {
    track('check constitution', 'Spec', 'sonnet', checker)
    tick(checker)
    if (checker.status === 'constitution_violation' || checker.ok === false) {
      log(`Constitution violation: ${checker.message || 'spec failed the constitution check'}`)
      return {
        status: 'constitution_violation',
        reason: checker.message || 'spec failed the constitution check',
        constitutionCheck: checker,
        specPath: SPEC,
        workdir: job.workdir,
        agents,
        history,
        requirements: spec.requirements,
        criteria: spec.criteria,
      }
    }
    log(`Constitution: ${checker.status || 'ok'}${checker.citations?.length ? ` · cited ${checker.citations.join(', ')}` : ''}`)
  }
}

// ---------- Plan ----------
phase('Plan')

// A confident plan built on a wrong belief about the existing code passes the mistake to every later step,
// so the assumptions are checked against the code before the planner freezes the spec.
const ASSUMPTION_CHECK = obj({
  checks: {
    type: 'array',
    items: obj({
      assumption: { type: 'string', description: 'the assumption, as given' },
      status: { type: 'string', enum: ['confirmed', 'wrong', 'unverifiable'] },
      evidence: { type: 'string', description: 'file and passage, or command and result; for unverifiable, why it cannot be checked' },
      correction: { type: 'string', description: 'for wrong: what is actually true; otherwise empty' },
    }),
  },
  specChanges: { type: 'array', items: str, description: 'corrections made to the spec because an assumption was wrong; empty if none' },
  clock,
})
let assumptionCheck = Array.isArray(job.assumptionCheck) ? job.assumptionCheck : []
let assumptionSpecChanges = []
const toCheck = [...new Set([...(job.assumptions || []), ...spec.assumptions])]
if (job.approved && assumptionCheck.length) {
  log(`Assumptions: using the check the user approved (${assumptionCheck.length})`)
} else if (CHECK_ASSUMPTIONS && toCheck.length) {
  const checked = await agent(`You check assumptions against the actual project before the work is planned. Plans inherit these assumptions, so a wrong one poisons every later step.

${BRIEF}

ASSUMPTIONS TO CHECK
${list(toCheck)}

1. Keep only the assumptions that make a claim about the existing project: its code, files, data, configuration, dependencies, commands or environment. Leave out choices about what the user meant; those are decisions, not facts.
2. For each one you keep, look at the real thing: open the relevant files, search the code, run a harmless read-only command. Mark it:
   - confirmed: you saw evidence that it is true;
   - wrong: you saw evidence that it is false; say what is actually true in correction;
   - unverifiable: it cannot be checked from here (for example it depends on a production system or on the user); say why.
   Reading the assumption back is not evidence. Cite the file and passage, or the command and its output.
3. If a wrong assumption changes a requirement, criterion or scenario in ${SPEC}, correct the spec and note each change under Changelog. Change nothing else; write no other file.`,
    { label: 'check assumptions', phase: 'Plan', model: 'opus', effort: 'medium', schema: ASSUMPTION_CHECK })
  track('check assumptions', 'Plan', 'opus', checked)
  tick(checked)
  if (checked) { assumptionCheck = checked.checks; assumptionSpecChanges = checked.specChanges }
  else log('Assumptions: the checker did not report; the plan goes ahead on unchecked assumptions')
}
if (assumptionCheck.length) {
  const count = s => assumptionCheck.filter(c => c.status === s).length
  log(`Assumptions checked against the code: ${count('confirmed')} confirmed, ${count('wrong')} wrong, ${count('unverifiable')} unverifiable`)
  assumptionCheck.filter(c => c.status !== 'confirmed').forEach(c => log(`${c.status === 'wrong' ? '✗' : '?'} assumption: ${short(c.assumption)}${c.status === 'wrong' && c.correction ? ` -> ${short(c.correction, 60)}` : ''}`))
  BRIEF += verifiedSection(assumptionCheck)
}
if (assumptionSpecChanges.length) log(`Spec corrected after the assumption check: ${assumptionSpecChanges.map(x => short(x)).join(' | ')}`)

const plan = await agent(`You did not write the spec. First challenge it, then plan the work for a small team of implementers.

${BRIEF}
${job.approved ? `
1. The user has read and approved the spec. It is frozen: do not edit it. If you find a requirement or criterion that is contradictory or impossible, do not change it; list it in specChanges starting with "NOT APPLIED:" and plan the rest.
   A plan may already exist at ${PLAN_FILE}, made for this spec before the approval. Keep what still fits.` : `
1. Read the spec and compare it with the user's own words and the goal. Look for a requirement that is missing, invented, contradictory or impossible, and for a criterion that cannot be checked or would pass on bad work. Correct the spec file directly and note each correction under Changelog. If it is sound, leave it alone. From here on the spec is frozen.${assumptionSpecChanges.length ? `\n   The assumption check already corrected the spec: ${assumptionSpecChanges.join('; ')}` : ''}`}
2. Return the final requirements and criteria exactly as they stand in the file.
3. Plan the fewest tasks that do the job, at most ${MAX_TASKS}. One task is right for most small jobs. Split only when parts are truly independent or need an order. Tasks in the same wave must not write the same file. Every criterion is covered by at least one task.
   Each implementer sees only the brief, the spec, your approach and its own task, so put design decisions and shared interfaces in the instructions.
4. Write ${PLAN_FILE}: the approach, the tasks, and a table tracing requirement to criterion to task.
5. Acceptance tests that lock the criteria for builders: where a criterion can be checked by a test, script or fixture, write (or point to) those files under the working directory and list every such path in acceptanceTests. Prefer small, deterministic checks. These files become read-only for implementers after the freeze. If a criterion is judged only by reading, it needs no file.

Write no other product files. The spec writer returned these criteria:
${spec.criteria.map(c => `${c.id} (${c.requirement}) [${c.kind}] ${c.text} (check: ${c.how})`).join('\n')}`,
  { label: 'plan', phase: 'Plan', model: 'opus', effort: 'high', schema: PLAN })
track('plan', 'Plan', 'opus', plan)
if (!plan) return { status: 'error', reason: 'the planner did not return a plan', workdir: job.workdir, specPath: SPEC, agents, history }
tick(plan)

const ids = new Set()
plan.criteria.forEach((c, i) => { if (ids.has(c.id)) c.id = `C${i + 1}x`; ids.add(c.id) })
plan.tasks.forEach(t => { t.covers = t.covers.filter(id => ids.has(id)) })
const uncovered = plan.criteria.filter(c => !plan.tasks.some(t => t.covers.includes(c.id))).map(c => c.id)
if (uncovered.length) {
  const last = plan.tasks.reduce((a, b) => (b.wave >= a.wave ? b : a))
  last.covers.push(...uncovered)
  log(`Criteria with no task in the plan, assigned to "${last.title}": ${uncovered.join(', ')}`)
}
if (plan.specChanges.length) log(`Spec corrected before implementation: ${plan.specChanges.map(x => short(x)).join(' | ')}`)
log(`Plan: ${plan.tasks.length} task(s) for ${plan.criteria.length} criteria`)

const CRITERIA = plan.criteria.map(c => `${c.id} (${c.requirement}) [${c.kind}] ${c.text} (check: ${c.how})`).join('\n')
const LOCK_FILE = `${SPEC_DIR}/criteria-lock.json`
let criteriaLock = {
  criteriaHash: criteriaDigest(plan.criteria),
  files: Array.isArray(plan.acceptanceTests) ? plan.acceptanceTests.filter(Boolean) : [],
  fileHashes: {},
  revisions: [],
}
// Optional recorded revision from the main agent after a human review of the criteria/tests.
if (job.criteriaRevision && typeof job.criteriaRevision === 'object') {
  criteriaLock.revisions.push({
    at: 'pre-run',
    reason: String(job.criteriaRevision.reason || 'recorded revision'),
    by: String(job.criteriaRevision.by || 'user'),
  })
  if (Array.isArray(job.criteriaRevision.acceptanceTests)) {
    criteriaLock.files = job.criteriaRevision.acceptanceTests.filter(Boolean)
  }
}

// Whoever is accountable for the result agrees to the criteria before anything is built.
if (APPROVE_SPEC) {
  log(`Waiting for approval: ${plan.criteria.length} acceptance criteria in ${SPEC}. Nothing has been built yet.`)
  return {
    status: 'awaiting_approval',
    specPath: SPEC,
    planPath: PLAN_FILE,
    specChanges: [...assumptionSpecChanges, ...plan.specChanges],
    requirements: plan.requirements,
    criteria: plan.criteria.map(c => ({ id: c.id, requirement: c.requirement, kind: c.kind, text: c.text, how: c.how })),
    approach: plan.approach,
    tasks: plan.tasks.map(t => ({ title: t.title, covers: t.covers, wave: t.wave, hard: !!t.hard })),
    assumptions: [...new Set(assumptions)],
    assumptionCheck,
    unverifiedAssumptions: assumptionCheck.filter(c => c.status !== 'confirmed'),
    agents,
    workdir: job.workdir,
    history,
    criteriaLock: { criteriaHash: criteriaLock.criteriaHash, files: criteriaLock.files },
    budget: USER_BUDGET,
  }
}

// ---------- Lock acceptance tests (after approval gate) ----------
{
  const LOCK_OUT = obj({
    fileHashes: {
      type: 'object',
      description: 'map of relative path -> sha256 or content digest of each locked acceptance test file',
      additionalProperties: str,
    },
    missing: strs,
    note: str,
    clock,
  })
  const locker = await agent(`Freeze the acceptance tests for this job. Implementers must not edit them afterwards.

Working directory: ${job.workdir}
Lock manifest to write: ${LOCK_FILE}
Criteria digest (already computed): ${criteriaLock.criteriaHash}
Acceptance test paths to lock:
${list(criteriaLock.files)}

1. For each path that exists, compute a stable content digest (sha256 if available, otherwise a strong checksum) and record path -> digest.
2. Paths that do not exist go in missing (do not invent files).
3. Write ${LOCK_FILE} as JSON: {"criteriaHash","files","fileHashes","revisions"} using the digest map you computed and revisions ${JSON.stringify(criteriaLock.revisions)}.
4. Return fileHashes, missing and a short note.

Do not modify the deliverable, the spec, or any file other than ${LOCK_FILE}.`,
    { label: 'lock acceptance tests', phase: 'Plan', model: 'sonnet', schema: LOCK_OUT })
  track('lock acceptance tests', 'Plan', 'sonnet', locker)
  tick(locker)
  if (locker && locker.fileHashes && typeof locker.fileHashes === 'object') {
    criteriaLock.fileHashes = locker.fileHashes
  }
  if (locker && locker.missing && locker.missing.length) {
    log(`Acceptance lock: missing files (criteria still hashed): ${locker.missing.join(', ')}`)
  }
  log(`Acceptance tests locked: criteria ${criteriaLock.criteriaHash.slice(0, 8)}… · ${Object.keys(criteriaLock.fileHashes).length} file(s)`)
}

// ---------- Implement ----------
phase('Implement')
const incomplete = []
const blindBuilds = []
const waves = [...new Set(plan.tasks.map(t => t.wave))].sort((a, b) => a - b)
const taskPrompt = (t, where) => `Implement one task completely. No placeholders and no TODOs.

${BRIEF}

APPROACH
${plan.approach}

ACCEPTANCE CRITERIA FOR THE WHOLE JOB
${CRITERIA}

DONE BY EARLIER TASKS
${list(changes)}

YOUR TASK: ${t.title}
${t.instructions}

Criteria this task must satisfy: ${t.covers.join(', ') || 'none directly'}

Read the spec before you start. It is frozen: never edit it or the plan. If part of it is wrong, do the rest and report it in specProblems.
LOCKED ACCEPTANCE TESTS (read-only — never edit, delete, weaken or regenerate these; any change must go through a recorded criteria review outside this loop)
${list(criteriaLock.files)}
Digest of frozen criteria: ${criteriaLock.criteriaHash}
${where}
Check your own work before you finish, by running or opening it. Report only what you actually did.`
const record = (t, label, w) => {
  const a = track(label, 'Implement', t.hard ? 'opus' : 'sonnet', w)
  if (w) { absorb(w); a.ok = null; a.covers = t.covers } else incomplete.push(t.title)
}

// A hard task is built twice, by two implementers that cannot see each other's work.
// Each works in its own copy; a reviewer that does not know which is which picks one, and that one becomes the working directory.
const blindBuild = async (t) => {
  const n = plan.tasks.indexOf(t) + 1
  const root = `${SPEC_DIR}/blind/T${n}`
  const prep = await agent(`Prepare two separate copies of the working directory for two builders that must not see each other's work.
Working directory: ${job.workdir}
Run:
  mkdir -p "${root}" && rm -rf "${root}/X" "${root}/Y" && mkdir "${root}/X" "${root}/Y"
  (cd "${job.workdir}" && tar --exclude='./specs/blind' -cf - .) | (cd "${root}/X" && tar -xf -)
  (cd "${job.workdir}" && tar --exclude='./specs/blind' -cf - .) | (cd "${root}/Y" && tar -xf -)
If tar is not available, copy the files with cp -R instead, leaving out specs/blind. Do not change the working directory. Report the two paths.`,
    { label: `prepare copies T${n}`, phase: 'Implement', model: 'sonnet', schema: WORK })
  track(`prepare copies T${n}`, 'Implement', 'sonnet', prep)
  if (!prep) {
    const label = `implement T${n}: ${t.title}`
    const w = await agent(taskPrompt(t, `Write only these files: ${t.files.join(', ') || '(those the task names)'}. Others may be working in the same directory.`),
      { label, phase: 'Implement', model: 'opus', schema: WORK })
    record(t, label, w)
    blindBuilds.push({ task: t.title, mode: 'simple', reason: 'could not prepare the copies' })
    return
  }
  const copies = ['X', 'Y']
  const built = await parallel(copies.map(c => () => agent(taskPrompt(t, `You are one of two builders of this same task. The other works in another copy and you must not look at it.
Your working directory is the copy ${root}/${c}. Work only inside it, never in ${job.workdir}. Paths in the task are relative to the working directory: read them inside your copy.
Write only these files, inside your copy: ${t.files.join(', ') || '(those the task names)'}.`),
    { label: `implement T${n}${c}: ${t.title}`, phase: 'Implement', model: 'opus', schema: WORK })))
  built.forEach((w, i) => { const a = track(`implement T${n}${copies[i]}: ${t.title}`, 'Implement', 'opus', w); if (w) a.ok = null; a.covers = t.covers })
  const alive = copies.filter((c, i) => built[i])
  let winner = alive[0] || 'X'
  let why = alive.length === 1 ? 'only one builder finished' : 'no builder finished'
  if (alive.length === 2) {
    const pick = await agent(`Two builders did the same task without seeing each other's work, in ${root}/X and ${root}/Y. You do not know who built which, and must not try to find out.
Compare them against the task and the criteria: run or open both. Pick the one that satisfies more criteria with fewer defects. Do not merge them and do not change either.

${BRIEF}

YOUR TASK: ${t.title}
${t.instructions}
Criteria this task must satisfy: ${t.covers.join(', ') || 'none directly'}

Return winner "X" or "Y" and the reason, with the evidence you got by running or opening each.`,
      { label: `pick T${n} (blind)`, phase: 'Implement', model: 'opus', schema: obj({ winner: { type: 'string', enum: ['X', 'Y'] }, reason: str, clock }) })
    track(`pick T${n} (blind)`, 'Validate', 'opus', pick)
    if (pick) { winner = pick.winner; why = pick.reason }
    else why = 'the reviewer did not choose; the first copy that finished was kept'
  }
  const loser = winner === 'X' ? 'Y' : 'X'
  let adopt = null
  if (alive.length) {
    adopt = await agent(`Put the chosen result of a blind build into the working directory.
Chosen copy: ${root}/${winner}
Working directory: ${job.workdir}
Copy every file of the chosen copy over the working directory, except specs/blind (do not copy specs/blind). Keep the other copy (${root}/${loser}) as it is, for the record.
Files the task was allowed to write: ${t.files.join(', ') || '(those the task names)'}. Report what changed.`,
      { label: `adopt T${n}${winner}`, phase: 'Implement', model: 'sonnet', schema: WORK })
    track(`adopt T${n}${winner}`, 'Implement', 'sonnet', adopt)
  }
  const chosen = built[copies.indexOf(winner)]
  if (chosen && adopt) { absorb(chosen); changes.push(`Blind build of T${n}: chose copy ${winner}. ${why}`) }
  else incomplete.push(t.title)
  blindBuilds.push({ task: t.title, mode: 'blind', builders: alive.length, winner, reason: short(why, 300), adopted: !!adopt })
}

for (const wave of waves) {
  const tasks = plan.tasks.filter(t => t.wave === wave)
  const normal = tasks.filter(t => !t.hard)
  const hard = tasks.filter(t => t.hard)
  const label = t => `implement T${plan.tasks.indexOf(t) + 1}: ${t.title}`
  if (normal.length) {
    const done = await parallel(normal.map(t => () => agent(taskPrompt(t, `Write only these files: ${t.files.join(', ') || '(those the task names)'}. Others may be working in the same directory.`),
      { label: label(t), phase: 'Implement', model: 'sonnet', schema: WORK })))
    done.forEach((w, i) => record(normal[i], label(normal[i]), w))
  }
  // Hard tasks run one after another, because each one replaces the working directory with the chosen copy.
  for (const t of hard) await blindBuild(t)
}

// ---------- Validate and fix until it passes ----------
const failStreak = {}
let state = { criteria: [], open: [], minor: [] }
let status = 'max_rounds'
let previous = []
let round = 0
let pendingFix = null
const ledger = newLedger()
const recurrences = []
let escalation = null
const crossLog = []
const breakerLog = []
const kindName = { content: 'content', output: 'output' }

let cleanCheckout = job.workdir
const prepareCleanCheckout = () => agent(`Prepare a CLEAN checkout of the delivered state for the usage validator. The implementer's working tree may be dirty; validation must run from a fresh copy.

Working directory (delivered state): ${job.workdir}
Scratch parent: use a system temp directory.

Preferred method when ${job.workdir} is a git repository with at least one commit:
  git worktree add --detach <temp>/factory-validate-<round> HEAD
  (or git clone --local / git checkout of the current HEAD into the temp dir)
If git is unavailable or the directory is not a repo, copy the tree with tar or cp -R, excluding node_modules/.git if needed for speed but keeping the deliverable and locked acceptance tests.

Do not modify ${job.workdir}. Return the absolute path of the clean copy in summary as a single line path, files: [that path].`,
  { label: `prepare clean checkout · round ${round}`, phase: 'Validate', model: 'sonnet', schema: WORK })

const validate = (kind, root) => {
  const mine = plan.criteria.filter(c => c.kind === kind)
  const rootNote = kind === 'output'
    ? `CLEAN CHECKOUT (validate only from here, not the implementer's dirty tree): ${root}
Open, build, run and exercise the result from this checkout. Run the locked acceptance tests from here too.`
    : `Working directory: ${job.workdir}`
  const role = kind === 'content'
    ? `You review CONTENT. Read the deliverable itself, in full where that is practical. Look for what is wrong, missing, unsupported or unfaithful to the goal: false claims, logic errors, unhandled cases, contradictions, padding. Check facts against their sources.`
    : `You validate the FINAL OUTPUT from a clean checkout. Use it the way its recipient would: run it, build it, run its tests, open or render the file and look at the rendered result. Try realistic and awkward inputs. Reading the source in the dirty implementer tree is not evidence that it works.${MUTATE ? `
If the project has its own tests, also check that those tests would notice a bug: run
  python3 "${MUTATE}" "${root}" --budget 420 --report "${QUALITY}"
It plants small bugs (Stryker for JavaScript/TypeScript, mutmut for Python) and prints a mutation score, or "skipped" with the reason when the tool is not installed. Never install anything. Report the score in the evidence of the output criteria that rely on tests. A surviving mutant is a minor issue unless it shows that a criterion is not really tested; it is not a failure by itself.` : ''}`
  return agent(`${role}

${rootNote}

You did not make this work and owe it no benefit of the doubt, but report only defects you can demonstrate. Do not modify the deliverable or the spec; put scratch files in a temp directory. The spec and plan files are working documents, not part of the deliverable. Judge against the spec and the criteria below; if the spec file and this list differ, this list wins.

If a criterion is ambiguous (two reasonable readings would disagree on pass/fail) or untestable as written, still return a verdict if you can, and also list it in criterionFlags with flag "ambiguous" or "untestable" and a short note.

${BRIEF}

CRITERIA TO JUDGE (return one result for every id)
${mine.map(c => `${c.id} ${c.text} (check: ${c.how})`).join('\n') || 'none; report issues only'}

LOCKED ACCEPTANCE TESTS (must still match the freeze; do not edit them)
${list(criteriaLock.files)}

WHAT THE IMPLEMENTERS SAY THEY DID (claims, not evidence)
${list(changes)}
${round > 1 ? `
DEFECTS REPORTED LAST ROUND (confirm each is really gone, and look for regressions caused by the fixes)
${list(previous)}
Do not raise new matters of taste at this stage.` : ''}${fixedFindings(ledger).length ? `

FINDINGS FIXED IN EARLIER ROUNDS (if an issue you report is materially the same defect back again, even worded differently or in a nearby place, set its recurs to that id)
${list(fixedFindings(ledger))}` : ''}

pass needs direct evidence. Use unverified when you could not check it, and say why.
Issue severity: blocker = unusable or wrong; major = the person who asked would send it back; minor = everything else.`,
    { label: `validate ${kindName[kind]} · round ${round}`, phase: 'Validate', model: kind === 'content' ? 'opus' : 'sonnet', effort: kind === 'content' ? 'high' : 'medium', schema: VERDICT })
}

const VERIFY_LOCK = obj({
  ok: { type: 'boolean', description: 'true only when every locked file still matches its digest and the criteria hash is unchanged' },
  criteriaHashNow: str,
  mismatches: strs,
  note: str,
  clock,
})
const verifyAcceptanceLock = () => agent(`Verify that locked acceptance tests were not edited by implementers.

Working directory: ${job.workdir}
Lock file: ${LOCK_FILE}
Expected criteria hash: ${criteriaLock.criteriaHash}
Expected file digests:
${Object.entries(criteriaLock.fileHashes).map(([p, h]) => `- ${p}: ${h}`).join('\n') || '- none'}

Recompute digests the same way as the lock step. ok is false if any file changed, appeared when it should not, or disappeared when it was locked. Do not modify any file.`,
  { label: `verify acceptance lock · round ${round}`, phase: 'Validate', model: 'sonnet', schema: VERIFY_LOCK })


let criterionFlags = []
let specDiagnosis = null
let lockViolation = null

while (round < MAX_ROUNDS) {
  if (outOfBudget()) {
    status = 'budget'
    const tip = USER_BUDGET?.usd ? `USD budget ($${USER_BUDGET.usd})` : USER_BUDGET?.tokens ? `token budget (${USER_BUDGET.tokens})` : 'token budget'
    log(`Stopping: ${tip} reached or nearly exhausted. Clear verdict: out of budget.`)
    break
  }
  round++

  // Reject edits to locked acceptance tests before spending a validation round.
  if (criteriaLock.files.length || Object.keys(criteriaLock.fileHashes).length) {
    const verified = await verifyAcceptanceLock()
    track(`verify acceptance lock · round ${round}`, 'Validate', 'sonnet', verified)
    tick(verified)
    if (verified && verified.ok === false) {
      lockViolation = verified
      status = 'criteria_tampered'
      log(`Stopping: locked acceptance tests were edited (${(verified.mismatches || []).join('; ') || verified.note || 'digest mismatch'})`)
      break
    }
  }

const CROSS = obj({
  harness: { type: 'string', description: 'the external harness that reviewed: opencode, codex, gemini, or "claude (fallback)"' },
  model: { type: 'string', description: 'the model that reviewed, or empty when unknown' },
  fallback: { type: 'boolean', description: 'true when no external harness was available and you reviewed it yourself' },
  results: VERDICT.properties.results,
  issues: VERDICT.properties.issues,
  clock,
})
const CROSSREVIEW = job.crossreview || (job.mutate ? job.mutate.replace(/mutate\.py$/, 'crossreview.py') : '')
const BREAKER = job.breakerHelper || (CROSSREVIEW ? CROSSREVIEW.replace(/crossreview\.py$/, 'breaker.py') : (job.mutate ? job.mutate.replace(/mutate\.py$/, 'breaker.py') : ''))
const crossSteps = CROSSREVIEW ? [
  'Write a JSON file in a system temp directory with {"goal": the goal above, "criteria": the criteria as objects with id, text and how}. Nothing else: no conversation, no agent names.',
  'Then run:',
  '  python3 "' + CROSSREVIEW + '" request "' + job.workdir + '" "' + SPEC + '" <that JSON file> <temp dir>/request.json',
  '  python3 "' + CROSSREVIEW + '" run "' + job.workdir + '" <temp dir>/request.json --timeout 300',
  'Allow up to 20 minutes for the second command. It tries OpenCode first (opencode run, non-interactive, read-only, with a model that is not Claude), then Codex, then Gemini, and prints one JSON object.',
  'If its status is "ok", return its harness, model, results and issues unchanged, with fallback false.',
  'If its status is "unavailable", go to step 3. Use the manual commands only if the helper itself does not exist or could not run.',
  '',
].join('\n') : ''
const manualSteps = [
  'Manual commands, non-interactive and read-only, run from the working directory, in this order:',
  '  opencode models',
  '  opencode run --standalone --model <a model from that list that is not Claude> --agent plan "<review request>"',
  '  codex exec --sandbox read-only "<review request>"',
  '  gemini -p "<review request>"',
  'Omit --standalone on OpenCode 1. Never use --auto, which approves permissions.',
  'The review request asks it to judge every criterion above and to answer only with JSON: {"results":[{"id","verdict":"pass|fail|unverified","evidence","category"}],"issues":[{"severity":"blocker|major|minor","category","where","problem","fix"}]}.',
  'Give it the spec path ' + SPEC + ', never the conversation or the names of the agents.',
  'If a harness fails, asks for a login, or answers something that is not JSON, try the next one.',
].join('\n')
const crossValidate = () => agent(`You arrange a BLIND review by a model that is not Claude. The reviewer must not be told who wrote the work, which model or agent did it, or what the implementers claim.

${BRIEF}

CRITERIA TO JUDGE
${CRITERIA}

1. External coding harnesses, in this order: OpenCode first, then Codex, then Gemini. OpenCode may be installed in ~/.opencode/bin and missing from PATH. Do not install anything and do not log in anywhere.
2. Use a system temp directory for scratch files.
${crossSteps}${manualSteps}
3. If none is available, review the final output yourself, as an independent validator would: use it as its recipient would, and report only defects you can demonstrate. Set fallback to true, harness to "claude (fallback)" and model to "claude".
4. Record the outcome in ${QUALITY} under "crossModel": {"harness", "model", "fallback", "round": ${round}, "failed": [ids of criteria it failed], "issues": number of issues}. Keep the other keys of that file.
Do not modify the deliverable or the spec. Return harness, model and one result for every criterion id.`,
  { label: `cross-validate · round ${round}`, phase: 'Validate', model: 'sonnet', effort: 'medium', schema: CROSS })

const BREAKER_OUT = obj({
  harness: { type: 'string', description: 'opencode, codex, gemini, or claude (fallback)' },
  model: str,
  fallback: { type: 'boolean' },
  proven: { type: 'array', items: obj({
    id: str, problem: str, where: str, severity: { type: 'string', enum: ['blocker', 'major', 'minor'] },
    category: str, proofCommand: str, proofPath: str, exit: { type: 'integer' },
  }, ['id', 'problem']) },
  discarded: { type: 'array', items: obj({
    id: str, problem: str, reason: str,
  }, ['id', 'reason']) },
  issues: VERDICT.properties.issues,
  clock,
})
const runBreaker = () => {
  if (!ENABLE_BREAKER) return Promise.resolve(null)
  const breakerSteps = BREAKER ? [
    'Write a JSON file in a system temp directory with {"goal", "criteria":[{id,text,how}], "rounds": ' + BREAKER_ROUNDS + (BREAKER_BUDGET ? ', "budget":{"tokens":' + Number(BREAKER_BUDGET) + '}' : '') + '}.',
    'Then run:',
    '  python3 "' + BREAKER + '" request "' + job.workdir + '" "' + SPEC + '" <that JSON file> <temp dir>/breaker-request.json',
    '  python3 "' + BREAKER + '" run "' + job.workdir + '" <temp dir>/breaker-request.json --timeout 300 --rounds ' + BREAKER_ROUNDS,
    'The helper tries OpenCode, then Codex, then Gemini (same order as cross-review), then falls back.',
    'It discards findings whose proving command does not FAIL. Return proven and discarded lists from its JSON, plus issues built from proven findings only.',
    'If the helper is missing, you may author findings yourself but MUST prove each with:',
    '  python3 "' + BREAKER + '" prove "' + job.workdir + '" <temp dir>/findings.json',
    'or, if prove is unavailable, write a scratch failing test and run a command that exits non-zero; keep only those that fail.',
  ].join('\n') : 'Author adversarial findings yourself. Each must include a proof.command that FAILS on the current tree. Discard opinions without a failing proof.'
  return agent(`You arrange the BREAKER: an adversarial validator whose only job is to break the change.
Prefer a model/harness that is not the builder (OpenCode → Codex → Gemini → Claude fallback).

${BRIEF}

CRITERIA
${CRITERIA}

LOCKED ACCEPTANCE TESTS (do not edit): ${list(criteriaLock.files)}

${breakerSteps}

Return harness, model, fallback, proven (only findings with a failing proof), discarded (opinions dropped), and issues (one per proven finding: severity, category, where, problem, fix). Record under ${QUALITY} key "breaker": {"round": ${round}, "proven": n, "discarded": n, "harness"}.`,
    { label: `breaker · round ${round}`, phase: 'Validate', model: 'sonnet', effort: 'medium', schema: BREAKER_OUT })
}

  const prepared = await prepareCleanCheckout()
  track(`prepare clean checkout · round ${round}`, 'Validate', 'sonnet', prepared)
  tick(prepared)
  cleanCheckout = (prepared && prepared.files && prepared.files[0]) || (prepared && prepared.summary && prepared.summary.trim().split(/\s+/).pop()) || job.workdir
  if (prepared) log(`Round ${round}: usage validator clean checkout → ${cleanCheckout}`)

  const [content, output, cross, breaker] = await parallel([
    () => validate('content', job.workdir),
    () => validate('output', cleanCheckout),
    () => crossValidate(),
    () => runBreaker(),
  ])
  const verdicts = { content, output }
  track(`validate content · round ${round}`, 'Validate', 'opus', content)
  track(`validate output · round ${round}`, 'Validate', 'sonnet', output)
  track(`cross-validate · round ${round}`, 'Validate', cross && !cross.fallback ? cross.harness : 'sonnet', cross)
  if (breaker) track(`breaker · round ${round}`, 'Validate', breaker.fallback ? 'sonnet' : (breaker.harness || 'sonnet'), breaker)
  tick(cross)
  tick(content); tick(output)
  if (breaker) tick(breaker)
  for (const v of [content, output, cross, breaker]) {
    if (v && Array.isArray(v.criterionFlags)) criterionFlags.push(...v.criterionFlags.map(f => ({ ...f, round })))
  }

  // A missing verdict counts as unverified, never as a pass.
  const criteria = plan.criteria.map(c => {
    const v = verdicts[c.kind]
    const r = v && v.results.find(x => x.id === c.id)
    return { id: c.id, requirement: c.requirement, kind: c.kind, text: c.text, verdict: r ? r.verdict : 'unverified', evidence: r ? r.evidence : 'the validator returned no verdict' }
  })
  // The cross-model reviewer can only add a demonstrated failure; it never turns a failure into a pass.
  if (cross) for (const c of criteria) {
    const x = (cross.results || []).find(r => r.id === c.id)
    if (x && x.verdict === 'fail' && c.verdict !== 'fail') { c.verdict = 'fail'; c.evidence = `${c.evidence} | cross review (${cross.harness}): ${x.evidence}` }
  }
  if (cross) {
    crossLog.push({ round, harness: cross.harness, model: cross.model || '', fallback: !!cross.fallback, failed: (cross.results || []).filter(r => r.verdict === 'fail').map(r => r.id) })
    log(`Round ${round}: cross review by ${cross.fallback ? 'Claude (no external harness available)' : cross.harness}`)
  }
  if (breaker) {
    const proven = breaker.proven || []
    const discarded = breaker.discarded || []
    breakerLog.push({
      round,
      harness: breaker.harness || '',
      model: breaker.model || '',
      fallback: !!breaker.fallback,
      proven: proven.map(p => ({ id: p.id, problem: p.problem, where: p.where, proofCommand: p.proofCommand || p.proof?.command })),
      discarded: discarded.map(d => ({ id: d.id, reason: d.reason || 'unproven', problem: d.problem || '' })),
    })
    log(`Round ${round}: breaker ${breaker.fallback ? 'Claude (fallback)' : breaker.harness} — ${proven.length} proven, ${discarded.length} discarded`)
  }
  const breakerIssues = (breaker && (breaker.issues || [])).map(i => ({ ...i, where: `${i.where} (breaker)` }))
    .concat((breaker && breaker.proven || []).filter(p => !(breaker.issues || []).some(i => i.where === p.where && i.problem === p.problem)).map(p => ({
      severity: p.severity || 'major',
      category: p.category || 'logic error',
      where: `${p.where || 'deliverable'} (breaker)`,
      problem: p.problem,
      fix: p.fix || `Fix so that this proof passes, then add it to locked acceptance: ${p.proofCommand || p.proof?.command || ''}`.trim(),
    })))
  const issues = [content, output].filter(Boolean).flatMap(v => v.issues)
    .concat(cross ? (cross.issues || []).map(i => ({ ...i, where: `${i.where} (cross review)` })) : [])
    .concat(breakerIssues)
  const failing = criteria.filter(c => c.verdict !== 'pass')
  const serious = issues.filter(i => i.severity !== 'minor')
  const open = [
    ...failing.map(c => `${c.id} ${c.verdict}: ${c.text}. Evidence: ${c.evidence}`),
    ...serious.map(i => `${i.severity} at ${i.where}: ${i.problem}. Suggested fix: ${i.fix}`),
    ...(round === 1 ? incomplete.map(t => `Task not completed, its implementer failed: ${t}`) : []),
    ...(content && output ? [] : ['A validator failed to report, so this round is incomplete']),
  ]
  state = { criteria, open, minor: issues.filter(i => i.severity === 'minor').map(i => `${i.where}: ${i.problem}`) }
  history.push({
    round, passed: criteria.length - failing.length, total: criteria.length, seriousIssues: serious.length,
    verdicts: Object.fromEntries(criteria.map(c => [c.id, c.verdict])),
    defects: open.map(x => short(x, 400)),
    breaker: breaker ? { proven: (breaker.proven || []).length, discarded: (breaker.discarded || []).length } : null,
  })

  const recurred = trackFindings(ledger, round, [
    ...criteria.filter(c => c.verdict === 'fail').map(c => ({ kind: 'criterion', id: c.id, text: c.text })),
    ...serious.map(i => ({ kind: 'issue', where: i.where, problem: i.problem, recurs: i.recurs })),
  ], { passed: criteria.filter(c => c.verdict === 'pass').map(c => c.id), complete: !!(content && output) })
  if (recurred.length) {
    recurrences.push(...recurred)
    history[history.length - 1].recurred = recurred.map(r => r.fid)
    recurred.forEach(r => log(`↻ ${r.fid} came back in round ${r.recurredIn} after the fix in round ${r.fixedIn}: ${short(r.now)}`))
  }

  // An implementer succeeds when everything its task covers passes on the first validation.
  // A fixer succeeds when nothing serious is left after it.
  const judge = (covered) => {
    const vs = criteria.filter(c => covered.includes(c.id)).map(c => c.verdict)
    return vs.includes('fail') ? false : vs.length && vs.every(v => v === 'pass') ? true : null
  }
  if (round === 1) agents.filter(a => a.role === 'Implement' && a.ok === null).forEach(a => { a.ok = judge(a.covers) })
  if (pendingFix) { pendingFix.ok = !open.length ? true : content && output ? false : null; pendingFix = null }

  log(`Round ${round}/${MAX_ROUNDS}: ${criteria.length - failing.length}/${criteria.length} criteria pass · ${serious.length} serious defect(s)`)
  failing.forEach(c => log(`${c.verdict === 'fail' ? '✗' : '?'} ${c.id} (${c.requirement}) ${short(c.text)}`))
  serious.forEach(i => log(`! ${short(`${i.where}: ${i.problem}`)}`))
  scoreboard()

  if (!open.length) { status = 'passed'; break }

  plan.criteria.forEach(c => { failStreak[c.id] = failing.some(f => f.id === c.id) ? (failStreak[c.id] || 0) + 1 : 0 })
  const worst = Math.max(0, ...Object.values(failStreak))
  // After one fix attempt, so that everything not blocked gets fixed first.
  if (blocked.length && round > 1) { status = 'blocked'; break }
  if (specProblems.length && round > 1) { status = 'spec_conflict'; break }
  // Another local patch is unlikely to settle a defect that came back, so a person decides, even with rounds left.
  if (recurred.length && STOP_ON_RECURRENCE) { status = 'recurring'; break }
  if (worst >= 4) { status = 'stalled'; break }
  if (round === MAX_ROUNDS) break

  // Only a validator went missing: validate again, there is nothing to fix.
  if (!(content && output) && !serious.length && !criteria.some(c => c.verdict === 'fail') && !(round === 1 && incomplete.length)) { previous = open; continue }

  const escalate = worst >= 2 || round >= 3 || recurred.length > 0
  previous = open
  changes = []
  blocked = []
  specProblems = []
  const fixLabel = `fix · round ${round}${escalate ? ' (Opus)' : ''}`
  const fixed = await agent(`Fix the defects found by independent validators.
${escalate ? '\nEarlier fixes did not hold. Find the root cause before changing anything, and change the approach if it is the problem.\n' : ''}
${BRIEF}

APPROACH
${plan.approach}

ACCEPTANCE CRITERIA
${CRITERIA}

DEFECTS
${list(open)}

Fix every defect at its cause, without breaking what already passes. Reproduce each one first and check it again afterwards. An unverified criterion needs whatever would let it be verified.
The spec is frozen: never edit it. If a criterion itself is wrong or impossible, report it in specProblems.
LOCKED ACCEPTANCE TESTS (never edit or weaken): ${list(criteriaLock.files)}
Do not weaken tests, checks or claims just to obtain a pass. If a defect is mistaken, leave the work as it is and explain why in the summary.`,
    { label: fixLabel, phase: 'Fix', model: escalate ? 'opus' : 'sonnet', schema: WORK })
  const f = track(fixLabel, 'Fix', escalate ? 'opus' : 'sonnet', fixed)
  if (fixed) { history[history.length - 1].fix = short(fixed.summary, 600); absorb(fixed); f.ok = null; pendingFix = f }
  else log(`Round ${round}: the fix agent failed, validating again`)
}

if (blocked.length && status === 'max_rounds') status = 'blocked'

if (status === 'recurring') {
  const back = recurrences.filter(r => r.recurredIn === round)
  const diag = await agent(`An unattended build loop stopped because defects that had been fixed came back. A defect that returns after a fix usually means the structure is wrong, not the last patch. You prepare the question for the person who decides. Do not change any file.

${BRIEF}

APPROACH
${plan.approach}

ACCEPTANCE CRITERIA
${CRITERIA}

WHAT CAME BACK
${list(back.map(r => `${r.fid}: first reported in round ${r.firstRound}, fixed in round ${r.fixedIn}, back in round ${r.recurredIn}. Before: ${r.before}. Now: ${r.now}`))}

ROUND HISTORY
${list(history.map(h => `round ${h.round}: ${h.passed}/${h.total} criteria pass; defects: ${h.defects.map(d => short(d, 160)).join(' | ') || 'none'}${h.fix ? `; fix: ${short(h.fix, 300)}` : ''}`))}

CRITERION FLAGS FROM VALIDATORS
${list(criterionFlags.map(f => `${f.id} [${f.flag}] (round ${f.round}): ${f.note}`))}

Read the relevant code or content. First ask whether the frozen spec or a criterion is the real problem (ambiguous, untestable, contradictory, or aiming at the wrong outcome). Then explain the most likely structural cause. Then give 2 to 4 options for the person, each with its cost and risk.`,
    { label: 'diagnose recurrence', phase: 'Validate', model: 'opus', effort: 'high', schema: obj({ specIsProblem: { type: 'boolean' }, cause: str, options: strs, clock }) })
  track('diagnose recurrence', 'Validate', 'opus', diag)
  tick(diag)
  escalation = {
    recurred: back,
    roundsUsed: round,
    maxRounds: MAX_ROUNDS,
    cause: diag ? diag.cause : 'not diagnosed: the diagnosis agent did not report',
    options: diag ? diag.options : ['change the approach', 'correct or drop the criterion that keeps failing', 'accept the current state and report what does not pass'],
    specIsProblem: !!(diag && diag.specIsProblem),
  }
  log(`Stopped after round ${round}/${MAX_ROUNDS}: ${back.length} finding(s) came back after a fix. Handing the decision to the user.`)
}

// Spec-first diagnosis when the loop ends without a pass (exhausted rounds, budget, stall, or tampered tests).
if (['max_rounds', 'budget', 'stalled', 'criteria_tampered', 'recurring'].includes(status)) {
  const diag = await agent(`The build loop stopped with status "${status}" before every acceptance criterion passed. Diagnose whether the FROZEN SPEC or CRITERIA are the problem before suggesting more implementation. Do not change any file.

${BRIEF}

APPROACH
${plan.approach}

ACCEPTANCE CRITERIA
${CRITERIA}

OPEN ISSUES
${list(state.open)}

CRITERION FLAGS FROM VALIDATORS (ambiguous / untestable)
${list(criterionFlags.map(f => `${f.id} [${f.flag}] (round ${f.round}): ${f.note}`))}

ROUND HISTORY
${list(history.map(h => `round ${h.round}: ${h.passed}/${h.total} pass; ${h.defects.map(d => short(d, 120)).join(' | ') || 'none'}`))}
${lockViolation ? `\nLOCK VIOLATION\n${lockViolation.note || ''}\n${list(lockViolation.mismatches || [])}\n` : ''}

Return: whether the spec/criteria are at fault (specIsProblem), which criterion ids are implicated, a short diagnosis, and 2 to 4 options (revise criteria, clarify, accept partial, change approach, restore locked tests, raise budget, …).`,
    { label: 'diagnose spec', phase: 'Validate', model: 'opus', effort: 'high',
      schema: obj({ specIsProblem: { type: 'boolean' }, implicatedCriteria: strs, diagnosis: str, options: strs, clock }) })
  track('diagnose spec', 'Validate', 'opus', diag)
  tick(diag)
  specDiagnosis = diag ? {
    status,
    specIsProblem: !!diag.specIsProblem,
    implicatedCriteria: diag.implicatedCriteria || [],
    diagnosis: diag.diagnosis,
    options: diag.options || [],
  } : { status, specIsProblem: null, implicatedCriteria: [], diagnosis: 'not diagnosed', options: [] }
  if (specDiagnosis.specIsProblem) log(`Spec-first diagnosis: the frozen criteria look at fault — ${short(specDiagnosis.diagnosis)}`)
  else log(`Spec-first diagnosis: ${short(specDiagnosis.diagnosis || 'recorded')}`)
}

// Rough cost attribution: equal split of run spend across criteria when the host exposes totals (cockpit may refine).
const spentTokens = budget.total ? Math.max(0, budget.total - budget.remaining()) : null
const criterionCosts = plan.criteria.map(c => ({
  id: c.id,
  tokens: spentTokens != null ? Math.round(spentTokens / Math.max(1, plan.criteria.length)) : null,
  estimate: true,
}))

return {
  status,
  specPath: SPEC,
  planPath: PLAN_FILE,
  specChanges: [...assumptionSpecChanges, ...plan.specChanges],
  assumptionCheck,
  recurrences,
  escalation,
  specProblems,
  requirements: plan.requirements,
  agents,
  workdir: job.workdir,
  approach: plan.approach,
  criteria: state.criteria,
  openIssues: state.open,
  minorIssues: state.minor,
  blockedOnUser: blocked,
  assumptions: [...new Set(assumptions)],
  lastChanges: changes,
  history,
  blindBuilds,
  crossModel: crossLog,
  breaker: breakerLog,
  breakerEnabled: ENABLE_BREAKER,
  qualityPath: QUALITY,
  criteriaLock,
  criterionFlags,
  specDiagnosis,
  lockViolation,
  cleanCheckout,
  budget: USER_BUDGET,
  criterionCosts,
  // Ship is opt-in and run by the main agent after acceptance (and after --land); record intent only.
  shipRequested: WANT_SHIP,
  shipDryRun: SHIP_DRY_RUN,
}
