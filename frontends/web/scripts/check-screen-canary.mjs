// Screen canary check: synthetic private screen content must never reach a cloud request, a log, storage or synced memory.
//
// This runs the real web modules together: LiveVoice (the cloud conversation), ScreenAwareness, NanoVision with the real
// Firebase AI Logic browser SDK, ConversationLog and MemoryStore (cross-device memory and learning). Only the edges are fake:
// the Gemini Live socket, the Chrome Prompt API, the screen picker, the backend and the browser's speech engine.
// It does not prove that Gemini Nano ran on this machine; see check-nano.mjs and the manual steps in docs/features/screen-awareness.md.
//
// Canaries are unique tokens planted in the screen question the user types, the image sent to the local model, and the
// local model's answer. Every sink is scanned for each token in raw, URL-encoded, JSON-escaped and base64 forms.
// Positive controls show each scanned sink is actually wired (for example, ordinary typed text does reach memory).
import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'
import { resolve } from 'node:path'
import { createServer } from 'vite'

const token = label => `orbit${label}${randomBytes(6).toString('hex')}canary`
const CANARY = { question: token('question'), image: token('image'), answer: token('answer') }
const CONTROL = { typed: token('typed'), second: token('second'), third: token('third') }
const IMAGE_DATA = Buffer.from(`synthetic screen pixels ${CANARY.image}`).toString('base64')

/** Every way a token can appear inside a captured string: raw, encoded, escaped, and inside base64 at any alignment. */
function forms(value) {
  const found = new Set([value, encodeURIComponent(value), JSON.stringify(value).slice(1, -1), value.toLowerCase()])
  for (let offset = 0; offset < 3; offset++) {
    const encoded = Buffer.from('x'.repeat(offset) + value).toString('base64')
    found.add(encoded.slice(Math.ceil(offset * 4 / 3) + 1, -4))
  }
  return [...found].filter(item => item.length >= 12)
}
const text = value => { try { return typeof value === 'string' ? value : JSON.stringify(value, (_, item) => item instanceof ArrayBuffer ? Buffer.from(item).toString('base64') : item) ?? String(value) } catch { return String(value) } }
function leaks(sinks, values) {
  const found = []
  for (const [sink, entries] of Object.entries(sinks)) for (const entry of entries) {
    const haystack = text(entry)
    for (const [name, value] of Object.entries(values)) if (forms(value).some(form => haystack.includes(form))) found.push(`${name} → ${sink}: ${haystack.slice(0, 160)}`)
  }
  return found
}

// The scanner itself must catch the encodings it claims to catch, or every later "no leak" result means nothing.
{
  const planted = { a: [`{"q":"${encodeURIComponent(CANARY.answer)}"}`], b: [Buffer.from(`prefix ${CANARY.answer} suffix`).toString('base64')], c: [{ nested: [{ deep: CANARY.answer }] }], d: [Buffer.from(`ab${CANARY.answer}`).toString('base64')] }
  assert.equal(leaks(planted, { answer: CANARY.answer }).length, 4, 'scanner self-test: every planted encoding must be detected')
  assert.equal(leaks({ clean: ['nothing private here', CONTROL.typed] }, { answer: CANARY.answer }).length, 0, 'scanner self-test: no false positives')
}

// ---------------------------------------------------------------------------------------------------------------------
// Sinks. Anything that could carry text off the device or keep it after the panel closes.
const sinks = { liveSend: [], liveFunctionResponses: [], toolResultsWhileAnswerShown: [], liveAudio: [], liveConfig: [], fetch: [], xhr: [], webSocket: [], beacon: [], backend: [], learningModel: [], console: [], storage: [], conversationLog: [], cards: [], remoteSpeech: [] }
const local = { prompts: [], spoken: [] }

const realConsole = { ...console }
for (const method of ['log', 'info', 'warn', 'error', 'debug', 'trace']) console[method] = (...args) => { sinks.console.push(args.map(text).join(' ')) }
const originalFetch = globalThis.fetch
globalThis.fetch = async (input, init) => {
  if (typeof input === 'string' && input.startsWith('data:')) return originalFetch(input, init)
  sinks.fetch.push({ url: String(input), body: init?.body ?? null })
  throw Error('Network is blocked during the screen canary check.')
}
globalThis.XMLHttpRequest = class { open(method, url) { this.url = url } setRequestHeader() {} send(body) { sinks.xhr.push({ url: this.url, body }) } }
globalThis.WebSocket = class { constructor(url) { this.url = url } send(data) { sinks.webSocket.push({ url: this.url, data }) } close() {} }
const storage = () => { const values = new Map(); return { getItem: key => values.get(key) ?? null, setItem: (key, value) => { sinks.storage.push({ key, value }); values.set(key, String(value)) }, removeItem: key => values.delete(key), clear: () => values.clear(), key: () => null, get length() { return values.size } } }
globalThis.localStorage = storage(); globalThis.sessionStorage = storage()

