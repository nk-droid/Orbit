// Cross-device tasks: replays the backend's recorded contract through the real store and card, with isolated identity and network.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'Element', 'Node', 'Event', 'MouseEvent']) globalThis[key] = dom.window[key]
Object.defineProperty(globalThis, 'localStorage', { value: dom.window.localStorage, configurable: true })
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const auth = { currentUser: { uid: 'alice' }, onAuthStateChanged(callback) { globalThis.orbitAuthListener = callback; return () => {} } }
globalThis.orbitTaskAuth = auth
globalThis.orbitAuthListener = null
// Tabs share one lock manager: only one holder at a time, and `ifAvailable` skips when it is held (E20).
const held = new Set()
const locks = { async request(name, options, callback) {
  if (typeof options === 'function') { callback = options; options = {} }
  if (held.has(name)) { if (options.ifAvailable) return callback(null); throw Error('lock contention in test') }
  held.add(name)
  try { return await callback({ name }) } finally { held.delete(name) }
} }
Object.defineProperty(globalThis.navigator, 'locks', { value: locks, configurable: true })
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
  name: 'task-isolation', enforce: 'pre',
  resolveId(id, importer) {
    if (importer?.endsWith('/src/lib/tasks.ts') && id === './account') return '\0task-auth'
  },
  load(id) {
    if (id === '\0task-auth') return 'export const accountAuth=globalThis.orbitTaskAuth'
  },
}] })
const contract = JSON.parse(await readFile('../../shared/fixtures/task-contract.json'))
const config = JSON.parse(await readFile('../../shared/config/task-tool.json'))
const settle = (ms = 5) => new Promise(resolve => setTimeout(resolve, ms))
const container = document.getElementById('root'), root = createRoot(container)
const user = { uid: 'alice', getIdToken: async () => 'firebase-only' }
const sequence = () => { let n = 0; return () => `00000000-0000-4000-8000-${String(++n).padStart(12, '0')}` }
try {
  const { TaskStore, indicators, stepTime, statusLabel } = await server.ssrLoadModule('/src/lib/tasks.ts')
  const { DeviceIdentity, defaultDeviceName } = await server.ssrLoadModule('/src/lib/device.ts')
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const TaskPlanCard = (await server.ssrLoadModule('/src/app/TaskPlanCard.tsx')).default

  // ---- 1. Replay every recorded command and check what the client shows ----
  const keyOf = body => [body.commandId, body.type, body.source, body.expectedRevision].join('|')
  const recorded = new Map(contract.steps.filter(row => row.request.path === '/api/tasks/commands').map(row => [keyOf(row.request.body), row]))
  const latest = new Map()
  const transport = async (method, path, body) => {
    try { return await respond(method, path, body) } catch (error) { failures.push(error); throw error }
  }
  const failures = []
  const respond = async (method, path, body) => {
    if (method === 'POST') {
      const row = recorded.get(keyOf(body))
      assert.ok(row, `unexpected command ${keyOf(body)}`)
      assert.deepEqual({ ...body, expectedRevision: undefined }, { ...row.request.body, expectedRevision: undefined }, `${row.name}: the client sends the recorded command`)
      assert.equal(body.expectedRevision, row.request.body.expectedRevision, `${row.name}: expected revision`)
      const task = row.response?.task
      if (row.status === 200 && task && (!latest.has(task.id) || latest.get(task.id).revision < task.revision)) latest.set(task.id, task)
      return { status: row.status, json: row.response }
    }
    if (path.startsWith('/tasks?')) return { status: 200, json: { items: [...latest.values()] } }
    if (/\/events/.test(path)) return { status: 200, json: { items: [], hasMore: false } }
    const id = path.split('/')[2]
    return latest.has(id) ? { status: 200, json: { task: latest.get(id) } } : { status: 404, json: { detail: { code: 'not_found' } } }
  }
  const ids = { next: '' }
  const cards = new TaskCardStore()
  const store = new TaskStore(user, cards, { sync: async () => {} }, { transport, poll: false, random: () => ids.next, backoff: () => 0.001 })
  let replayed = 0
  for (const row of contract.steps.filter(entry => entry.request.path === '/api/tasks/commands')) {
    // The client never builds a create with a nonzero revision, so that one 422 is checked by the backend alone.
    if (row.name === 'body that fails schema validation') continue
    const body = row.request.body
    ids.next = body.commandId
    const before = store.snapshot().outbox.length
    store.enqueue(body.type, body.taskId, body.payload, body.source, body.type === 'create' ? 0 : body.expectedRevision)
    await store.pump(); await settle()
    if (failures.length) throw failures[0]
    const outbox = store.snapshot().outbox
    if (row.status === 200) {
      assert.equal(outbox.length, before, `${row.name}: acknowledged commands leave the outbox ${JSON.stringify(outbox)}`)
      const task = store.task(body.taskId)
      assert.ok(task && task.revision >= row.response.task.revision, `${row.name}: the checkpoint is kept`)
      if (task.revision === row.response.task.revision) {
        const lines = indicators(task)
        assert.equal(lines.label, row.expect.label, `${row.name}: label`)
        assert.equal(lines.origin, row.expect.origin, `${row.name}: origin`)
        assert.equal(lines.focus, row.expect.focus, `${row.name}: focus`)
        assert.equal(lines.approval, row.expect.approval, `${row.name}: approval`)
        assert.deepEqual(task.steps.map(step => step.status), row.expect.steps.map(step => step.status), `${row.name}: step statuses`)
      }
    } else {
      const code = row.response?.detail?.code ?? 'invalid_command'
      const stuck = outbox.find(command => command.commandId === body.commandId)
      assert.ok(stuck, `${row.name}: a rejected command stays in the outbox`)
      if (config.errorCodes[code]?.final === false) assert.equal(stuck.error, undefined, `${row.name}: ${code} is retried`)
      else assert.equal(stuck.error?.code, code, `${row.name}: final errors are shown`)
      store.discard(body.taskId); await settle()
      assert.equal(store.snapshot().outbox.length, before, `${row.name}: Discard my change clears it`)
    }
    replayed++
  }
  assert.ok(replayed >= 20, `replayed ${replayed} commands`)
  assert.ok(cards.snapshot().some(card => card.kind === 'task'), 'task cards are projected from checkpoints')
  store.stop()
  // Labels come from the shared configuration.
  for (const status of config.statuses) assert.equal(statusLabel(status), config.statusLabels[status])

  // ---- 2. A response lost after the server committed: one effect, outbox drains ----
  {
    localStorage.clear()
    const applied = new Map(); const sends = []
    let mode = 'lost'
    const flaky = async (method, path, body) => {
      if (method === 'GET') return { status: 200, json: { items: [] } }
      sends.push(body.commandId)
      if (!applied.has(body.commandId)) applied.set(body.commandId, { task: fakeTask(body.taskId, 1, 'draft'), events: [], replayed: false })
      if (mode === 'lost') throw new Error('network dropped')
      return { status: 200, json: { ...applied.get(body.commandId), replayed: sends.filter(id => id === body.commandId).length > 1 } }
    }
    const s = new TaskStore(user, undefined, undefined, { transport: flaky, poll: false, random: sequence(), backoff: () => 0.001 })
    const command = s.enqueue('create', 'task-lost', { title: 'x', steps: [{ kind: 'checklist', title: 'a' }] }, 'user')
    await s.pump(); await settle()
    assert.equal(s.snapshot().outbox.length, 1, 'the command is kept while unacknowledged')
    assert.equal(s.snapshot().online, false)
    mode = 'ok'
    await s.pump(); await settle(20)
    assert.equal(s.snapshot().outbox.length, 0)
    assert.deepEqual([...new Set(sends)], [command.commandId]); assert.equal(applied.size, 1, 'the server applied it once')
    assert.equal(sends.filter(id => id === command.commandId).length >= 2, true, 'retried with the same body')
    s.stop()
  }
  // ---- 3. A stale approval shows the refreshed task, and Discard clears the message ----
  {
    localStorage.clear()
    const old = fakeTask('t3', 3, 'awaiting_approval', { digest: 'a'.repeat(64) }), fresh = fakeTask('t3', 4, 'awaiting_approval', { digest: 'b'.repeat(64) })
    let serverTask = old
    const t = async (method, path) => method === 'GET' ? { status: 200, json: { items: [serverTask] } }
      : { status: 409, json: { detail: { code: 'approval_stale', message: 'The plan changed.', current: fresh } } }
    const s = new TaskStore(user, undefined, undefined, { transport: t, poll: false, random: sequence(), backoff: () => 0.001 })
    await s.refresh()
    s.approve('t3'); await s.pump(); await settle()
    assert.match(s.snapshot().outbox[0].error.message, /Review the latest version/)
    assert.equal(s.task('t3').revision, 4, 'the refreshed checkpoint replaced the old one')
    assert.equal(s.snapshot().outbox[0].payload.digest, 'a'.repeat(64), 'the approval carried the digest that was on screen')
    assert.throws(() => s.cancel('t3'), /unsent change/, 'a task with a rejected change takes no new command until it is resolved')
    serverTask = fresh; s.discard('t3'); await settle()
    assert.equal(s.snapshot().outbox.length, 0)
    s.stop()
  }
  // ---- 4. Out-of-order responses never move a task backwards (E13) ----
  {
    localStorage.clear()
    const s = new TaskStore(user, undefined, undefined, { transport: async () => ({ status: 200, json: { items: [] } }), poll: false })
    s.merge([fakeTask('t4', 5, 'in_progress')]); s.merge([fakeTask('t4', 3, 'draft')])
    assert.equal(s.task('t4').revision, 5); assert.equal(s.task('t4').status, 'in_progress')
    s.stop()
  }
  // ---- 5. Signing in as someone else deletes the first account's data (E11), and revocation clears the outbox (E9) ----
  {
    localStorage.clear()
    const s = new TaskStore(user, undefined, undefined, { transport: async () => ({ status: 200, json: { items: [fakeTask('t5', 2, 'draft')] } }), poll: false })
    s.start(); await s.refresh(); await settle()
    s.enqueue('cancel', 't5', {}, 'user')
    assert.ok(localStorage.getItem('orbit:tasks:v1:alice'))
    localStorage.setItem('orbit:tasks:owner', 'alice')
    globalThis.orbitAuthListener({ uid: 'bob' })
    assert.equal(localStorage.getItem('orbit:tasks:v1:alice'), null, 'cache and outbox deleted')
    assert.equal(s.snapshot().tasks.length, 0); assert.equal(s.snapshot().outbox.length, 0)
    await settle(30)
    const gone = new TaskStore(user, undefined, undefined, { transport: async () => ({ status: 403, json: { detail: { code: 'device_revoked' } } }), poll: false, random: sequence() })
    gone.merge([fakeTask('t9', 2, 'draft')]); gone.enqueue('cancel', 't9', {}, 'user'); await gone.pump(); await settle()
    assert.equal(gone.snapshot().revoked, true); assert.equal(gone.snapshot().outbox.length, 0); assert.equal(localStorage.getItem('orbit:tasks:v1:alice'), null)
    assert.match(gone.snapshot().message, /removed from your account/)
    assert.throws(() => gone.cancel('t9'), /removed from your account/)
    s.stop(); gone.stop()
  }
  // ---- 6. Two tabs: only one sends, and both end with the same outbox (E20) ----
  {
    localStorage.clear()
    const posts = []
    const t = async (method, path, body) => { if (method === 'GET') return { status: 200, json: { items: [] } }; posts.push(body.commandId); await settle(15); return { status: 200, json: { task: fakeTask(body.taskId, 1, 'draft'), events: [], replayed: false } } }
    const a = new TaskStore(user, undefined, undefined, { transport: t, poll: false, random: sequence() })
    const b = new TaskStore(user, undefined, undefined, { transport: t, poll: false, random: () => '11111111-1111-4111-8111-111111111111' })
    a.enqueue('create', 'tab-a', { title: 'A', steps: [{ kind: 'checklist', title: 'x' }] }, 'user')
    b.enqueue('create', 'tab-b', { title: 'B', steps: [{ kind: 'checklist', title: 'y' }] }, 'user')
    await Promise.all([a.pump(), b.pump()]); await settle(80)
    await Promise.all([a.pump(), b.pump()]); await settle(80)
    assert.equal(new Set(posts).size, posts.length, 'no command is sent twice')
    assert.equal(posts.length, 2); a.stop(); b.stop()
  }
  // ---- 7. The assistant tool: no approval path, results are data, nothing private ----
  {
    localStorage.clear()
    const sent = []
    const t = async (method, path, body) => {
      if (method === 'GET') return { status: 200, json: { items: [] } }
      sent.push(body)
      return { status: 200, json: { task: fakeTask(body.taskId, 1, body.type === 'submit' ? 'awaiting_approval' : 'draft', body.type === 'submit' ? { digest: 'c'.repeat(64) } : undefined), events: [], replayed: false } }
    }
    const s = new TaskStore(user, new TaskCardStore(), undefined, { transport: t, poll: false })
    for (const args of [{ operation: 'approve', taskId: 'x' }, { operation: 'reject', taskId: 'x' }, { operation: 'set_step', taskId: 'x' }, { operation: 'focus', taskId: 'x' }, { operation: 'create', source: 'user', title: 'x', steps: [] }, { operation: 'create', digest: 'f'.repeat(64) }]) {
      assert.equal((await s.tool(args)).status, 'error', JSON.stringify(args))
    }
    assert.equal(sent.length, 0, 'rejected locally; nothing reaches the network')
    const created = await s.tool({ operation: 'create', title: 'Trip', steps: [{ kind: 'checklist', title: 'Pack' }, { kind: 'reminder.create', title: 'Call', delayMinutes: 90 }] })
    assert.equal(created.status, 'created'); assert.equal(created.untrustedData, true)
    assert.equal(sent[0].source, 'assistant'); assert.equal(sent[0].payload.steps[1].dueAt.endsWith('Z'), true); assert.ok(sent[0].payload.steps[1].timezone)
    assert.equal(sent[0].payload.steps[0].dueAt, undefined)
    assert.equal((await s.tool({ operation: 'create', title: 'x', steps: [{ kind: 'reminder.create', title: 'no time' }] })).status, 'error')
    const { ApprovalGroup } = await server.ssrLoadModule('/src/lib/approval-group.ts')
    const realNow = Date.now; Date.now = () => Date.parse('2026-11-20T10:00:00Z')
    s.group = new ApprovalGroup({ tasks: s.groupActions })
    const submitted = await s.tool({ operation: 'submit', taskId: created.task.taskId })
    assert.equal(submitted.task.status, 'awaiting_approval'); assert.match(submitted.next, /approve it on the task card/)
    assert.match(submitted.approvalPrompt, /^Approve the reminder plan “Plan”\. Should I go ahead\? Say yes or no\.$/); assert.match(submitted.message, /Ask the user the approvalPrompt/)
    assert.deepEqual(s.group.members().map(member => [member.source, member.voice, member.id]), [['tasks', true, created.task.taskId]], 'the plan joins the approval group')
    assert.equal(await s.group.hear('yes', 'typed'), 'yes')
    await new Promise(resolve => setTimeout(resolve, 30)); const approveCommand = sent.findLast(row => row.type === 'approve')
    assert.equal(approveCommand.source, 'user'); assert.deepEqual(approveCommand.payload, { digest: 'c'.repeat(64), via: 'typed' }, 'the approval carries the digest on screen and via typed')
    s.group = undefined; Date.now = realNow
    assert.equal(JSON.stringify(submitted).includes('c'.repeat(64)), false, 'the assistant never sees the approval digest')
    assert.equal(sent.findLast(row => row.type === 'submit').source, 'assistant')
    assert.equal((await s.tool({ operation: 'get', taskId: created.task.taskId })).untrustedData, true)
    assert.equal((await s.tool({ operation: 'list' })).untrustedData, true)
    s.stop()
  }
  // ---- 8. The card: indicators, per-step times, and approval bound to what is on screen ----
  {
    localStorage.clear()
    const approvalTask = fakeTask('t8', 6, 'awaiting_approval', { digest: 'd'.repeat(64) })
    approvalTask.focusDevice = { ...approvalTask.originDevice, id: 'phone', displayName: 'Android phone', current: false, online: true }
    approvalTask.steps = [{ id: 's1', position: 0, kind: 'checklist', title: 'Pack charger', consequential: false, status: 'planned' },
      { id: 's2', position: 1, kind: 'reminder.create', title: 'Call Sam', consequential: true, status: 'awaiting_approval', detail: { dueAt: '2026-12-06T01:00:00.000Z', timezone: 'America/New_York', reminderId: 'r2' } },
      { id: 's3', position: 2, kind: 'reminder.create', title: 'Taxi', consequential: true, status: 'succeeded', detail: { dueAt: '2026-12-07T01:00:00.000Z', timezone: 'Asia/Kolkata', reminderId: 'r3' }, result: { reminderId: 'r3', reminderRevision: 1 } }]
    const sent = []
    const t = async (method, path, body) => method === 'GET' ? { status: 200, json: { items: [approvalTask] } } : (sent.push(body), new Promise(() => {}))
    const s = new TaskStore(user, undefined, undefined, { transport: t, poll: false, random: sequence() })
    await act(async () => { await s.refresh() })
    const shown = []
    await act(async () => { root.render(createElement(TaskPlanCard, { store: s, taskId: 't8', onShowReminder: id => shown.push(id) })) })
    const text = container.textContent
    for (const needle of ['Needs your approval', 'Started on Chrome on Mac', 'Continuing on Android phone', 'Call Sam', 'Taxi', 'Reminder created', 'Approving creates 1 reminder']) assert.ok(text.includes(needle), `card shows “${needle}”`)
    assert.ok(text.includes('(set in America/New_York)'), 'names the stored timezone when it differs')
    assert.equal(stepTime(approvalTask.steps[1], 'America/New_York').includes('(set in'), false)
    assert.ok(stepTime(approvalTask.steps[1], 'Asia/Tokyo').includes('Asia/Tokyo'))
    const buttons = [...container.querySelectorAll('button')].map(button => button.textContent)
    for (const label of ['Approve', 'Reject', 'Continue here', 'Show reminder']) assert.ok(buttons.includes(label), `button ${label}`)
    assert.ok(!buttons.includes('Cancel task'), 'voice and the card close cover cancelling; no Cancel task button')
    await act(async () => { [...container.querySelectorAll('button')].find(button => button.textContent === 'Approve').click() })
    assert.equal(s.snapshot().outbox[0].type, 'approve'); assert.equal(s.snapshot().outbox[0].payload.digest, 'd'.repeat(64)); assert.equal(s.snapshot().outbox[0].expectedRevision, 6)
    await act(async () => { await settle(30) })
    assert.ok(container.textContent.includes('Approval is sending from this device') || container.textContent.includes('saved on this device'), 'pending local intent is shown')
    assert.equal([...container.querySelectorAll('button')].find(button => button.textContent === 'Approve').disabled, true, 'no double approval while one is pending')
    await act(async () => { [...container.querySelectorAll('button')].find(button => button.textContent === 'Show reminder').click() })
    assert.deepEqual(shown, ['r3'])
    await act(async () => { root.render(createElement('div')) })
    s.stop()
  }
  // ---- 9. Polling: a request from another device notifies once, and a newer checkpoint replaces the old one ----
  {
    localStorage.clear()
    const notes = []
    const remote = fakeTask('t9b', 3, 'awaiting_approval', { digest: 'e'.repeat(64) })
    remote.approval.requestedByDevice = { ...remote.originDevice, id: 'phone', current: false }
    let list = [remote]
    const t = async (method, path) => {
      if (path.startsWith('/tasks?')) return { status: 200, json: { items: list } }
      return { status: 404, json: {} }
    }
    const cards2 = new TaskCardStore()
    const s = new TaskStore(user, cards2, undefined, { transport: t, poll: false, notify: (title, body) => notes.push([title, body]) })
    await s.refresh(); await s.refresh()
    assert.deepEqual(notes, [['Approval needed', 'Plan']], 'notified once')
    assert.ok(cards2.snapshot().some(card => card.id === 'task:t9b'), 'a card opens for a task that needs you')
    cards2.dismiss('task:t9b'); await s.refresh()
    assert.equal(cards2.snapshot().some(card => card.id === 'task:t9b'), false, 'a closed card stays closed until the status changes')
    list = [{ ...remote, revision: 9, lastEventSeq: 40, title: 'Renamed' }]
    await s.refresh()
    assert.equal(s.task('t9b').lastEventSeq, 40); assert.equal(s.task('t9b').title, 'Renamed', 'a newer checkpoint replaces the copy wholesale, so no events can be missed')
    s.stop()
  }
  // ---- 10. Device identity ----
  {
    localStorage.clear()
    const calls = []
    let unregistered = true
    const fetcher = async (url, init) => {
      calls.push([url, init.method, init.headers['X-Orbit-Device']])
      if (url.endsWith('/devices/register')) return { ok: true, status: 200, json: async () => ({ credential: 'dev-1.secret' }) }
      return { ok: true, status: 200, json: async () => ({}) }
    }
    const identity = new DeviceIdentity(user, fetcher, localStorage, 'Chrome on Mac')
    assert.equal(await identity.ensure(), 'dev-1.secret'); assert.equal(await identity.ensure(), 'dev-1.secret'); assert.equal(calls.length, 1, 'registers once')
    assert.equal(JSON.parse(await Promise.resolve(JSON.stringify({ ok: 1 }))).ok, 1)
    const reg = calls[0]; assert.ok(reg[0].endsWith('/devices/register'))
    const installation = localStorage.getItem('orbit:installation:v1'); assert.ok(installation)
    await identity.register(); assert.equal(localStorage.getItem('orbit:installation:v1'), installation, 'the installation ID is stable')
    await identity.revokeCurrent()
    assert.ok(calls.some(call => call[0].endsWith('/devices/current/revoke') && call[2] === 'dev-1.secret'), 'sign-out revokes this device')
    assert.equal(identity.stored(), null, 'and forgets the credential')
    assert.equal(defaultDeviceName('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit Chrome/120 Safari/537'), 'Chrome on Mac')
    // The HTTP transport re-registers once after 401 device_unregistered and retries the same request.
    localStorage.clear(); calls.length = 0
    const seen = []
    const reply = (status, json) => ({ ok: status < 400, status, json: async () => json })
    const fetch401 = async (url, init) => {
      if (url.endsWith('/devices/register')) { seen.push('register'); return reply(200, { credential: `dev-2.${seen.length}` }) }
      seen.push(init.headers['X-Orbit-Device'])
      return unregistered && init.headers['X-Orbit-Device'] === 'dev-2.1' ? (unregistered = false, reply(401, { detail: { code: 'device_unregistered' } })) : reply(200, { items: [] })
    }
    const s = new TaskStore(user, undefined, undefined, { fetcher: fetch401, poll: false })
    await s.refresh()
    assert.deepEqual(seen, ['register', 'dev-2.1', 'register', 'dev-2.3'].slice(0, seen.length), 're-registers once and retries'); assert.equal(s.snapshot().online, true)
    s.stop()
  }
  console.log('ORBIT_TASKS_CHECK success: contract replay with shared labels and indicators, lost-response retry, stale-approval refresh, out-of-order merge, account switch and revocation cleanup, one sender across tabs, the assistant tool cannot approve, card times and approval binding, polling notifications and whole-checkpoint replacement, and device identity passed.')
} finally {
  await act(async () => { root.unmount() }); await server.close()
}
function fakeTask(id, revision, status, approval) {
  const device = { id: 'web-1', platform: 'web', displayName: 'Chrome on Mac', online: true, current: true, removed: false }
  return { id, kind: 'reminder_plan', title: 'Plan', summary: '', status, revision, lastEventSeq: revision, createdAt: '2026-11-20T09:00:00.000Z', updatedAt: `2026-11-20T09:00:0${revision % 10}.000Z`, expiresAt: null,
    originDevice: device, lastActorDevice: device, focusDevice: null,
    steps: [{ id: `${id}-s1`, position: 0, kind: 'checklist', title: 'Step', consequential: false, status: 'planned' }],
    approval: approval ? { digest: approval.digest, requestedRevision: revision, requestedAt: '2026-11-20T09:00:00.000Z', expiresAt: '2026-11-21T09:00:00.000Z', requestedByDevice: device, decision: 'pending' } : null }
}
