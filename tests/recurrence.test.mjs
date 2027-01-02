// Run with: node --test tests/*.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const src = readFileSync(new URL('../skills/factory/factory.js', import.meta.url), 'utf8')
const block = src.slice(src.indexOf('// recurrence:begin'), src.indexOf('// recurrence:end'))
assert.ok(block.length > 100, 'recurrence block not found in factory.js')
const { newLedger, trackFindings, sameFinding, fixedFindings } =
  new Function(`${block}\nreturn { newLedger, trackFindings, sameFinding, fixedFindings }`)()

const crit = (id) => ({ kind: 'criterion', id, text: `criterion ${id}` })
const issue = (where, problem, recurs) => ({ kind: 'issue', where, problem, ...(recurs ? { recurs } : {}) })

test('factory.js parses as a workflow script', () => {
  const AsyncFunction = Object.getPrototypeOf(async () => {}).constructor
  const body = src.replace(/^export const meta =/m, 'const meta =')
  assert.doesNotThrow(() => new AsyncFunction('args', 'agent', 'parallel', 'phase', 'log', 'budget', body))
})

test('a criterion that failed, passed after a fix, and failed again recurs', () => {
  const l = newLedger()
  assert.deepEqual(trackFindings(l, 1, [crit('C2')], { passed: ['C1'] }), [])
  assert.deepEqual(trackFindings(l, 2, [], { passed: ['C1', 'C2'] }), [])
  const r = trackFindings(l, 3, [crit('C2')], { passed: ['C1'] })
  assert.equal(r.length, 1)
  assert.equal(r[0].fid, 'C2')
  assert.equal(r[0].firstRound, 1)
  assert.equal(r[0].fixedIn, 2)
  assert.equal(r[0].recurredIn, 3)
})

test('a criterion that keeps failing is persistence, not recurrence', () => {
  const l = newLedger()
  trackFindings(l, 1, [crit('C1')])
  assert.deepEqual(trackFindings(l, 2, [crit('C1')]), [])
  assert.deepEqual(trackFindings(l, 3, [crit('C1')]), [])
})

test('an unverified round does not count as a fix', () => {
  const l = newLedger()
  trackFindings(l, 1, [crit('C1')])
  trackFindings(l, 2, [], { passed: [] })
  assert.deepEqual(trackFindings(l, 3, [crit('C1')]), [])
})

test('an issue reworded and with a different line number is the same finding', () => {
  const a = issue('src/parser.py:42', 'Empty input raises IndexError instead of returning an empty list')
  const b = issue('src/parser.py line 57', 'IndexError raised on empty input; should return an empty list')
  assert.ok(sameFinding(a, b))
  const l = newLedger()
  trackFindings(l, 1, [a])
  trackFindings(l, 2, [])
  const r = trackFindings(l, 3, [b])
  assert.equal(r.length, 1)
  assert.equal(r[0].fid, 'F1')
})

test('the cross review suffix does not change the place', () => {
  assert.ok(sameFinding(
    issue('README.md', 'Install command uses a package name that does not exist'),
    issue('README.md (cross review)', 'The install command references a package name that does not exist'),
  ))
})

test('different defects are not the same finding', () => {
  assert.ok(!sameFinding(issue('src/parser.py', 'Empty input raises IndexError'), issue('src/parser.py', 'Dates are printed in the wrong timezone')))
  assert.ok(!sameFinding(issue('src/parser.py', 'Empty input raises IndexError'), issue('src/cli.py', 'Empty input raises IndexError')))
  assert.ok(!sameFinding(crit('C1'), crit('C2')))
  assert.ok(!sameFinding(crit('C1'), issue('C1', 'criterion C1')))
})

test('an issue is not marked fixed in a round where a validator did not report', () => {
  const l = newLedger()
  trackFindings(l, 1, [issue('app.js', 'Crashes when the config file is missing')])
  trackFindings(l, 2, [], { complete: false })
  assert.deepEqual(trackFindings(l, 3, [issue('app.js', 'Crashes when the config file is missing')]), [])
})

test('the reviewer can link a recurrence the wording check would miss', () => {
  const l = newLedger()
  trackFindings(l, 1, [issue('db/schema.sql', 'Foreign key on orders.customer_id is missing')])
  trackFindings(l, 2, [])
  assert.match(fixedFindings(l)[0], /^F1: db\/schema\.sql/)
  const r = trackFindings(l, 3, [issue('migrations/002.sql', 'Orders can reference deleted customers', 'F1')])
  assert.equal(r.length, 1)
  assert.equal(r[0].fid, 'F1')
})

test('a new defect in a later round is not a recurrence', () => {
  const l = newLedger()
  trackFindings(l, 1, [issue('a.py', 'Off by one in the page count')])
  trackFindings(l, 2, [])
  assert.deepEqual(trackFindings(l, 3, [issue('b.py', 'Totals ignore refunds')]), [])
})
