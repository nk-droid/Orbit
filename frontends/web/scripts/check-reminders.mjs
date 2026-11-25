// Exercise the production outbox with isolated storage, identity, and transport.
// No real Firebase account, service, or notification is contacted.
import assert from 'node:assert/strict'
import { createServer } from 'vite'
const values = new Map()
globalThis.localStorage = { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) }
globalThis.window = { addEventListener() {}, removeEventListener() {} }
globalThis.reminderTestAuth = { currentUser: { uid: 'account-one', getIdToken: async () => 'isolated-test-token' },
 onAuthStateChanged(callback) { globalThis.reminderAuthChanged = callback; return () => {} } }
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
 name: 'isolated-reminder-dependencies', enforce: 'pre',
 resolveId(id, importer) {
  if (!importer?.endsWith('/src/lib/reminders.ts')) return
  if (id === './account') return '\0reminder-test-account'
 },
 load(id) {
  if (id === '\0reminder-test-account') return 'export const accountAuth = globalThis.reminderTestAuth'
 }
}] })
let offline = true, loseResponse = false, postCount = 0, fetchCount = 0
const rows = new Map(), operations = new Map()
globalThis.fetch = async (url, options) => {
 fetchCount++
 if (offline) throw Error('offline')
 if (options.method === 'POST') {
  postCount++
  const op = JSON.parse(options.body), old = rows.get(op.id)
  if (operations.has(op.operationId)) return Response.json({ reminder: operations.get(op.operationId) })
  if (old && old.revision !== op.expectedRevision) return Response.json({ detail: { message: 'Changed on another device', current: old } }, { status: 409 })
  const now = new Date().toISOString()
  const row = { ...old, id: op.id, title: op.title ?? old?.title, dueAt: op.dueAt ?? old?.dueAt, timezone: op.timezone ?? old?.timezone,
   status: ({ complete:'completed', cancel:'cancelled', reopen:'pending' })[op.action] ?? old?.status ?? 'pending',
   revision: (old?.revision ?? 0) + 1, dueVersion: (old?.dueVersion ?? 1) + (old && op.dueAt && op.dueAt !== old.dueAt ? 1 : 0), createdAt: old?.createdAt ?? now, updatedAt: now }
  rows.set(op.id, row); operations.set(op.operationId, row)
  if (loseResponse) { loseResponse = false; throw Error('connection dropped after commit') }
  return Response.json({ reminder: row })
 }
 return Response.json({ items: [...rows.values()], nextCursor: null })
}
const settle = async store => {
 for (let i=0; i<200 && store.snapshot().syncing; i++) await new Promise(resolve=>setTimeout(resolve, 5))
 assert.equal(store.snapshot().syncing, false)
}
let store, restored
try {
 const { ReminderStore, deviceTimezone } = await server.ssrLoadModule('/src/lib/reminders.ts')
 store = new ReminderStore(reminderTestAuth.currentUser)
 const created = store.enqueue('create', { title:'Stretch', dueAt:'2030-01-02T15:00:00+05:30', timezone:'Asia/Kolkata' })
 await settle(store)
 assert.equal(store.snapshot().queue.length, 1)
 const legacy = JSON.parse(localStorage.getItem('orbit:reminders:v1:account-one'))
 legacy.queue[0].dueAt = '2030-01-02T15:00:00.000000+05:30'
 localStorage.setItem('orbit:reminders:v1:account-one', JSON.stringify(legacy))
 restored = new ReminderStore(reminderTestAuth.currentUser)
 assert.equal(restored.snapshot().queue[0].dueAt, legacy.queue[0].dueAt, 'Legacy retry bodies preserve their original timestamp representation')
 assert.equal(restored.snapshot().items[0].dueAt, '2030-01-02T09:30:00.000Z')
 assert.equal(restored.snapshot().items[0].title, 'Stretch', 'Pending reminder survives a client restart')
 offline = false; loseResponse = true
 await restored.sync(); assert.equal(restored.snapshot().queue.length, 1)
 await restored.sync(); assert.equal(restored.snapshot().queue.length, 0)
 assert.equal(rows.size, 1); assert.equal(rows.get(created.item.id).revision, 1, 'Lost acknowledgment retry does not create another reminder')
 const original = restored.snapshot().items[0]
 rows.set(original.id, { ...rows.get(original.id), title:'Changed on another device', revision:2 })
 restored.enqueue('edit', { id:original.id, revision:original.revision, title:'My offline edit' })
 await settle(restored)
 assert.equal(restored.snapshot().queue[0].error, 'Changed on another device')
 assert.throws(()=>restored.enqueue('complete', { id:original.id, revision:2 }), /conflict/)
 restored.discard(original.id); await settle(restored)
 assert.equal(restored.snapshot().items[0].title, 'Changed on another device')
 assert.equal(restored.snapshot().queue.length, 0)
 // A write arriving while the initial GET is in flight must trigger another pass.
 const normalFetch = globalThis.fetch
 let release
 const gate = new Promise(resolve=>{ release=resolve })
 let first = true
 globalThis.fetch = async (...args) => { if (first) { first=false; await gate } return normalFetch(...args) }
 const pending = restored.sync()
 restored.enqueue('create', { title:'Second reminder', dueAt:'2030-01-03T09:00:00Z', timezone:'UTC' })
 release(); await pending; await settle(restored)
 assert.equal(restored.snapshot().queue.length, 0); assert.equal(rows.size, 2)
 const fixture = [...rows.values()][0]
 for (let i=0; i<55; i++) {
  const id = crypto.randomUUID()
  rows.set(id, { ...fixture, id, title:`Completed ${i}`, status:'completed' })
 }
 const upcoming = await restored.tool({ action:'list' })
 assert.equal(upcoming.items.length, 2, 'Default voice list contains pending reminders')
 const history = await restored.tool({ action:'list', includeHistory:true })
 assert.equal(history.items.length, 50); assert.equal(history.nextOffset, 50)
 const nextPage = await restored.tool({ action:'list', includeHistory:true, offset:history.nextOffset })
 assert.equal(nextPage.items.length, 7); assert.equal(nextPage.hasMore, false)
 assert.ok(nextPage.items.some(item=>item.status==='completed'), 'Voice can find completed reminders for reopening')
 const previousTZ = process.env.TZ
 try {
  process.env.TZ = 'Asia/Kolkata'
  const calls = fetchCount, itemCount = restored.snapshot().items.length
  const clock = await restored.tool({ action:'clock', dueLocal:'2030-01-02T20:30:00' })
  assert.equal(clock.resolvedTime.dueAt, '2030-01-02T15:00:00.000Z')
  assert.equal(clock.resolvedTime.localDueAt, '2030-01-02T20:30:00.000+05:30')
  assert.equal(clock.timezone, deviceTimezone())
  assert.equal(fetchCount, calls, 'Reading/converting the device clock never contacts the backend')
  assert.equal(restored.snapshot().items.length, itemCount, 'Clock conversion never creates a reminder')
  const rejected = await restored.tool({ action:'create', title:'Wrong timezone', dueAt:'2030-01-02T20:30:00Z', timezone:'America/New_York' })
  assert.equal(rejected.status, 'error'); assert.equal(fetchCount, calls)
  const timed = await restored.tool({ action:'create', title:'Device-local reminder', dueLocal:'2030-01-02T20:30:00' })
  assert.equal(timed.reminder.dueAt, '2030-01-02T15:00:00.000Z')
  assert.equal(timed.reminder.displayTimezone, deviceTimezone())
  assert.equal(timed.reminder.localDueAt, '2030-01-02T20:30:00.000+05:30')
  // R2: a due time more than 60 s in the past is refused for create, edit and snooze; the queue is untouched.
  const passed = 'That time has already passed. Ask the user for a time in the future.'
  const queued = restored.snapshot().queue.length
  const past = await restored.tool({ action:'create', title:'Too late', dueLocal:'2020-01-02T10:00:00' })
  assert.equal(past.status, 'error'); assert.equal(past.error, passed)
  const pastEdit = await restored.tool({ action:'edit', id:timed.reminder.id, revision:timed.reminder.revision, dueLocal:'2020-01-02T10:00:00' })
  assert.equal(pastEdit.error, passed)
  const pastSnooze = await restored.tool({ action:'snooze', id:timed.reminder.id, revision:timed.reminder.revision, dueLocal:'2020-01-02T10:00:00' })
  assert.equal(pastSnooze.error, passed)
  assert.equal(restored.snapshot().queue.length, queued, 'Refused past times never reach the outbox')
  const nearNow = new Date(Date.now() + 19_800_000 - 30_000).toISOString().slice(0, 19)
  const recent = await restored.tool({ action:'create', title:'Within the 60 s grace', dueLocal:nearNow })
  assert.notEqual(recent.status, 'error', 'A time less than 60 s ago is still accepted: ' + JSON.stringify(recent.error))
  // R4: fixed, plain messages.
  const plain = /delayMinutes|dueLocal|utcOffset|argumentsJson|RangeError|out of range|Temporal/
  const messages = []
  for (const args of [{ action:'create', title:'x', delayMinutes:0 }, { action:'create', title:'x', dueLocal:'2030-02-30T10:00:00' }, { action:'create', title:'x', dueLocal:'2030-02-03T10:00:00', utcOffset:'+99:00' }, { action:'create', title:'x', dueLocal:'later' }, { action:'create', title:'x', utcOffset:'+05:30' }]) messages.push((await restored.tool(args)).error)
  assert.deepEqual(messages, ['Use a positive number of minutes.', 'That date doesn\u2019t exist.', 'That time zone offset isn\u2019t valid.', 'Use a date and time like 2026-03-05T14:30:00, without a time zone or offset.', 'A UTC offset needs a local date and time.'])
  for (const message of messages) assert.ok(!plain.test(message), message)
  // R5: invisible-only titles are empty; the limit counts code points.
  for (const title of ['\u200b\u3164 ', '\u115f\u1160\uffa0', '\u2060\ufeff']) assert.equal((await restored.tool({ action:'create', title, delayMinutes:30 })).error, 'Use a title between 1 and 200 characters.')
  assert.equal((await restored.tool({ action:'create', title:'\ud83d\ude00'.repeat(201), delayMinutes:30 })).error, 'Use a title between 1 and 200 characters.')
  assert.notEqual((await restored.tool({ action:'create', title:'\ud83d\ude00'.repeat(150), delayMinutes:30 })).status, 'error', '150 emoji are 150 characters, not 300')
 } finally { if (previousTZ === undefined) delete process.env.TZ; else process.env.TZ = previousTZ }
 restored.start(); await settle(restored)
 localStorage.setItem('orbit:reminders:owner', 'account-one')
 reminderTestAuth.currentUser = { uid:'account-two' }
 reminderAuthChanged(reminderTestAuth.currentUser)
 assert.equal(restored.snapshot().items.length, 0)
 assert.equal(localStorage.getItem('orbit:reminders:v1:account-one'), null, 'Signout/account change clears private cache and outbox')
 assert.throws(()=>store.enqueue('create', { title:'Wrong owner' }), /account changed/)
 console.log('ORBIT_REMINDERS_CHECK success: durable offline outbox, lost acknowledgment retry, conflict resolution, concurrent enqueue, voice history pagination, and account cleanup passed.')
} finally { store?.stop(); restored?.stop(); await server.close() }
