// Opt-in: the real web device-command store on two devices, plus a Mac stand-in, against the real FastAPI backend.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const root = fileURLToPath(new URL('../../..', import.meta.url))
const port = 8700 + Math.floor(Math.random() * 200)
const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document']) globalThis[key] = dom.window[key]
globalThis.orbitTaskAuth = { currentUser: { uid: 'alice' }, onAuthStateChanged() { return () => {} } }
const backend = spawn(`${root}/backend/.venv/bin/python`, ['backend/tests/task_server.py', String(port)], { cwd: root, env: { ...process.env, PYTHONPATH: `${root}/backend/src` }, stdio: ['ignore', 'inherit', 'inherit'] })
const vite = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
  name: 'task-isolation', enforce: 'pre',
  resolveId(id, importer) { if (importer?.endsWith('/src/lib/tasks.ts') && id === './account') return '\0task-auth' },
  load(id) { if (id === '\0task-auth') return 'export const accountAuth=globalThis.orbitTaskAuth' },
}] })
const base = `http://127.0.0.1:${port}`
const settle = (ms = 50) => new Promise(resolve => setTimeout(resolve, ms))
async function until(check, label) { for (let i = 0; i < 100; i++) { if (await check()) return; await settle() } throw new Error(`Timed out: ${label}`) }
let failed = false
try {
  await until(async () => { try { return (await fetch(`${base}/api/health`)).ok } catch { return false } }, 'backend start')
  const { TaskStore } = await vite.ssrLoadModule('/src/lib/tasks.ts')
  const { TaskCardStore } = await vite.ssrLoadModule('/src/lib/task-cards.ts')
  const { DeviceCommandStore } = await vite.ssrLoadModule('/src/lib/device-commands.ts')
  const device = (name, uid = 'alice') => {
    const storage = new JSDOM('', { url: 'http://orbit.test' }).window.localStorage
    const user = { uid, getIdToken: async () => `test-${uid}` }
    const tasks = new TaskStore(user, undefined, { sync: async () => {} }, { fetcher: (path, init) => fetch(base + path, init), storage, poll: false, deviceName: name })
    const cards = new TaskCardStore()
    return { tasks, cards, commands: new DeviceCommandStore(tasks.request, cards, { waitMs: 6000, stepMs: 100, hidden: () => false }) }
  }
  const phone = device('Chrome on phone'), laptop = device('Chrome on laptop'), stranger = device('Chrome on laptop', 'bob')
  await phone.tasks.request('GET', '/device-commands/devices'); await laptop.tasks.request('GET', '/device-commands/devices'); await stranger.tasks.request('GET', '/device-commands/devices')
  // A Mac stand-in: registered like the Mac app, reading its inbox through the same routes.
  const macHeaders = { Authorization: 'Bearer test-alice', 'Content-Type': 'application/json' }
  const registered = await (await fetch(`${base}/api/devices/register`, { method: 'POST', headers: macHeaders, body: JSON.stringify({ installationId: randomUUID(), platform: 'macos', displayName: 'Mac (Studio)' }) })).json()
  macHeaders['X-Orbit-Device'] = registered.credential
  // 1. Show a chart on the laptop from the phone. The laptop polls while open and draws it; the phone hears the real outcome.
  laptop.commands.start()
  const chart = { type: 'line', dataKind: 'provided', labels: ['Q1', 'Q2', 'Q3'], series: [{ name: 'Revenue', values: [4, 6, 9] }] }
  const shown = await phone.commands.tool({ operation: 'send', device: 'Chrome on laptop', action: 'show_card', kind: 'chart', title: 'Revenue', body: 'By quarter', chart })
  assert.equal(shown.status, 'done', JSON.stringify(shown)); assert.equal(shown.outcome, 'Shown on Chrome on laptop.')
  const drawn = laptop.cards.snapshot().find(card => card.kind === 'chart')
  assert.equal(drawn?.title, 'Revenue'); assert.deepEqual(drawn.chart.labels, ['Q1', 'Q2', 'Q3'])
  assert.equal(phone.cards.snapshot().some(card => card.kind === 'chart'), false, 'the chart is not drawn on the phone')
  assert.equal(stranger.cards.snapshot().length, 0)
  // 2. Ask for a page on the Mac. Opening needs a tap there, so the phone is told it is waiting, then sees the tap.
  const opening = phone.commands.tool({ operation: 'send', device: 'mac', action: 'open_url', url: 'example.com' })
  let leased = []
  await until(async () => { leased = (await (await fetch(`${base}/api/device-commands/inbox`, { headers: macHeaders })).json()).items; return leased.length === 1 }, 'mac inbox')
  assert.deepEqual(leased[0].args, { url: 'https://example.com' }); assert.equal(leased[0].sender.displayName, 'Chrome on phone')
  await fetch(`${base}/api/device-commands/${leased[0].id}/result`, { method: 'POST', headers: macHeaders, body: JSON.stringify({ status: 'needs_tap' }) })
  const waiting = await opening
  assert.equal(waiting.status, 'needs_tap'); assert.equal(waiting.outcome, 'Waiting for you to tap Open on Mac (Studio).')
  await fetch(`${base}/api/device-commands/${leased[0].id}/result`, { method: 'POST', headers: macHeaders, body: JSON.stringify({ status: 'done', message: 'Opened in Chrome' }) })
  assert.equal((await phone.commands.tool({ operation: 'status', commandId: waiting.commandId })).outcome, 'Opened in Chrome on Mac (Studio).')
  // 3. A web device can't open pages, another user's device is never a target, and an unopened device times out honestly.
  assert.equal((await phone.commands.tool({ operation: 'send', device: 'Chrome on laptop', action: 'open_url', url: 'example.com' })).code, 'unsupported_on_device')
  assert.equal((await stranger.commands.tool({ operation: 'send', device: 'mac', action: 'show_card', kind: 'note', title: 'x' })).code, 'device_not_found')
  laptop.commands.stop()
  const late = await new DeviceCommandStore(phone.tasks.request, phone.cards, { waitMs: 300, stepMs: 100 }).tool({ operation: 'send', device: 'Chrome on laptop', action: 'show_card', kind: 'note', title: 'Later' })
  assert.equal(late.status, 'queued'); assert.match(late.outcome, /Waiting for it to pick this up|isn’t open right now/)
  assert.equal(laptop.cards.snapshot().some(card => card.title === 'Later'), false)
  console.log('ORBIT_DEVICE_COMMANDS_LIVE_CHECK success: against the real backend, a chart sent from one web device was drawn on the other (not on the sender), a page open on the Mac waited for a tap and then reported done, a web target refused page opens, another user could not target this account’s devices, and an unopened device left the command queued.')
} catch (error) { failed = true; console.error(error) }
finally { await vite.close(); backend.kill() }
process.exit(failed ? 1 : 0)
