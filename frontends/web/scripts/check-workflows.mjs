// Replays the backend's recorded workflow contract through the real store and cards, with isolated identity and network.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'

const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'Element', 'Node', 'Event']) globalThis[key] = dom.window[key]
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const auth = { currentUser: { uid: 'alice' } }
globalThis.orbitWorkflowAuth = auth
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
  name: 'workflow-isolation', enforce: 'pre',
  resolveId(id, importer) { if (id === './account' && (importer?.endsWith('/src/lib/workflows.ts') || importer?.endsWith('/src/lib/browser-session.ts'))) return '\0workflow-auth' },
  load(id) { if (id === '\0workflow-auth') return 'export const accountAuth=globalThis.orbitWorkflowAuth' },
}] })
const contract = JSON.parse(await readFile('../../shared/fixtures/workflow-contract.json'))
const step = name => contract.steps.find(row => row.name === name)
const PRIVATE = ['Alice Example', 'alice@example.org']
const requests = []
let routes = []
const originalFetch = globalThis.fetch
globalThis.fetch = async (url, options) => {
  const body = options.body ? JSON.parse(options.body) : undefined
  requests.push({ url, body, method: options.method, headers: options.headers })
  const match = routes.find(([method, pattern]) => method === options.method && (typeof pattern === 'string' ? url === pattern : pattern.test(url)))
  if (!match) throw Error(`Unexpected request ${options.method} ${url}`)
  const row = step(match[2])
  return { ok: row.status === 200, status: row.status, json: async () => row.response }
}
const settle = () => new Promise(resolve => setTimeout(resolve, 20))
const container = document.getElementById('root'), root = createRoot(container)
try {
  const { WorkflowStore, modelDraft } = await server.ssrLoadModule('/src/lib/workflows.ts')
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const { describeAction } = await server.ssrLoadModule('/src/lib/browser-session.ts')
  const { WorkflowDraftCard, WorkflowRunCard } = await server.ssrLoadModule('/src/app/WorkflowCards.tsx')
  const cards = new TaskCardStore()
  const deviceCalls = []
  const store = new WorkflowStore({ uid: 'alice', getIdToken: async () => 'firebase-only' }, cards, args => { deviceCalls.push(args); return { status: 'requires_tap' } })

  // The assistant can't save, approve, choose or enter private values: rejected locally, nothing reaches the network.
  for (const args of [{ operation: 'save', draftId: 'x' }, { operation: 'approve' }, { operation: 'choose', runId: 'x' }, { operation: 'values' },
    { operation: 'run', workflow: 'x', digest: 'f'.repeat(64) }, { operation: 'update_draft', expectedRevision: 1 }, { operation: 'skip_item' }]) {
    const before = requests.length
    assert.equal((await store.tool(args)).status, 'error', JSON.stringify(args))
    assert.equal(requests.length, before, `rejected locally: ${JSON.stringify(args)}`)
  }
  for (const kind of ['workflow_draft', 'workflow_run', 'workflows']) assert.equal(cards.present({ kind, title: 'Forged', body: 'x' }).status, 'error', 'show_task_card cannot forge workflow cards')

  // Saving a session as a draft: the assistant gets no digest; the trusted card gets the owner view.
  const draftModel = step('draft_from_session').response, draftCard = step('draft_card').response
  routes = [['POST', '/api/workflows/drafts', 'draft_from_session'], ['GET', `/api/workflows/drafts/${draftModel.id}`, 'draft_card']]
  const { Outcomes } = await server.ssrLoadModule('/src/lib/outcomes.ts'), { savedSummary } = await server.ssrLoadModule('/src/lib/workflows.ts')
  const told = []; store.outcomes = new Outcomes(); store.outcomes.subscribe(note => told.push(note))
  const drafted = await store.tool({ operation: 'draft_from_session', name: 'Apply to form' })
  assert.equal(drafted.status, 'draft'); assert.equal('digest' in drafted.draft, false)
  assert.deepEqual(drafted.draft, modelDraft(draftModel))
  assert.ok(cards.snapshot().some(card => card.kind === 'workflow_draft' && card.workflowRef === draftModel.id))
  for (const value of PRIVATE) assert.equal(JSON.stringify(drafted).includes(value), false, 'no private value reaches the assistant')

  await act(async () => { root.render(createElement(WorkflowDraftCard, { store, draftId: draftModel.id })) })
  const text = container.textContent
  for (const capability of draftCard.definition.scope.capabilities) assert.ok(text.includes(capability), `card lists capability ${capability}`)
  for (const site of draftCard.definition.scope.sites) assert.ok(text.includes(site), `card lists site ${site}`)
  const marked = draftCard.effects.filter(row => row.effect === 'consequential')
  assert.ok(marked.length >= 1 && (text.match(/Needs approval/g) || []).length === marked.length, 'every consequential mark is shown')
  for (const param of draftCard.definition.parameters) assert.ok(text.includes(param.label), `input ${param.label} is listed`)
  assert.ok(text.includes('private, saved encrypted'))
  for (const value of PRIVATE) assert.equal(text.includes(value), false, 'the draft card never shows private values')

  // Save posts the digest of the version the card shows.
  routes = [['POST', `/api/workflows/drafts/${draftModel.id}/save`, 'save'], ['GET', '/api/workflows', 'list']]
  const saveButton = [...container.querySelectorAll('button')].find(b => b.textContent === 'Save workflow')
  await act(async () => { saveButton.click(); await settle() })
  const save = requests.find(r => r.url.endsWith('/save'))
  assert.equal(save.body.digest, draftCard.digest); assert.equal(save.body.via, 'card')
  assert.equal(save.headers.Authorization, 'Bearer firebase-only')
  // Orbit is told once that the save happened, in the same words as on the other clients, and the card says how to run it.
  assert.equal(savedSummary('client call'), 'Save the workflow “client call”. They can say “run client call” to use it.')
  assert.equal(told.length, 1); assert.ok(told[0].speak && told[0].text.includes(savedSummary(draftCard.definition.name)), told[0].text)
  // The model's next call can ask about the draft the yes just saved. It hears the fact, without a request or an error.
  for (const args of [{ operation: 'status', draftId: draftModel.id }, { operation: 'status', runId: draftModel.id }, { operation: 'update_draft', draftId: draftModel.id, changesJson: '[]' }]) {
    const before = requests.length, answer = await store.tool(args)
    assert.equal(answer.status, 'saved'); assert.equal(answer.workflow, draftCard.definition.name); assert.equal(requests.length, before)
  }
  await act(async () => { root.render(createElement(WorkflowDraftCard, { store, draftId: draftModel.id })) })
  assert.ok(container.textContent.includes(`Saved. Say “run ${draftCard.definition.name}” to use it.`), container.textContent)
  assert.equal(store.snapshot().workflows.length, step('list').response.workflows.length)
  await act(async () => { root.render(null) })

  // One command runs it; the run card shows the batch review the backend returned.
  const started = step('run_waiting_batch').response.run, batch = step('batch').response
  routes = [['POST', '/api/workflows/runs/start', 'run_waiting_batch'], ['GET', `/api/browser/batches/${batch.id}`, 'batch'],
    ['POST', `/api/browser/batches/${batch.id}/approve`, 'batch_approved'], ['GET', `/api/workflows/runs/${started.id}`, 'run_waiting_submit'],
    ['GET', /\/api\/browser\/actions\//, 'submit_action'], ['GET', '/api/workflows/runs', 'run_waiting_submit'], ['GET', '/api/workflows/device-steps', 'list']]
  for (const bad of [{ operation: 'run', workflow: '\u200b\u3164', paramsJson: '{}' }, { operation: 'run', workflow: 'x', paramsJson: '[1]' }]) { const refused = await store.tool(bad); assert.equal(refused.status, 'error'); assert.ok(!/paramsJson|workflow is required|argumentsJson/.test(refused.error), refused.error) }
  const ran = await store.tool({ operation: 'run', workflow: 'apply to form', paramsJson: '{}' })
  assert.equal(ran.status, 'started'); assert.equal(ran.run.status, 'waiting_approval')
  const runStart = requests.find(r => r.url.endsWith('/runs/start'))
  assert.match(runStart.body.operationId, /^[a-f0-9-]{36}$/); assert.ok(runStart.body.timezone)
  for (const value of PRIVATE) assert.equal(JSON.stringify(ran).includes(value), false, 'run results carry no private values')

  await act(async () => { root.render(createElement(WorkflowRunCard, { store, runId: started.id })) })
  for (const action of batch.actions) assert.ok(container.textContent.includes(describeAction(action)), 'the card shows each field it will fill')
  const approveAll = [...container.querySelectorAll('button')].find(b => b.textContent === 'Approve all')
  await act(async () => { approveAll.click(); await settle() })
  const approval = requests.find(r => r.url.endsWith(`/batches/${batch.id}/approve`))
  assert.equal(approval.body.digest, batch.digest); assert.equal(approval.body.via, 'card')
  assert.equal(store.snapshot().runs[started.id].waiting.path, 's3')
  assert.ok(container.textContent.includes(describeAction(step('submit_action').response.action)), 'the Submit step gets its own approval')
  assert.ok(container.textContent.includes('Cancel run'))
  await act(async () => { root.render(null) })

  // Backend refusals pass through to the assistant with their codes.
  routes = [['POST', `/api/workflows/runs/${started.id}/answer`, 'answer_private_refused']]
  const refused = await store.tool({ operation: 'answer', runId: started.id, param: 'email', value: 'x@y.example' })
  assert.equal(refused.status, 'error'); assert.equal(refused.code, 'card_only')

  // Local actions feed the trace (metadata only); other tools don't.
  routes = [['POST', '/api/workflows/trace', 'list']]
  const before = requests.length
  store.report('show_task_card', { kind: 'note', title: 'Plants', body: 'Water them' }, { status: 'displayed' })
  store.report('open_chrome', { action: 'open', url: 'https://notes.example/' }, { status: 'requires_tap' })
  store.report('browse_web', { operation: 'navigate', url: 'https://x.example/' }, { status: 'ok' })
  store.report('show_task_card', { kind: 'note', title: 'x', body: 'y' }, { status: 'error' })
  await settle()
  const traced = requests.slice(before).map(r => r.body)
  assert.deepEqual(traced.map(row => `${row.capability}:${row.op}`), ['cards:note', 'device:open_chrome'])

  // Responses after an account switch never update trusted state.
  auth.currentUser = { uid: 'bob' }
  assert.equal((await store.tool({ operation: 'list' })).status, 'error')
  auth.currentUser = { uid: 'alice' }
  store.stop()
  assert.equal(deviceCalls.length, 0)
  console.log('ORBIT_WORKFLOWS_CHECK success: contract replay, model cannot save/approve/choose or forge cards, draft card lists capabilities, sites and approval marks, digest-bound save and batch approval, private values masked, trace reporting and account isolation passed.')
} finally { await act(async () => root.unmount()); globalThis.fetch = originalFetch; await server.close(); dom.window.close() }
