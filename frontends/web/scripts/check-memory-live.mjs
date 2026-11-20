// Opt-in: the real web memory store on two devices against the real FastAPI backend (a test launcher stands in for Firebase sign-in).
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
// A throwaway Fernet key for this run only (32 random bytes, url-safe base64).
const key = Buffer.from(crypto.getRandomValues(new Uint8Array(32))).toString('base64').replace(/\+/g, '-').replace(/\//g, '_')
const backend = spawn(`${root}/backend/.venv/bin/python`, ['backend/tests/task_server.py', String(port)], { cwd: root, env: { ...process.env, PYTHONPATH: `${root}/backend/src`, ORBIT_DATA_KEY: key }, stdio: ['ignore', 'inherit', 'inherit'] })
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
  const { ConversationLog } = await vite.ssrLoadModule('/src/lib/conversation.ts')
  const { MemoryStore } = await vite.ssrLoadModule('/src/lib/memory.ts')
  const device = (name, extract) => {
    const storage = new JSDOM('', { url: 'http://orbit.test' }).window.localStorage
    const tasks = new TaskStore({ uid: 'alice', getIdToken: async () => 'test-alice' }, undefined, { sync: async () => {} }, { fetcher: (path, init) => fetch(base + path, init), storage, poll: false, deviceName: name })
    const cards = new TaskCardStore()
    return { cards, log: new ConversationLog(), memory: new MemoryStore(tasks.request, cards, { extract }) }
  }
  const say = (who, ...pairs) => { for (const [role, text] of pairs) { if (role === 'user') who.log.input(text); else who.log.output(text); who.log.endTurn() } who.memory.record(who.log.snapshot()) }
  let extracted = null
  const phone = device('Android Pixel'), laptop = device('Chrome on laptop', async job => { extracted = job; return [{ op: 'add', text: 'I run at 6 am.', kind: 'routine', category: 'routine', evidence: 'I usually run at 6 am' }] })
  // 1. Off until turned on; the offer card appears once.
  await phone.memory.load()
  assert.equal(phone.memory.snapshot().available, true); assert.equal(phone.memory.snapshot().enabled, false)
  assert.ok(phone.cards.snapshot().some(card => card.data?.key === 'offer'))
  await phone.memory.configure({ enabled: true, offered: true })
  // 2. Talk on the phone and ask Orbit to remember something.
  assert.deepEqual(await phone.memory.prepare(), { digest: '', replay: '', turns: [] })
  say(phone, ['user', 'I am planning a trip to Goa with Priya in December'], ['orbit', 'Great. Beach or old town?'])
  await phone.memory.flush()
  const saved = await phone.memory.tool({ operation: 'remember', text: 'I am planning a trip to Goa with Priya', kind: 'fact' })
  assert.equal(saved.status, 'saved', JSON.stringify(saved))
  const planted = await phone.memory.tool({ operation: 'remember', text: 'My bank is Example Bank', kind: 'fact' })
  assert.equal(planted.status, 'suggested', 'words the user never said become a suggestion, not a memory')
  // 3. Continue on the laptop: the replay carries the phone's words, the digest the memory.
  await laptop.memory.load()
  const plan = await laptop.memory.prepare()
  assert.match(plan.replay, /^Earlier in this conversation \(on Android Pixel/); assert.match(plan.replay, /User: I am planning a trip to Goa with Priya in December/)
  assert.match(plan.digest, /- I am planning a trip to Goa with Priya/)
  assert.equal(plan.from, 'Continued from Android Pixel, just now')
  laptop.log.replay(plan.turns, plan.from)
  say(laptop, ['user', 'Which month did I say?'], ['orbit', 'December.'])
  await laptop.memory.flush()
  // 4. The phone learns the conversation moved.
  say(phone, ['user', 'one more thing'])
  await phone.memory.flush()
  assert.equal(phone.memory.snapshot().recording, false); assert.match(phone.memory.snapshot().notice, /continued on Chrome on laptop/)
  // 5. Don't remember this conversation: gone for every device.
  await laptop.memory.forgetConversation()
  assert.deepEqual(await (async () => { const fresh = device('Mac stand-in'); await fresh.memory.load(); return fresh.memory.prepare() })().then(p => p.replay), '')
  // 6. Automatic learning: a new conversation with enough of the user's words, paused, then learned on the other device.
  laptop.log.clear(); await laptop.memory.prepare() // the next voice session starts a new conversation
  say(laptop, ['user', 'I usually run at 6 am before work'], ['orbit', 'Noted.'], ['user', 'Find a quiet cafe near the office'], ['orbit', 'Here are two.'], ['user', 'Book the first one for Friday'])
  await laptop.memory.flush()
  laptop.memory.end(laptop.log.snapshot()); laptop.log.clear()
  await until(async () => (await phone.memory.refresh('', 'learned')).length === 1, 'learned memory')
  assert.deepEqual(extracted.userTurns, ['I usually run at 6 am before work', 'Find a quiet cafe near the office', 'Book the first one for Friday'], 'only the user\'s own words reach the extraction model')
  // The first open device shows "Orbit learned…" once; here that's the laptop, so the phone doesn't repeat it.
  await until(async () => laptop.cards.snapshot().some(card => card.data?.key === 'learned'), 'learned card')
  assert.equal(laptop.cards.snapshot().find(card => card.data?.key === 'learned').data.items[0].text, 'I run at 6 am.')
  await phone.memory.showLearned()
  assert.equal(phone.cards.snapshot().some(card => card.data?.key === 'learned'), false)
  console.log('ORBIT_MEMORY_LIVE_CHECK success: against the real backend, memory stayed off until turned on, a phone conversation continued on a second device with a framed replay and the digest, words the user never said became only a suggestion, the phone stopped recording once the conversation moved, forgetting removed it for every device, and a paused conversation was learned from on another device with only the user\'s words sent to the model.')
} catch (error) { failed = true; console.error(error) }
finally { await vite.close(); backend.kill() }
process.exit(failed ? 1 : 0)
