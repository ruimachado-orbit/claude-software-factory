export const meta = {
  name: 'factory-evals',
  description: 'Runs the factory on fixed tasks, each trial in its own clean folder',
  phases: [{ title: 'Spec' }, { title: 'Plan' }, { title: 'Implement' }, { title: 'Validate' }, { title: 'Fix' }],
}
const job = typeof args === 'string' ? JSON.parse(args) : args
log(`${job.trials.length} trial(s) of factory ${job.version}`)
const out = await parallel(job.trials.map(t => async () => {
  let r
  try { r = await workflow({ scriptPath: t.factory || job.factory }, t.args) } catch (e) { r = { status: 'error', reason: String(e && e.message || e) } }
  log(`${t.id}: ${r.status}`)
  return { id: t.id, status: r.status, reason: r.reason || '', rounds: (r.history || []).length, blindBuilds: (r.blindBuilds || []).length, crossModel: (r.crossModel || []).map(c => c.harness) }
}))
return { batch: job.batch, trials: out.map((r, i) => r || { id: job.trials[i].id, status: 'error', reason: 'no result', rounds: 0 }) }