// Fake Gemini Live socket (cloud). Everything sent to it is a cloud sink.
const sessions = []
class FakeSession {
  isClosed = false; queue = []; wake = null
  constructor() { sessions.push(this) }
  push(message) { this.queue.push(message); this.wake?.(); this.wake = null }
  async *receive() { while (!this.isClosed) { if (!this.queue.length) await new Promise(done => { this.wake = done }); while (this.queue.length) yield this.queue.shift() } }
  async send(content, complete) { sinks.liveSend.push({ content, complete }) }
  async sendAudioRealtime(chunk) { sinks.liveAudio.push(chunk) }
  async sendFunctionResponses(responses) { sinks.liveFunctionResponses.push(responses) }
  async close() { this.isClosed = true; this.wake?.() }
}
class FakeAudio { playing = false; protectReplies = false; replyProtected = false; async prepare() {} play() {} interrupt() {} async enableMic() { return false } disableMic() {} async close() {} }
globalThis.orbitCanaryAudio = FakeAudio
globalThis.orbitCanaryAuth = { currentUser: { uid: 'user-a', emailVerified: true, getIdToken: async () => 'isolated-token' } }
globalThis.orbitCanaryModel = (_config, options) => { sinks.liveConfig.push(options); return { connect: async resumption => { sinks.liveConfig.push({ resumption }); return new FakeSession() } } }

// Fake Chrome Prompt API: the on-device model. What it receives is the expected local destination of the canaries.
const promptAPI = {
  async availability() { return 'available' },
  async create(options) {
    const session = { async prompt(messages) { local.prompts.push(messages); return `The screen shows ${CANARY.answer}.` }, destroy() {} }
    options.signal?.addEventListener('abort', () => session.destroy(), { once: true })
    return session
  },
}
globalThis.createImageBitmap = async blob => { local.prompts.push({ imageBytes: Buffer.from(await blob.arrayBuffer()).toString() }); return { close() {} } }
// Speech: one remote voice (would send text to a server) and one on-device voice.
globalThis.SpeechSynthesisUtterance = class { constructor(value) { this.text = value } }
const voices = [{ name: 'Google US English', lang: 'en-US', localService: false }, { name: 'Samantha', lang: 'en-US', localService: true }]
const speechSynthesis = { speaking: false, getVoices: () => voices, speak: utterance => (utterance.voice?.localService ? local.spoken : sinks.remoteSpeech).push(utterance.text), cancel() {} }
globalThis.isSecureContext = true
globalThis.window = { isSecureContext: true, LanguageModel: promptAPI, speechSynthesis }
Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { language: 'en-US', mediaDevices: { getUserMedia: () => { throw Error('The canary check never opens a microphone.') } }, sendBeacon: (url, body) => { sinks.beacon.push({ url, body }); return true } } })

// Fake backend for memory: records every request, stores uploaded turns, and offers them back for learning like the real server.
const uploaded = []
const conversation = { id: 'c1', status: 'active', lastDevice: null, lastTurnAt: '', minutesAgo: 0, turnCount: 0, leaseHere: true, autoContinue: false, nextSeq: 0 }
let claimed = false
const backend = async (method, path, body) => {
  sinks.backend.push({ method, path, body: body ?? null })
  const ok = json => ({ status: 200, json })
  if (path === '/memory/settings') return ok({ available: true, enabled: true, learn: true, offered: true })
  if (path === '/memory/digest') return ok({ text: 'The user prefers short answers.' })
  if (path === '/conversations/current') return ok({ conversation: null })
  if (method === 'POST' && path === '/conversations') return ok({ conversation, turns: [], replay: '' })
  if (path === '/conversations/c1/turns') { uploaded.push(...body.turns); return ok({ conversation }) }
  if (path === '/conversations/extraction/next') return ok(claimed || !uploaded.length ? {} : { conversationId: 'c1' })
  if (path === '/conversations/c1/extraction/claim') { claimed = true; return ok({ claimId: 'k1', userTurns: uploaded.filter(turn => turn.role === 'user').map(turn => turn.text), memories: [], model: 'gemini-3.8-flash', instruction: '', limits: { facts: 5, text: 300 }, categories: [] }) }
  if (path === '/memory/learned/notice') return ok({ items: [] })
  return ok({})
}

