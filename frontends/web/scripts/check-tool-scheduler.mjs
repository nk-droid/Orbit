// Parallel tool calls on the web (spec: .kiro/specs/parallel-tools): replays shared/fixtures/tool-scheduler.json through the
// real scheduler and the approval-group vectors in shared/fixtures/voice-approval.json through the real ApprovalGroup.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
const vectors = JSON.parse(await readFile('../../shared/fixtures/tool-scheduler.json'))
const approval = JSON.parse(await readFile('../../shared/fixtures/voice-approval.json'))
const confirmations = JSON.parse(await readFile('../../shared/config/confirmations.json'))
const parallel = JSON.parse(await readFile('../../shared/config/parallel.json'))
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
try {
  const { runBatch, toolClass, budgetedTools, trimForModel, CLIENT_CALLS } = await server.ssrLoadModule('/src/lib/tool-scheduler.ts')
  const { cardCommand } = await server.ssrLoadModule('/src/lib/voice-approval.ts')
  const { ApprovalGroup, groupPrompt, groupKey } = await server.ssrLoadModule('/src/lib/approval-group.ts')
  assert.equal(CLIENT_CALLS, parallel.clientCalls)
  for (const [name, kind] of Object.entries(parallel.tools)) assert.equal(toolClass(name), kind, name)
  // ---- scheduler vectors ----
  const unit = vectors.unitMs
  for (const vector of vectors.cases) {
    const started = Date.now(), starts = [], running = { parallel: 0, ordered: 0 }, peak = { parallel: 0, ordered: 0 }
    let alive = true
    if (vector.switchAfterUnits) setTimeout(() => { alive = false }, vector.switchAfterUnits * unit)
    const results = await runBatch(vector.calls, async call => {
      if (call.outcome === 'cancelled') return { id: call.id, status: 'cancelled' }
      const kind = toolClass(call.name)
      starts.push(call.id); running[kind]++; peak[kind] = Math.max(peak[kind], running[kind])
      try {
        await sleep(call.units * unit)
        if (call.outcome === 'throw') throw Error('boom')
        return { id: call.id, status: call.outcome === 'error' ? 'error' : 'ok' }
      } finally { running[kind]-- }
    }, call => ({ id: call.id, status: 'error' }), { alive: () => alive })
    const elapsed = (Date.now() - started) / unit
    if (vector.expect.dropped) { assert.equal(results, null, `${vector.name}: late results are dropped`); continue }
    assert.deepEqual(results.map(row => row.id), vector.expect.responses, `${vector.name}: request order`)
    assert.deepEqual(results.map(row => row.status), vector.expect.statuses, `${vector.name}: statuses`)
    assert.equal(peak.parallel, vector.expect.parallelPeak, `${vector.name}: parallel peak`)
    assert.ok(peak.ordered <= 1, `${vector.name}: ordered calls never overlap`)
    const orderedIds = new Set(vector.calls.filter(call => toolClass(call.name) === 'ordered' && call.outcome !== 'cancelled').map(call => call.id))
    assert.deepEqual(starts.filter(id => orderedIds.has(id)), vector.expect.orderedStarts, `${vector.name}: ordered start order`)
    if (vector.expect.maxUnits) assert.ok(elapsed <= vector.expect.maxUnits, `${vector.name}: ${elapsed.toFixed(1)} units > ${vector.expect.maxUnits}`)
    if (vector.expect.minUnits) assert.ok(elapsed >= vector.expect.minUnits - 0.5, `${vector.name}: ${elapsed.toFixed(1)} units < ${vector.expect.minUnits}`)
  }
  for (const row of vectors.budget) assert.deepEqual([...budgetedTools(row.calls.map(name => ({ name })))].sort(), [...row.trimmed].sort(), `budget for ${row.calls.join(',')}`)
  for (const row of vectors.trim) {
    const trimmed = trimForModel(row.tool, { card: { markdown: 'x'.repeat(row.length) }, list: ['y'.repeat(row.length)] })
    assert.equal(trimmed.card.markdown.length, row.expectLength, `trim ${row.tool} ${row.length}`); assert.equal(trimmed.list[0].length, row.expectLength)
  }
  // ---- approval groups ----
  assert.equal(approval.group.max, parallel.group.max)
  for (const vector of approval.group.cases) {
    const fails = new Set(vector.fails ?? []), decided = []
    const actions = { approve: async (member, via) => { if (fails.has(member.id)) throw Error('review_changed'); decided.push(['approve', groupKey(member), via]) }, reject: async member => { decided.push(['reject', groupKey(member)]) } }
    const group = new ApprovalGroup(Object.fromEntries(Object.keys(confirmations.sources).map(source => [source, actions])))
    let prompt, decision, refused = []
    for (const stepRow of vector.steps) {
      if (stepRow.add) { if (!group.add(stepRow.add)) refused.push(groupKey(stepRow.add)); prompt = group.prompt() }
      else if (stepRow.turn) group.seal()
      else if (stepRow.hear) decision = await group.hear(stepRow.hear, stepRow.via)
      else if (stepRow.approveAll) await group.approveAll()
      else if (stepRow.rejectAll) await group.rejectAll()
    }
    const view = group.view(), keys = state => view.entries.filter(entry => entry.state === state).map(groupKey)
    for (const state of ['approved', 'rejected', 'failed', 'pending']) assert.deepEqual(keys(state), vector.expect[state], `${vector.name}: ${state}`)
    if ('decision' in vector.expect) assert.equal(decision, vector.expect.decision, `${vector.name}: decision`)
    if ('prompt' in vector.expect) assert.equal(prompt, vector.expect.prompt, `${vector.name}: prompt`)
    if (vector.expect.members) assert.deepEqual(view.entries.map(groupKey), vector.expect.members, `${vector.name}: members`)
    if (vector.expect.older) assert.deepEqual(view.older.map(groupKey), vector.expect.older, `${vector.name}: older`)
    if (vector.expect.refused) assert.deepEqual(refused, vector.expect.refused, `${vector.name}: refused`)
    for (const row of decided) if (row[0] === 'approve' && view.entries.find(entry => groupKey(entry) === row[1])?.voice === false) assert.equal(row[2], 'card', 'members without spoken approval are only approved by a tap')
  }
  // ---- card commands ----
  for (const row of approval.phrases.vectors) assert.equal(cardCommand(row.text), row.expect, `phrase ${JSON.stringify(row.text)}`)
  for (const [command, list] of Object.entries(confirmations.phrases)) if (Array.isArray(list)) for (const phrase of list) assert.equal(cardCommand(phrase), command, phrase)
  console.log(`ORBIT_WEB_TOOL_SCHEDULER_CHECK success: ${vectors.cases.length} scheduler vectors (parallel lane capped at ${CLIENT_CALLS}, ordered lane in order, request-order responses, dropped late results), ${vectors.budget.length + vectors.trim.length} budget vectors and ${approval.group.cases.length} approval-group vectors and ${approval.phrases.vectors.length} card-command phrases.`)
} finally { await server.close() }
