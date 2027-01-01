export const meta = {
  name: 'factory',
  description: 'Spec, plano, implementação e validação em ciclo, até todos os critérios da spec passarem',
  phases: [
    { title: 'Spec', detail: 'Opus escreve requisitos e critérios de aceitação', model: 'opus' },
    { title: 'Plano', detail: 'Opus critica a spec, fecha-a e divide o trabalho', model: 'opus' },
    { title: 'Implementação', detail: 'Sonnet executa as tarefas, em paralelo quando possível', model: 'sonnet' },
    { title: 'Validação', detail: 'Opus revê o conteúdo, Sonnet usa o output final' },
    { title: 'Correção', detail: 'Sonnet corrige, Opus assume o que persistir' },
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
const list = xs => (xs && xs.length ? xs.map(x => `- ${x}`).join('\n') : '- none')
const str = { type: 'string' }
const strs = { type: 'array', items: str }
const obj = (properties, required = Object.keys(properties)) => ({ type: 'object', properties, required })

const clock = { type: 'integer', description: 'output of `date +%s`, run as your very last command' }

const BRIEF = `GOAL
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

PROJECT DECISION FILES (read them before assuming anything; if one does not exist, say so and carry on)
- ${job.workdir}/specs/design-principles.md: tradeoffs, defaults, things that must never happen
- ${job.workdir}/specs/project-goals.md: priorities and how each one is measured
- ${job.workdir}/specs/empirical-research.md: how an idea is tested before it is built
${job.workdir}/specs/memory.md holds facts and traps of this project, not decisions.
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
  type: 'string', enum: ['nenhuma', 'requisito em falta', 'erro de lógica', 'caso limite', 'não funciona', 'facto sem suporte', 'incoerência', 'forma'],
  description: 'kind of defect; nenhuma only when the verdict is pass or unverified',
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
    }),
  },
  clock,
})

const outOfBudget = () => budget.total && budget.remaining() < 60000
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
  log(`Agentes com sucesso: ${good}/${judged.length} (${Math.round(100 * good / Math.max(1, judged.length))}%)${lead ? ` · lead time desde a spec: ${lead}` : ''}`)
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
const spec = await agent(`You write the specification for this job. ${job.feedback && job.feedback.length ? 'A spec already exists at the path below. Amend it to cover the feedback and record each change under Changelog; keep existing ids stable.' : 'If a spec already exists at the path below, treat it as the user\'s decision: complete it, do not replace it.'} Inspect the working directory first. The spec is the only file you write.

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
6. Assumptions.
7. Changelog.

Do not add requirements nobody asked for. Return the same requirements and criteria you wrote in the file.`,
  { label: 'spec', phase: 'Spec', model: 'opus', effort: 'high', schema: SPEC_OUT })
track('spec', 'Spec', 'opus', spec)
if (!spec) return { status: 'error', reason: 'the spec writer did not return a spec', workdir: job.workdir, specPath: SPEC, agents, history }
tick(spec)
specAt = latest
assumptions.push(...spec.assumptions)
log(`Spec escrita: ${spec.requirements.length} requisitos, ${spec.criteria.length} critérios · ${SPEC}`)

// ---------- Plan ----------
phase('Plano')
const plan = await agent(`You did not write the spec. First challenge it, then plan the work for a small team of implementers.

${BRIEF}

1. Read the spec and compare it with the user's own words and the goal. Look for a requirement that is missing, invented, contradictory or impossible, and for a criterion that cannot be checked or would pass on bad work. Correct the spec file directly and note each correction under Changelog. If it is sound, leave it alone. From here on the spec is frozen.
2. Return the final requirements and criteria exactly as they stand in the file.
3. Plan the fewest tasks that do the job, at most ${MAX_TASKS}. One task is right for most small jobs. Split only when parts are truly independent or need an order. Tasks in the same wave must not write the same file. Every criterion is covered by at least one task.
   Each implementer sees only the brief, the spec, your approach and its own task, so put design decisions and shared interfaces in the instructions.
4. Write ${PLAN_FILE}: the approach, the tasks, and a table tracing requirement to criterion to task.

Write no other files. The spec writer returned these criteria:
${spec.criteria.map(c => `${c.id} (${c.requirement}) [${c.kind}] ${c.text} (check: ${c.how})`).join('\n')}`,
  { label: 'plano', phase: 'Plano', model: 'opus', effort: 'high', schema: PLAN })
track('plano', 'Plano', 'opus', plan)
if (!plan) return { status: 'error', reason: 'the planner did not return a plan', workdir: job.workdir, specPath: SPEC, agents, history }
tick(plan)

const ids = new Set()
plan.criteria.forEach((c, i) => { if (ids.has(c.id)) c.id = `C${i + 1}x`; ids.add(c.id) })
plan.tasks.forEach(t => { t.covers = t.covers.filter(id => ids.has(id)) })
const uncovered = plan.criteria.filter(c => !plan.tasks.some(t => t.covers.includes(c.id))).map(c => c.id)
if (uncovered.length) {
  const last = plan.tasks.reduce((a, b) => (b.wave >= a.wave ? b : a))
  last.covers.push(...uncovered)
  log(`Critérios sem tarefa no plano, atribuídos a "${last.title}": ${uncovered.join(', ')}`)
}
if (plan.specChanges.length) log(`Spec corrigida antes de implementar: ${plan.specChanges.map(x => short(x)).join(' | ')}`)
log(`Plano: ${plan.tasks.length} tarefa(s) para ${plan.criteria.length} critérios`)

const CRITERIA = plan.criteria.map(c => `${c.id} (${c.requirement}) [${c.kind}] ${c.text} (check: ${c.how})`).join('\n')

// ---------- Implement ----------
phase('Implementação')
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
${where}
Check your own work before you finish, by running or opening it. Report only what you actually did.`
const record = (t, label, w) => {
  const a = track(label, 'Implementação', t.hard ? 'opus' : 'sonnet', w)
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
    { label: `preparar cópias T${n}`, phase: 'Implementação', model: 'sonnet', schema: WORK })
  track(`preparar cópias T${n}`, 'Implementação', 'sonnet', prep)
  if (!prep) {
    const label = `implementar T${n}: ${t.title}`
    const w = await agent(taskPrompt(t, `Write only these files: ${t.files.join(', ') || '(those the task names)'}. Others may be working in the same directory.`),
      { label, phase: 'Implementação', model: 'opus', schema: WORK })
    record(t, label, w)
    blindBuilds.push({ task: t.title, mode: 'simples', reason: 'não foi possível preparar as cópias' })
    return
  }
  const copies = ['X', 'Y']
  const built = await parallel(copies.map(c => () => agent(taskPrompt(t, `You are one of two builders of this same task. The other works in another copy and you must not look at it.
Your working directory is the copy ${root}/${c}. Work only inside it, never in ${job.workdir}. Paths in the task are relative to the working directory: read them inside your copy.
Write only these files, inside your copy: ${t.files.join(', ') || '(those the task names)'}.`),
    { label: `implementar T${n}${c}: ${t.title}`, phase: 'Implementação', model: 'opus', schema: WORK })))
  built.forEach((w, i) => { const a = track(`implementar T${n}${copies[i]}: ${t.title}`, 'Implementação', 'opus', w); if (w) a.ok = null; a.covers = t.covers })
  const alive = copies.filter((c, i) => built[i])
  let winner = alive[0] || 'X'
  let why = alive.length === 1 ? 'só um dos construtores terminou' : 'nenhum construtor terminou'
  if (alive.length === 2) {
    const pick = await agent(`Two builders did the same task without seeing each other's work, in ${root}/X and ${root}/Y. You do not know who built which, and must not try to find out.
Compare them against the task and the criteria: run or open both. Pick the one that satisfies more criteria with fewer defects. Do not merge them and do not change either.

${BRIEF}

YOUR TASK: ${t.title}
${t.instructions}
Criteria this task must satisfy: ${t.covers.join(', ') || 'none directly'}

Return winner "X" or "Y" and the reason, with the evidence you got by running or opening each.`,
      { label: `escolher T${n} (às cegas)`, phase: 'Implementação', model: 'opus', schema: obj({ winner: { type: 'string', enum: ['X', 'Y'] }, reason: str, clock }) })
    track(`escolher T${n} (às cegas)`, 'Validação', 'opus', pick)
    if (pick) { winner = pick.winner; why = pick.reason }
    else why = 'o revisor não escolheu; ficou a primeira cópia que terminou'
  }
  const loser = winner === 'X' ? 'Y' : 'X'
  let adopt = null
  if (alive.length) {
    adopt = await agent(`Put the chosen result of a blind build into the working directory.
Chosen copy: ${root}/${winner}
Working directory: ${job.workdir}
Copy every file of the chosen copy over the working directory, except specs/blind (do not copy specs/blind). Keep the other copy (${root}/${loser}) as it is, for the record.
Files the task was allowed to write: ${t.files.join(', ') || '(those the task names)'}. Report what changed.`,
      { label: `adotar T${n}${winner}`, phase: 'Implementação', model: 'sonnet', schema: WORK })
    track(`adotar T${n}${winner}`, 'Implementação', 'sonnet', adopt)
  }
  const chosen = built[copies.indexOf(winner)]
  if (chosen && adopt) { absorb(chosen); changes.push(`Construção às cegas de T${n}: escolhida a cópia ${winner}. ${why}`) }
  else incomplete.push(t.title)
  blindBuilds.push({ task: t.title, mode: 'às cegas', builders: alive.length, winner, reason: short(why, 300), adopted: !!adopt })
}

for (const wave of waves) {
  const tasks = plan.tasks.filter(t => t.wave === wave)
  const normal = tasks.filter(t => !t.hard)
  const hard = tasks.filter(t => t.hard)
  const label = t => `implementar T${plan.tasks.indexOf(t) + 1}: ${t.title}`
  if (normal.length) {
    const done = await parallel(normal.map(t => () => agent(taskPrompt(t, `Write only these files: ${t.files.join(', ') || '(those the task names)'}. Others may be working in the same directory.`),
      { label: label(t), phase: 'Implementação', model: 'sonnet', schema: WORK })))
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
const kindName = { content: 'conteúdo', output: 'output' }

const validate = (kind) => {
  const mine = plan.criteria.filter(c => c.kind === kind)
  const role = kind === 'content'
    ? `You review CONTENT. Read the deliverable itself, in full where that is practical. Look for what is wrong, missing, unsupported or unfaithful to the goal: false claims, logic errors, unhandled cases, contradictions, padding. Check facts against their sources.`
    : `You validate the FINAL OUTPUT. Use it the way its recipient would: run it, build it, run its tests, open or render the file and look at the rendered result. Try realistic and awkward inputs. Reading the source is not evidence that it works.${MUTATE ? `
If the project has its own tests, also check that those tests would notice a bug: run
  python3 "${MUTATE}" "${job.workdir}" --budget 420 --report "${QUALITY}"
It plants small bugs (Stryker for JavaScript/TypeScript, mutmut for Python) and prints a mutation score, or "skipped" with the reason when the tool is not installed. Never install anything. Report the score in the evidence of the output criteria that rely on tests. A surviving mutant is a minor issue unless it shows that a criterion is not really tested; it is not a failure by itself.` : ''}`
  return agent(`${role}

You did not make this work and owe it no benefit of the doubt, but report only defects you can demonstrate. Do not modify the deliverable or the spec; put scratch files in a temp directory. The spec and plan files are working documents, not part of the deliverable. Judge against the spec and the criteria below; if the spec file and this list differ, this list wins.

${BRIEF}

CRITERIA TO JUDGE (return one result for every id)
${mine.map(c => `${c.id} ${c.text} (check: ${c.how})`).join('\n') || 'none; report issues only'}

WHAT THE IMPLEMENTERS SAY THEY DID (claims, not evidence)
${list(changes)}
${round > 1 ? `
DEFECTS REPORTED LAST ROUND (confirm each is really gone, and look for regressions caused by the fixes)
${list(previous)}
Do not raise new matters of taste at this stage.` : ''}

pass needs direct evidence. Use unverified when you could not check it, and say why.
Issue severity: blocker = unusable or wrong; major = the person who asked would send it back; minor = everything else.`,
    { label: `validar ${kindName[kind]} · ronda ${round}`, phase: 'Validação', model: kind === 'content' ? 'opus' : 'sonnet', effort: kind === 'content' ? 'high' : 'medium', schema: VERDICT })
}

while (round < MAX_ROUNDS) {
  if (outOfBudget()) { status = 'budget'; log('A parar: orçamento de tokens quase esgotado'); break }
  round++

const CROSS = obj({
  harness: { type: 'string', description: 'the external harness that reviewed: opencode, codex, gemini, or "claude (fallback)"' },
  model: { type: 'string', description: 'the model that reviewed, or empty when unknown' },
  fallback: { type: 'boolean', description: 'true when no external harness was available and you reviewed it yourself' },
  results: VERDICT.properties.results,
  issues: VERDICT.properties.issues,
  clock,
})
const CROSSREVIEW = job.crossreview || (job.mutate ? job.mutate.replace(/mutate\.py$/, 'crossreview.py') : '')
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
  { label: `validar cruzado · ronda ${round}`, phase: 'Validação', model: 'sonnet', effort: 'medium', schema: CROSS })
const crossLog = []

  const [content, output, cross] = await parallel([() => validate('content'), () => validate('output'), () => crossValidate()])
  const verdicts = { content, output }
  track(`validar conteúdo · ronda ${round}`, 'Validação', 'opus', content)
  track(`validar output · ronda ${round}`, 'Validação', 'sonnet', output)
  track(`validar cruzado · ronda ${round}`, 'Validação', cross && !cross.fallback ? cross.harness : 'sonnet', cross)
  tick(cross)
  tick(content); tick(output)

  // A missing verdict counts as unverified, never as a pass.
  const criteria = plan.criteria.map(c => {
    const v = verdicts[c.kind]
    const r = v && v.results.find(x => x.id === c.id)
    return { id: c.id, requirement: c.requirement, kind: c.kind, text: c.text, verdict: r ? r.verdict : 'unverified', evidence: r ? r.evidence : 'the validator returned no verdict' }
  })
  // The cross-model reviewer can only add a demonstrated failure; it never turns a failure into a pass.
  if (cross) for (const c of criteria) {
    const x = (cross.results || []).find(r => r.id === c.id)
    if (x && x.verdict === 'fail' && c.verdict !== 'fail') { c.verdict = 'fail'; c.evidence = `${c.evidence} | revisão cruzada (${cross.harness}): ${x.evidence}` }
  }
  if (cross) {
    crossLog.push({ round, harness: cross.harness, model: cross.model || '', fallback: !!cross.fallback, failed: (cross.results || []).filter(r => r.verdict === 'fail').map(r => r.id) })
    log(`Ronda ${round}: revisão cruzada por ${cross.fallback ? 'Claude (sem harness externo disponível)' : cross.harness}`)
  }
  const issues = [content, output].filter(Boolean).flatMap(v => v.issues).concat(cross ? (cross.issues || []).map(i => ({ ...i, where: `${i.where} (revisão cruzada)` })) : [])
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
  })

  // An implementer succeeds when everything its task covers passes on the first validation.
  // A fixer succeeds when nothing serious is left after it.
  const judge = (covered) => {
    const vs = criteria.filter(c => covered.includes(c.id)).map(c => c.verdict)
    return vs.includes('fail') ? false : vs.length && vs.every(v => v === 'pass') ? true : null
  }
  if (round === 1) agents.filter(a => a.role === 'Implementação' && a.ok === null).forEach(a => { a.ok = judge(a.covers) })
  if (pendingFix) { pendingFix.ok = !open.length ? true : content && output ? false : null; pendingFix = null }

  log(`Ronda ${round}/${MAX_ROUNDS}: ${criteria.length - failing.length}/${criteria.length} critérios passam · ${serious.length} defeito(s) grave(s)`)
  failing.forEach(c => log(`${c.verdict === 'fail' ? '✗' : '?'} ${c.id} (${c.requirement}) ${short(c.text)}`))
  serious.forEach(i => log(`! ${short(`${i.where}: ${i.problem}`)}`))
  scoreboard()

  if (!open.length) { status = 'passed'; break }

  plan.criteria.forEach(c => { failStreak[c.id] = failing.some(f => f.id === c.id) ? (failStreak[c.id] || 0) + 1 : 0 })
  const worst = Math.max(0, ...Object.values(failStreak))
  // After one fix attempt, so that everything not blocked gets fixed first.
  if (blocked.length && round > 1) { status = 'blocked'; break }
  if (specProblems.length && round > 1) { status = 'spec_conflict'; break }
  if (worst >= 4) { status = 'stalled'; break }
  if (round === MAX_ROUNDS) break

  // Only a validator went missing: validate again, there is nothing to fix.
  if (!(content && output) && !serious.length && !criteria.some(c => c.verdict === 'fail') && !(round === 1 && incomplete.length)) { previous = open; continue }

  const escalate = worst >= 2 || round >= 3
  previous = open
  changes = []
  blocked = []
  specProblems = []
  const fixLabel = `corrigir · ronda ${round}${escalate ? ' (Opus)' : ''}`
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
Do not weaken tests, checks or claims just to obtain a pass. If a defect is mistaken, leave the work as it is and explain why in the summary.`,
    { label: fixLabel, phase: 'Correção', model: escalate ? 'opus' : 'sonnet', schema: WORK })
  const f = track(fixLabel, 'Correção', escalate ? 'opus' : 'sonnet', fixed)
  if (fixed) { history[history.length - 1].fix = short(fixed.summary, 600); absorb(fixed); f.ok = null; pendingFix = f }
  else log(`Ronda ${round}: o agente de correção falhou, a validar de novo`)
}

if (blocked.length && status === 'max_rounds') status = 'blocked'

return {
  status,
  specPath: SPEC,
  planPath: PLAN_FILE,
  specChanges: plan.specChanges,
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
  qualityPath: QUALITY,
}
