// Hybrid task runner checks (spec: .kiro/specs/hybrid-inference). Uses the real Firebase AI browser SDK with a fake
// Chrome Prompt API and a fake cloud endpoint; no real model, account or network is used. It doesn't prove Gemini Nano
// ran on this machine; see the manual checks in the spec.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import { createServer } from 'vite'

const fixture = JSON.parse(await readFile('../../shared/fixtures/hybrid-routing.json'))
const browserSDK = resolve('node_modules/@firebase/ai/dist/esm/index.esm.js')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false },
  resolve: { alias: { 'firebase/ai': browserSDK } }, ssr: { noExternal: ['@firebase/ai'] },
  optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
    name: 'hybrid-check-app', enforce: 'pre',
    resolveId(source) { if (source === './hybrid-firebase') return '\0hybrid-test-app'; if (source === './account') return '\0hybrid-test-account' },
    load(id) {
      if (id === '\0hybrid-test-account') return `export const accountAuth = { currentUser: { uid: 'u' } }`
      if (id === '\0hybrid-test-app') return `import { initializeApp } from 'firebase/app'
      const app = initializeApp({ apiKey: 'test-api-key', appId: 'test-app-id', projectId: 'demo-orbit-hybrid' }, 'hybrid-check')
      export const hybridApp = () => app` },
  }] })

// Fake cloud: records each generateContent request and answers with the queued text.
const originalFetch = globalThis.fetch, cloudRequests = [], cloudAnswers = []
globalThis.fetch = async (input, init) => {
  const url = String(input)
  if (url.startsWith('data:')) return originalFetch(input, init)
  if (!url.includes(':generateContent')) throw Error(`Unexpected network request: ${url}`)
  const body = JSON.parse(init.body)
  cloudRequests.push({ url, body })
  const text = cloudAnswers.shift() ?? 'cloud answer'
  return new Response(JSON.stringify({ candidates: [{ content: { role: 'model', parts: [{ text }] }, finishReason: 'STOP', index: 0 }] }), { status: 200, headers: { 'Content-Type': 'application/json' } })
}
// Fake Chrome Prompt API: the on-device model.
let availability = 'available'
const localPrompts = [], localAnswers = []
const fakeAPI = {
  async availability() { return availability },
  async create(options) { return { async prompt(messages, promptOptions) { localPrompts.push({ messages, promptOptions, createOptions: options }); return localAnswers.shift() ?? 'local answer' }, destroy() {} } },
}
const storage = new Map()
globalThis.localStorage = { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, String(value)), removeItem: key => storage.delete(key) }
globalThis.isSecureContext = true
globalThis.window = { LanguageModel: fakeAPI }

