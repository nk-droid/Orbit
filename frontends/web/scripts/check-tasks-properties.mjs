// Property test for the task outbox (spec task 16): any interleaving of enqueue, success, failure, lost response and final error.
import assert from 'node:assert/strict'
import fc from 'fast-check'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document']) globalThis[key] = dom.window[key]
Object.defineProperty(globalThis, 'localStorage', { value: dom.window.localStorage, configurable: true })
globalThis.orbitTaskAuth = { currentUser: { uid: 'alice' }, onAuthStateChanged() { return () => {} } }
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
  name: 'task-isolation', enforce: 'pre',
  resolveId(id, importer) { if (importer?.endsWith('/src/lib/tasks.ts') && id === './account') return '\0task-auth' },
  load(id) { if (id === '\0task-auth') return 'export const accountAuth=globalThis.orbitTaskAuth' },
}] })
const { TaskStore } = await server.ssrLoadModule('/src/lib/tasks.ts')
const device = { id: 'd', platform: 'web', displayName: 'Web', online: true, current: true, removed: false }
const checkpoint = (id, revision) => ({ id, kind: 'reminder_plan', title: 'Plan', summary: '', status: `s${revision}`, revision, lastEventSeq: revision, createdAt: '2026-11-20T09:00:00.000Z', updatedAt: `2026-11-20T09:${String(revision % 60).padStart(2, '0')}:00.000Z`, expiresAt: null,
  originDevice: device, lastActorDevice: device, focusDevice: null, steps: [{ id: `${id}-s`, position: 0, kind: 'checklist', title: 'Step', consequential: false, status: 'planned' }], approval: null })
const settle = (ms = 0) => new Promise(resolve => setTimeout(resolve, ms))
const op = fc.oneof(
  fc.record({ kind: fc.constant('create'), task: fc.integer({ min: 0, max: 2 }) }),
  fc.record({ kind: fc.constant('command'), task: fc.integer({ min: 0, max: 2 }) }),
  fc.record({ kind: fc.constant('pump'), outcomes: fc.array(fc.constantFrom('ok', 'ok', 'ok', 'drop', 'lost', 'final', 'busy', 'unavailable'), { minLength: 1, maxLength: 4 }) }),
)
async function run(ops) {
  localStorage.clear()
  const tasks = new Map(), responses = new Map(), applied = [], posts = [], resolved = new Set()
  const received = new Map() // task -> highest revision the client has been told about
  let script = []
  const enqueued = []
  const post = body => {
    posts.push(body.commandId)
    assert.equal(resolved.has(body.commandId), false, `command ${body.commandId} was sent after it was acknowledged`)
    const outcome = script.shift() ?? 'ok'
    if (outcome === 'drop') throw new Error('network down')
    if (outcome === 'unavailable') return { status: 503, json: {} }
    if (outcome === 'busy') return { status: 409, json: { detail: { code: 'task_busy' } } }
    if (outcome === 'final') { resolved.add(body.commandId); return { status: 409, json: { detail: { code: 'revision_conflict', message: 'x' } } } }
    let reply
    if (responses.has(body.commandId)) reply = { status: 200, json: { ...responses.get(body.commandId), replayed: true } }
    else {
      const current = tasks.get(body.taskId)
      if (body.type === 'create' ? current : !current || current.revision !== body.expectedRevision) { resolved.add(body.commandId); return { status: 409, json: { detail: { code: 'revision_conflict', message: 'x' } } } }
      const revision = (current?.revision ?? 0) + 1
      tasks.set(body.taskId, { revision }); applied.push([body.commandId, body.taskId])
      const stored = { task: checkpoint(body.taskId, revision), events: [], replayed: false }
      responses.set(body.commandId, stored); reply = { status: 200, json: stored }
    }
    if (outcome === 'lost') throw new Error('response lost')
    resolved.add(body.commandId)
    received.set(body.taskId, Math.max(received.get(body.taskId) ?? 0, reply.json.task.revision))
    return reply
  }
  const transport = async (method, path, body) => method === 'POST' ? post(body) : { status: 200, json: { items: [...tasks].map(([id, row]) => checkpoint(id, row.revision)) } }
  let n = 0
  const store = new TaskStore({ uid: 'alice', getIdToken: async () => 't' }, undefined, undefined, { transport, poll: false, random: () => `c${++n}`, backoff: () => 0.001 })
  const created = new Set()
  try {
    for (const step of ops) {
      if (step.kind === 'create' && !created.has(step.task)) {
        try { store.enqueue('create', `t${step.task}`, { title: 'x', steps: [] }, 'user'); created.add(step.task); enqueued.push(['create', `t${step.task}`, `c${n}`]) } catch { /* the task has a rejected change that must be resolved first */ }
      } else if (step.kind === 'command' && created.has(step.task)) {
        try { store.enqueue('set_step', `t${step.task}`, { stepId: 's', done: true }, 'user'); enqueued.push(['set_step', `t${step.task}`, `c${n}`]) } catch { /* blocked behind a rejected change */ }
      } else if (step.kind === 'pump') { script = [...step.outcomes]; await store.pump(); await settle(3) }
    }
    // The server becomes reachable: the outbox must drain on its own.
    script = []
    for (let i = 0; i < 40 && store.snapshot().outbox.some(command => !command.error && !blocked(store, command)); i++) { await store.pump(); await settle(3) }
    const left = store.snapshot().outbox
    // Convergence: only rejected commands, and the ones queued behind them, remain.
    for (const command of left) assert.ok(command.error || blocked(store, command), `command ${command.commandId} was never delivered`)
    // No command is ever lost: each is applied, rejected with a visible error, or still waiting behind a rejected one.
    for (const [, , id] of enqueued) assert.ok(applied.some(row => row[0] === id) || left.some(command => command.commandId === id) || resolved.has(id), `command ${id} disappeared`)
    // The server applied each command at most once, in the order it was enqueued for that task.
    assert.equal(new Set(applied.map(row => row[0])).size, applied.length, 'applied once')
    for (const task of ['t0', 't1', 't2']) {
      const order = enqueued.filter(row => row[1] === task).map(row => row[2]), got = applied.filter(row => row[1] === task).map(row => row[0])
      assert.deepEqual(got, order.filter(id => got.includes(id)), `FIFO order for ${task}`)
    }
    // Every command the client was told succeeded or failed left the outbox, and none is still waiting without a reason.
    for (const id of resolved) assert.equal(left.some(command => command.commandId === id && !command.error), false, `${id} was acknowledged but is still queued`)
    // What is shown equals the latest acknowledged checkpoint.
    for (const [task, revision] of received) {
      const shown = store.task(task)
      assert.ok(shown, `${task} is shown`)
      assert.equal(shown.revision, revision, `${task} shows the latest acknowledged revision`); assert.equal(shown.status, `s${revision}`)
    }
  } finally { store.stop() }
}
// A command is blocked when an earlier command for the same task was rejected.
function blocked(store, command) {
  const queue = store.snapshot().outbox.filter(row => row.taskId === command.taskId)
  return queue.slice(0, queue.indexOf(command)).some(row => row.error)
}
await fc.assert(fc.asyncProperty(fc.array(op, { minLength: 1, maxLength: 30 }), run), { numRuns: Number(process.env.ORBIT_PROPERTY_RUNS || 150) })
await server.close()
console.log('ORBIT_TASKS_PROPERTIES_CHECK success: for arbitrary sequences of enqueue, success, dropped request, lost response, busy, unavailable and final rejection, the outbox drains once the server is reachable, each command is applied once and never sent after acknowledgement, per-task order holds, and the card always shows the latest acknowledged checkpoint.')
