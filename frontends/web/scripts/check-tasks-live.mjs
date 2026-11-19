// Opt-in: the real web task store on two simulated devices against the real FastAPI backend (a test launcher stands in for Firebase sign-in).
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const root = fileURLToPath(new URL('../../..', import.meta.url))
const port = 8700 + Math.floor(Math.random() * 200)
const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document']) globalThis[key] = dom.window[key]
globalThis.orbitTaskAuth = { currentUser: { uid: 'alice' }, onAuthStateChanged() { return () => {} } }
const python = `${root}/backend/.venv/bin/python`
const backend = spawn(python, ['backend/tests/task_server.py', String(port)], { cwd: root, env: { ...process.env, PYTHONPATH: `${root}/backend/src` }, stdio: ['ignore', 'inherit', 'inherit'] })
const vite = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
  name: 'task-isolation', enforce: 'pre',
  resolveId(id, importer) { if (importer?.endsWith('/src/lib/tasks.ts') && id === './account') return '\0task-auth' },
  load(id) { if (id === '\0task-auth') return 'export const accountAuth=globalThis.orbitTaskAuth' },
}] })
const base = `http://127.0.0.1:${port}`
const settle = (ms = 20) => new Promise(resolve => setTimeout(resolve, ms))
async function until(check, label) { for (let i = 0; i < 100; i++) { if (await check()) return; await settle(50) } throw new Error(`Timed out: ${label}`) }
let failed = false
try {
  await until(async () => { try { return (await fetch(`${base}/api/health`)).ok } catch { return false } }, 'backend start')
  const { TaskStore, indicators } = await vite.ssrLoadModule('/src/lib/tasks.ts')
  const user = { uid: 'alice', getIdToken: async () => 'test-alice' }
  const online = { value: true }
  const device = name => {
    const dir = new JSDOM('', { url: 'http://orbit.test' }).window.localStorage // one browser profile each
    const fetcher = async (path, init) => { if (!online.value && name === 'Android phone') throw new Error('offline'); return fetch(base + path, init) }
    const reminderLog = []
    const store = new TaskStore(user, undefined, { sync: async () => { reminderLog.push('sync') } }, { fetcher, storage: dir, poll: false, deviceName: name, backoff: () => 0.05, notify: (title, body) => store.notes.push([title, body]) })
    store.notes = []; return store
  }
  const web = device('Chrome on Mac'), phone = device('Android phone')
  // The assistant on the web device drafts the plan and asks for approval.
  const created = await web.tool({ operation: 'create', title: 'Friday trip', summary: 'Pack and remind', steps: [{ kind: 'checklist', title: 'Pack charger' }, { kind: 'reminder.create', title: 'Leave for airport', delayMinutes: 600 }, { kind: 'reminder.create', title: 'Check in', delayMinutes: 300 }] })
  assert.equal(created.status, 'created', JSON.stringify(created))
  const taskId = created.task.taskId
  assert.equal((await web.tool({ operation: 'submit', taskId })).task.status, 'awaiting_approval')
  assert.equal(web.task(taskId).originDevice.displayName, 'Chrome on Mac')
  // The phone sees it, is told, and the approval is made on the phone while it is offline.
  await phone.refresh()
  assert.equal(phone.task(taskId).status, 'awaiting_approval'); assert.equal(phone.task(taskId).originDevice.current, false)
  assert.deepEqual(phone.notes, [['Approval needed', 'Friday trip']])
  online.value = false
  phone.approve(taskId); await phone.pump(); await settle()
  assert.equal(phone.snapshot().outbox.length, 1, 'the approval is saved on the phone while it is offline')
  assert.equal((await (await fetch(`${base}/api/reminders`, { headers: { Authorization: 'Bearer test-alice' } })).json()).items.length, 0, 'nothing is created before the approval arrives')
  online.value = true
  await until(async () => { await phone.pump(); return phone.snapshot().outbox.length === 0 }, 'approval delivery')
  const reminders = (await (await fetch(`${base}/api/reminders`, { headers: { Authorization: 'Bearer test-alice' } })).json()).items
  assert.equal(reminders.length, 2, 'both reminders were created exactly once')
  // The web device catches up and shows who approved.
  await web.refresh()
  const task = web.task(taskId), lines = indicators(task)
  assert.equal(task.status, 'in_progress'); assert.equal(lines.origin, 'Started on Chrome on Mac (this device)'); assert.equal(lines.approval, 'Approved on Android phone')
  assert.deepEqual(task.steps.map(step => step.status), ['planned', 'succeeded', 'succeeded'])
  // Continue here on the web device, then finish.
  web.continueHere(taskId); await until(async () => web.task(taskId).focusDevice?.displayName === 'Chrome on Mac', 'focus')
  web.setStep(taskId, task.steps[0].id, true); await until(async () => web.task(taskId).status === 'completed', 'completion')
  await phone.refresh()
  assert.equal(phone.task(taskId).status, 'completed'); assert.equal(indicators(phone.task(taskId)).focus?.startsWith('Continuing on Chrome on Mac'), true)
  web.stop(); phone.stop()
  console.log('ORBIT_TASKS_LIVE_CHECK success: two web devices against the real backend: draft on one, offline approval on the other delivered once after reconnecting, two reminders created once, origin, focus and approval indicators match, and completion shows on both.')
} catch (error) { failed = true; console.error(error) }
finally { backend.kill(); await vite.close(); process.exit(failed ? 1 : 0) }
