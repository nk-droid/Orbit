// After a yes or no: the assistant is told what happened, once; a typed answer is never dropped because Orbit is still talking;
// a review survives a reload of the same tab. Same words on every client: shared/config/confirmations.json `outcomes`.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
const wait = (ms = 30) => new Promise(resolve => setTimeout(resolve, ms))
const store = new Map(); globalThis.sessionStorage = globalThis.localStorage = { getItem: k => store.get(k) ?? null, setItem: (k, v) => { store.set(k, String(v)) }, removeItem: k => { store.delete(k) } }
const sessions = []
class FakeSession { constructor() { this.sent = []; this.results = []; this.isClosed = false; this.queue = []; sessions.push(this) }
  async send(text, complete) { this.sent.push({ text, complete }) } async sendFunctionResponses(x) { this.results.push(...x) } async close() { this.isClosed = true; this.wake?.() }
  push(m) { this.queue.push(m); this.wake?.() } async *receive() { while (!this.isClosed) { while (this.queue.length) yield this.queue.shift(); await new Promise(r => { this.wake = r }) } } }
class FakeAudio { protectReplies = true; replyProtected = false; playing = false; async prepare() {} interrupt() {} play() {} disableMic() {} async close() {} }
globalThis.T = { audio: FakeAudio, model: { connect: async () => new FakeSession() }, auth: { currentUser: { uid: 'alice', emailVerified: true, getIdToken: async () => 'token' } } }
globalThis.window = { isSecureContext: true }
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{ name: 'fakes', enforce: 'pre',
  resolveId(id) { return { './live-audio': '\0audio', './firebase': '\0model', './account': '\0auth' }[id] },
  load(id) { return { '\0audio': 'export const LiveAudio = globalThis.T.audio', '\0model': 'export const createVoiceModel = () => globalThis.T.model', '\0auth': 'export const accountAuth = globalThis.T.auth' }[id] } }] })