try {
  const hybrid = await server.ssrLoadModule('/src/lib/hybrid-task.ts')
  const { route, runHybrid, browserDeps, framed, HybridError, setCloudFallback, cloudFallbackAllowed } = hybrid

  // 1. Routing: every shared vector (requirement 8.2).
  for (const vector of fixture.vectors) assert.equal(route(vector.task, vector.platform, vector), vector.route, vector.name)

  // 2. The real SDK path: short input runs on the device, PREFER_ON_DEVICE, labelled on_device.
  localAnswers.push('Sam wants to move the hike to Sunday; the trail is still open.')
  const local = await runHybrid({ task: 'card_summary', prompt: framed('Sam: can we do Sunday instead?') })
  assert.equal(local.source, 'on_device'); assert.equal(local.model, 'gemini-nano'); assert.equal(cloudRequests.length, 0, 'nothing went to the cloud')
  assert.match(JSON.stringify(localPrompts[0].messages), /BEGIN DATA/); assert.match(JSON.stringify(localPrompts[0].createOptions.initialPrompts), /at most 120 words/)

  // 3. Over the local budget: straight to the cloud model, no local attempt (H2).
  const before = localPrompts.length
  cloudAnswers.push('A long thread about the launch.')
  const long = await runHybrid({ task: 'card_summary', prompt: framed('x'.repeat(20000)) })
  assert.equal(long.source, 'in_cloud'); assert.equal(localPrompts.length, before, 'no local attempt for over-budget input')
  assert.ok(cloudRequests.at(-1).url.includes(`models/${hybrid.hybridSettings.tasks.card_summary.cloudModel}:generateContent`))

  // 4. No local model (H3): cloud.
  availability = 'downloadable'
  cloudAnswers.push('Cloud summary.')
  assert.equal((await runHybrid({ task: 'card_summary', prompt: 'short' })).source, 'in_cloud')

  // 5. Fallback off and no local model (H4): refused, nothing sent.
  setCloudFallback(false); assert.equal(cloudFallbackAllowed(), false)
  const sent = cloudRequests.length
  await assert.rejects(runHybrid({ task: 'card_summary', prompt: 'short' }), error => error instanceof HybridError && error.code === 'local_unavailable')
  assert.equal(cloudRequests.length, sent, 'nothing sent with fallback off')
  // ...but with a local model, fallback off still runs locally and never falls back.
  availability = 'available'; localAnswers.push('Local only.')
  assert.equal((await runHybrid({ task: 'card_summary', prompt: 'short' })).source, 'on_device')
  setCloudFallback(true)

  // 6. JSON tasks: the schema goes to the cloud and, as a response constraint, to the device.
  const { Schema } = await server.ssrLoadModule('firebase/ai')
  const schema = Schema.object({ properties: { name: Schema.string(), description: Schema.string() } })
  localAnswers.push('{"name":"Weekly Groceries","description":"Orders the usual groceries."}')
  const named = await runHybrid({ task: 'workflow_title', prompt: framed('1. Open shop.example'), schema })
  assert.deepEqual(named.value, { name: 'Weekly Groceries', description: 'Orders the usual groceries.' })
  assert.equal(localPrompts.at(-1).promptOptions.responseConstraint.type, 'object')

  // 7. Invalid local JSON (H5): one cloud retry for memory learning only, labelled in_cloud.
  localAnswers.push('not json'); cloudAnswers.push('{"operations":[]}')
  const learned = await runHybrid({ task: 'memory_learning', prompt: 'What the user said: - I like tea', instruction: 'Find facts.', cloudModel: 'gemini-3.8-flash', schema, validate: value => Array.isArray(value.operations) })
  assert.equal(learned.source, 'in_cloud'); assert.deepEqual(learned.value, { operations: [] })
  assert.match(cloudRequests.at(-1).url, /gemini-3\.8-flash/); assert.equal(cloudRequests.at(-1).body.systemInstruction.parts[0].text, 'Find facts.')
  // A task without the retry fails instead of using bad output.
  localAnswers.push('not json')
  await assert.rejects(runHybrid({ task: 'workflow_title', prompt: 'x', schema }), error => error.code === 'invalid_output')

  // 8. Fake deps: the source label comes from the branch the runner took; the runner has no tools or history.
  const calls = []
  const deps = { platform: 'macos', localReady: async () => true, fallbackAllowed: () => true, now: () => 0,
    generate: async (mode, prompt, params) => { calls.push({ mode, prompt, params }); return { text: 'Rewritten.', source: 'on_device' } } }
  const rewritten = await runHybrid({ task: 'draft_rewrite', prompt: 'Hello' }, deps)
  assert.equal(rewritten.model, 'apple-foundation-models'); assert.equal(calls[0].mode, 'prefer_on_device')
  assert.deepEqual(Object.keys(calls[0].params).sort(), ['cloudModel', 'instruction', 'maxOutputTokens', 'schema'])
  await assert.rejects(runHybrid({ task: 'offline_reminder', prompt: 'remind me' }, { ...deps, platform: 'android' }), error => error.code === 'unsupported')

  // 9. Offline reminder capture: local only, validated with the reminder rules (H9, H10, H11).
  const { draftReminder, isReminderRequest } = await server.ssrLoadModule('/src/lib/offline-capture.ts')
  assert.equal(isReminderRequest('Remind me to call Mum at 6'), true); assert.equal(isReminderRequest('what’s the weather'), false); assert.equal(isReminderRequest('Don’t let me forget the keys'), true)
  const now = new Date('2026-11-21T10:00:00Z')
  const offline = (answer, ready = true) => ({ platform: 'web', localReady: async () => ready, fallbackAllowed: () => true, now: () => 0,
    generate: async mode => { assert.equal(mode, 'only_on_device', 'offline capture never allows the cloud'); return { text: answer, source: 'on_device' } } })
  const draft = await draftReminder('remind me to call Mum at 6 pm', now, 'Europe/London', offline('{"isReminder":true,"title":"Call Mum","dueLocal":"2026-11-21T18:00"}'))
  assert.equal(draft.title, 'Call Mum'); assert.equal(draft.dueAt, '2026-11-21T18:00:00.000Z'); assert.equal(draft.source, 'on_device')
  const relative = await draftReminder('remind me in 20 minutes to stretch', now, 'Europe/London', offline('{"isReminder":true,"title":"Stretch","delayMinutes":20}'))
  assert.equal(relative.dueAt, '2026-11-21T10:20:00.000Z')
  // A local model sometimes returns both times. The user's own words decide, so "at 9 tomorrow" never becomes "in 2 hours".
  const both = '{"isReminder":true,"title":"Send scope","delayMinutes":120,"dueLocal":"2026-11-22T09:00"}'
  assert.equal((await draftReminder('remind me at 9 tomorrow to send the scope', now, 'Europe/London', offline(both))).dueAt, '2026-11-22T09:00:00.000Z')
  assert.equal((await draftReminder('remind me in 2 hours to send the scope', now, 'Europe/London', offline(both))).dueAt, '2026-11-21T12:00:00.000Z')
  // A task with no cloud model must not hand Firebase an empty model name: the SDK refuses it, even on-device only.
  const { hybridParams } = await server.ssrLoadModule('/src/lib/hybrid-task.ts')
  const localOnly = hybridParams('only_on_device', { instruction: 'x', cloudModel: '', maxOutputTokens: 128 })
  assert.equal(localOnly.mode, 'only_on_device'); assert.equal(localOnly.inCloudParams, undefined)
  assert.equal(hybridParams('prefer_on_device', { instruction: 'x', cloudModel: 'm', maxOutputTokens: 128 }).inCloudParams.model, 'm')
  assert.equal(await draftReminder('remind me what you can do', now, 'Europe/London', offline('{"isReminder":false}')), null)
  await assert.rejects(draftReminder('remind me yesterday', now, 'Europe/London', offline('{"isReminder":true,"title":"Old","dueLocal":"2026-11-20T09:00"}')), /already passed/)
  let generated = false
  await assert.rejects(draftReminder('remind me to stretch', now, 'Europe/London', { ...offline('{}', false), generate: async () => { generated = true; return { text: '{}', source: 'on_device' } } }), error => error.code === 'local_unavailable')
  assert.equal(generated, false, 'nothing is sent without a local model')

  // Offline capture's own code is loaded when the app opens, so it doesn't need the network later.
  assert.match(await readFile('src/app/App.tsx', 'utf8'), /useEffect\(\(\) => \{ void prepareOfflineCapture\(\) \}, \[\]\)/, 'the app prepares offline capture while online')

  // 10. Draft rewrites become new reviews through the existing intents; the model has no rewrite operation (H8).
  const { rewriteTarget, WorkspaceStore } = await server.ssrLoadModule('/src/lib/workspace.ts')
  const email = { service: 'gmail', tool: 'gmail.send', status: 'pending', preview: { emailPreview: {} }, arguments: { to: ['sam@example.com'], cc: [], subject: 'Hike', body: 'Hi Sam, can we move it?', replyToMessageId: null } }
  const target = rewriteTarget(email)
  assert.equal(target.intent, 'mail.send'); assert.equal(target.text, 'Hi Sam, can we move it?')
  assert.deepEqual(target.params('Sunday?'), { to: ['sam@example.com'], subject: 'Hike', body: 'Sunday?' })
  const chat = rewriteTarget({ service: 'chat', tool: 'send_message', status: 'pending', preview: { chatPreview: {} }, arguments: { conversationId: 'spaces/AAA', messageText: 'Ship it', threadId: 'spaces/AAA/threads/1' } })
  assert.deepEqual(chat.params('Ship it today'), { conversationId: 'spaces/AAA', text: 'Ship it today', threadId: 'spaces/AAA/threads/1' })
  assert.equal(rewriteTarget({ ...email, tool: 'calendar.create' }), null)
  const store = new WorkspaceStore({ uid: 'u', getIdToken: async () => 't' }, { recordWorkspace() {}, recordGoogle() {} })
  assert.equal((await store.tool({ operation: 'rewrite', taskId: 'x' })).status, 'error', 'the model can’t ask for a rewrite')

  // 11. Card summaries and rewrites stay in the card: the hybrid UI can't reach the Live session, the conversation log or memory (requirement 4.2).
  const ui = await readFile('src/app/HybridActions.tsx', 'utf8')
  for (const module of ['live-voice', 'use-live-voice', 'conversation', 'memory', 'task-cards']) assert.ok(!new RegExp(`from '\\.\\./lib/${module}'`).test(ui), `HybridActions must not import ${module}`)
  assert.ok(!/localStorage|sessionStorage|indexedDB/.test(ui), 'summaries are not stored')

  console.log(`ORBIT_HYBRID_CHECK success: ${fixture.vectors.length} routing vectors, the real Firebase SDK on-device and cloud paths with source labels, over-budget input skipping the device, fallback off sending nothing, response constraints, one cloud retry for invalid learning output, local-only offline reminders validated by the reminder rules, and rewrites as new reviews passed.`)
} finally {
  globalThis.fetch = originalFetch
  await server.close()
}