const browserSDK = resolve('node_modules/@firebase/ai/dist/esm/index.esm.js')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, resolve: { alias: { 'firebase/ai': browserSDK } }, ssr: { noExternal: ['@firebase/ai'] },
  optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'silent', plugins: [{
    name: 'screen-canary-edges', enforce: 'pre',
    resolveId(id, importer) {
      if (!importer?.includes('/src/lib/')) return
      return ({ './live-audio': '\0canary-audio', './firebase': '\0canary-model', './account': '\0canary-account' })[id]
    },
    load(id) {
      if (id === '\0canary-audio') return 'export const LiveAudio = globalThis.orbitCanaryAudio'
      if (id === '\0canary-model') return 'export const createVoiceModel = (...args) => globalThis.orbitCanaryModel(...args)'
      if (id === '\0canary-account') return `import { initializeApp } from 'firebase/app'
        export const accountAuth = globalThis.orbitCanaryAuth
        export const firebaseApp = initializeApp({ apiKey: 'test-api-key', appId: 'test-app-id', projectId: 'demo-orbit-canary' }, 'screen-canary')`
    },
  }] })

const until = async (condition, what, ms = 4000) => { const end = Date.now() + ms; while (!condition()) { if (Date.now() > end) throw Error(`Timed out waiting for ${what}`); await new Promise(done => setTimeout(done, 15)) } }
const settle = () => new Promise(done => setTimeout(done, 150))
let controller, screen
try {
  const { LiveVoice } = await server.ssrLoadModule('/src/lib/live-voice.ts')
  const { ScreenAwareness } = await server.ssrLoadModule('/src/lib/screen-awareness.ts')
  const { NanoVision, createNanoModel } = await server.ssrLoadModule('/src/lib/nano-vision.ts')
  const { ConversationLog } = await server.ssrLoadModule('/src/lib/conversation.ts')
  const { MemoryStore } = await server.ssrLoadModule('/src/lib/memory.ts')
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')

  const cards = new TaskCardStore(), log = new ConversationLog()
  const memory = new MemoryStore(backend, cards, { extract: async job => { sinks.learningModel.push(job); return [] } })
  const reminders = { tool: async () => ({ status: 'error', error: 'Not used in this check.' }) }
  const track = { readyState: 'live', stop() { this.readyState = 'ended' }, addEventListener() {} }
  const stream = { getTracks: () => [track], getVideoTracks: () => [track] }
  // The real NanoVision and Firebase SDK; only the JPEG encoder is replaced, because Node has no canvas.
  const vision = new NanoVision(createNanoModel, undefined, () => ({ type: 'inlineData', inlineData: { mimeType: 'image/jpeg', data: IMAGE_DATA } }))
  screen = new ScreenAwareness('user-a', () => controller.stop(), vision, async () => stream, async () => ({ pixels: new ArrayBuffer(16), width: 2, height: 2 }))
  controller = new LiveVoice(() => {}, reminders, cards, undefined, screen, undefined, undefined, undefined, undefined, undefined, log, undefined, memory)
  const turn = (session, reply) => { session.push({ type: 'serverContent', outputTranscription: { text: reply }, turnComplete: true }) }
  const recordedLog = () => sinks.conversationLog.push(...log.snapshot().map(entry => ({ ...entry })))

  // 1. An ordinary typed turn: the positive control for the cloud, the conversation log and memory upload.
  assert.equal(await controller.sendText(`Hello ${CONTROL.typed}`), true)
  await until(() => sessions.length === 1, 'the first Live session')
  turn(sessions[0], 'Hi.')
  await until(() => uploaded.some(item => item.text.includes(CONTROL.typed)), 'the typed turn to reach memory')

  // 2. The model asks for the screen. The user types a private question on the card, prepares the local model and approves.
  sessions[0].push({ type: 'toolCall', functionCalls: [{ id: 'screen-1', name: 'request_screen_awareness', args: { action: 'snapshot' } }] })
  await until(() => sinks.liveFunctionResponses.length === 1, 'the screen tool response')
  const requestId = sinks.liveFunctionResponses[0][0].response.requestId
  assert.equal(sinks.liveFunctionResponses[0][0].response.status, 'confirmation_required')
  recordedLog()
  screen.setQuestion(`What does my screen say? ${CANARY.question}`)
  await screen.loadModel()
  await screen.approve(requestId)
  await until(() => screen.snapshot().answer.includes(CANARY.answer), 'the local answer')
  assert.ok(sessions[0].isClosed, 'the cloud session closes before any local analysis')
  // A tool call racing the answer (for example one already queued in the socket) must get nothing private either.
  sinks.toolResultsWhileAnswerShown.push(screen.request({ action: 'status' }), screen.request({ action: 'bogus' }))

  // 3. Later the model asks again in a new session. Approval is remembered, so a fresh local analysis runs while a cloud session exists.
  screen.finish()
  assert.equal(await controller.sendText(`Thanks ${CONTROL.second}`), true)
  await until(() => sessions.length === 2, 'the second Live session')
  turn(sessions[1], 'You are welcome.')
  await until(() => uploaded.some(item => item.text.includes(CONTROL.second)), 'the second typed turn to reach memory')
  sessions[1].push({ type: 'toolCall', functionCalls: [{ id: 'screen-2', name: 'request_screen_awareness', args: { action: 'snapshot', question: 'What changed?' } }] })
  await until(() => sessions[1].isClosed && screen.snapshot().phase === 'result', 'the repeated local analysis')
  recordedLog()

  // 4. Back to the cloud: the model checks screen status, then the conversation ends and memory uploads, pauses and learns.
  screen.finish()
  assert.equal(await controller.sendText(`One more thing ${CONTROL.third}`), true)
  await until(() => sessions.length === 3, 'the third Live session')
  sessions[2].push({ type: 'toolCall', functionCalls: [{ id: 'screen-3', name: 'request_screen_awareness', args: { action: 'status' } }] })
  await until(() => sinks.liveFunctionResponses.some(batch => batch.some(item => item.id === 'screen-3')), 'the status tool response')
  turn(sessions[2], 'Done.')
  await settle(); recordedLog()
  await controller.stop()
  await until(() => sinks.learningModel.length === 1, 'memory learning to run on the uploaded turns')
  await settle()
  sinks.cards.push(...cards.snapshot())

  // Positive controls: each scanned path is live, and the canaries really reached the local model and on-device voice.
  const controls = {
    'typed text reached the cloud session': sinks.liveSend.some(item => text(item).includes(CONTROL.typed)),
    'typed text reached memory upload': sinks.backend.some(item => text(item).includes(CONTROL.third)),
    'typed text reached the learning model': sinks.learningModel.some(item => text(item).includes(CONTROL.typed)),
    'typed text reached the conversation log': sinks.conversationLog.some(item => text(item).includes(CONTROL.typed)),
    // screen-2 starts a local analysis, which closes that cloud session first, so its response is never delivered.
    'screen tool responses reached the cloud session': text(sinks.liveFunctionResponses.flat().map(item => item.id)) === '["screen-1","screen-3"]',
    'the private question reached the local model': local.prompts.some(item => text(item).includes(CANARY.question)),
    'the private image reached the local model': local.prompts.some(item => text(item).includes(CANARY.image)),
    'the local answer was read aloud with the on-device voice': local.spoken.some(item => item.includes(CANARY.answer)),
  }
  for (const [name, passed] of Object.entries(controls)) assert.ok(passed, `positive control failed: ${name}`)

  const found = leaks(sinks, { ...CANARY, imageData: IMAGE_DATA })
  assert.deepEqual(found, [], `private screen content leaked:\n${found.join('\n')}`)
  const counts = Object.entries(sinks).map(([name, entries]) => `${name}=${entries.length}`).join(' ')
  process.stdout.write(`ORBIT_SCREEN_CANARY_CHECK success: across 3 Live sessions, 2 local analyses and a memory upload, pause and learning run, the private question, image and answer reached only the local model and the on-device voice. Scanned sinks: ${counts}. Controls: ${Object.keys(controls).length} passed.\n`)
} finally {
  screen?.dispose(); await controller?.stop().catch(() => {})
  Object.assign(console, realConsole); globalThis.fetch = originalFetch
  await server.close()
}