let voice
try {
  const { Outcomes } = await server.ssrLoadModule('/src/lib/outcomes.ts'), { LiveVoice } = await server.ssrLoadModule('/src/lib/live-voice.ts'), { ApprovalGroup } = await server.ssrLoadModule('/src/lib/approval-group.ts')
  const { NotionStore } = await server.ssrLoadModule('/src/lib/notion.ts'), { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const texts = JSON.parse(await readFile('../../shared/config/confirmations.json')).outcomes
  for (const key of ['done', 'failed', 'no', 'expired', 'unknown']) assert.ok(texts[key].startsWith('[Orbit app] ') && texts[key].includes('{summary}'), key)
  // ---- one note per review, only for reviews asked about here, only when it's final
  const notes = [], out = new Outcomes(); out.subscribe(note => notes.push(note))
  out.update('google', 'x', 'succeeded', 'Not asked here.'); assert.equal(notes.length, 0)
  out.track('google', 'a'); for (const status of ['pending', 'executing', 'sending_scheduled']) out.update('google', 'a', status, 'Add “Meridian review”.'); assert.equal(notes.length, 0)
  out.update('google', 'a', 'succeeded', 'Add “Meridian review”.'); out.update('google', 'a', 'succeeded', 'Add “Meridian review”.')
  assert.equal(notes.length, 1); assert.ok(notes[0].text.includes('Add “Meridian review”.') && notes[0].speak)
  out.track('notion', 'b'); out.update('notion', 'b', 'cancelled', 'Create a page.'); assert.ok(!notes[1].speak && /said no/.test(notes[1].text), 'a no is told, not announced')
  out.track('notion', 'c'); out.update('notion', 'c', 'failed', 'Create a page.', 'Notion returned an error.'); assert.ok(notes[2].speak && notes[2].text.includes('Notion returned an error.'))
  // ---- the live session hears it
  const make = outcomes => { const v = new LiveVoice(value => { state = value }, { tool: async () => ({}) }, undefined, undefined); v.outcomes = outcomes; return v }
  let state
  const outcomes = new Outcomes(); voice = make(outcomes)
  assert.equal(await voice.sendText('Create a page'), true); const s = sessions.at(-1)
  outcomes.track('notion', 'r1'); outcomes.update('notion', 'r1', 'succeeded', 'Create a page called “Scope”.')
  await wait(120); assert.equal(s.sent.length, 1, 'nothing is sent while Orbit is mid-reply')
  s.push({ type: 'serverContent', turnComplete: true }); await wait(200)
  assert.deepEqual(s.sent.at(-1), { text: texts.done.replace('{summary}', 'Create a page called “Scope”.'), complete: true })
  s.push({ type: 'serverContent', turnComplete: true }); await wait(120)
  outcomes.track('notion', 'r2'); outcomes.update('notion', 'r2', 'cancelled', 'Add a comment.'); await wait(200)
  assert.equal(s.sent.at(-1).complete, false); assert.ok(/said no/.test(s.sent.at(-1).text))
  // ---- a typed yes while Orbit is still talking decides the review; other text waits its turn
  const decided = [], group = new ApprovalGroup({ notion: { approve: async (m, via) => { decided.push([m.id, via]) }, reject: async () => {} } }); voice.group = group
  assert.equal(await voice.sendText('Make another page'), true); group.add({ source: 'notion', id: 'r3', summary: 'Create a page.', targets: [], voice: true, tap: true })
  const before = s.sent.length
  assert.equal(await voice.sendText('yes'), true, 'a typed yes is accepted while Orbit is still replying'); assert.deepEqual(decided, [['r3', 'typed']])
  assert.equal(s.sent.length, before, 'the yes is an answer, not a new request')
  assert.equal(await voice.sendText('And what is next?'), true, 'other text waits instead of failing'); assert.equal(s.sent.length, before)
  s.push({ type: 'serverContent', turnComplete: true }); await wait(250); assert.deepEqual(s.sent.at(-1), { text: 'And what is next?', complete: true })
  // ---- an outcome with no session open reaches the next one that continues this conversation
  await voice.stop(); outcomes.track('notion', 'r4'); outcomes.update('notion', 'r4', 'cancelled', 'Trash a page.'); await wait()
  voice.memory = { on: true, prepare: async () => ({ replay: 'Earlier: …', turns: [], from: 'x' }), rememberHandle() {}, record() {}, end() {} }
  await voice.sendText('Hello again'); const n = sessions.at(-1); assert.ok(n !== s && n.sent.some(x => !x.complete && /Trash a page/.test(x.text)), 'told at the next connection')
  await voice.stop(); await voice.sendText('Hello'); assert.ok(!sessions.at(-1).sent.some(x => /Trash a page/.test(x.text)), 'told once')
  // ---- a review asked about in this tab still answers to yes after a reload
  const row = { id: 'n1', connectionId: 'c', workspace: 'W', label: 'W', tool: 'notion-create-pages', intent: 'create_page', tier: 'write', arguments: {}, preview: { summary: 'Create a page called “Scope”.' }, digest: 'd'.repeat(64), readOnly: false, status: 'pending', createdAt: 0, updatedAt: 0, expiresAt: Date.now() / 1000 + 600 }
  let server_ = { ...row }; const calls = []
  const fetcher = async (url, init) => { calls.push([init.method, String(url).replace(/.*\/notion/, '')]); const path = String(url); const body = path.endsWith('/tool') ? { status: 'task', action: server_ } : path.endsWith('/status') ? { configured: true, connections: [] } : path.endsWith('/approve') ? (server_ = { ...server_, status: 'executing' }, { action: server_ }) : path.endsWith('/actions') ? { actions: server_.status === 'pending' ? [server_] : [] } : { action: server_ }; return { ok: true, status: 200, json: async () => body } }
  const mount = () => { const st = new NotionStore(globalThis.T.auth.currentUser, new TaskCardStore(), fetcher), g = new ApprovalGroup({ notion: st.groupActions }); st.group = g; st.outcomes = new Outcomes(); return st }
  const first = mount(); await first.tool({ operation: 'intent', intent: 'create_page', paramsJson: '{"title":"Scope"}' }); first.stop()
  const again = mount(), heard = []; again.outcomes.subscribe(x => heard.push(x)); await again.refresh()
  assert.equal(await again.group.hear('yes', 'typed'), 'yes'); await wait(); assert.ok(calls.some(c => c[1] === '/actions/n1/approve'))
  server_ = { ...server_, status: 'succeeded', result: { message: 'Created in Notion.' } }; await again.refresh(); assert.equal(heard.length, 1); assert.ok(heard[0].speak)
  store.clear(); server_ = { ...row, id: 'n2' }; const other = mount(); await other.refresh()
  assert.equal(await other.group.hear('yes', 'typed'), null, 'a review another device asked about never answers to a yes here')
  console.log('ORBIT_OUTCOMES_CHECK success: one note per review (done, failed, no, expired, unknown) reaches the live session or the next one, a typed yes is accepted while Orbit is talking, other text waits its turn, and a review keeps answering to yes after a reload in the same tab only.')
} finally { await voice?.stop().catch(() => {}); await server.close() }
