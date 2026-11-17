// Offline adapter checks. Uses the real Firebase browser SDK with a fake Prompt
// API; it does not claim that Gemini Nano ran on the machine or capture a screen.
import assert from 'node:assert/strict'
import { resolve } from 'node:path'
import { createServer } from 'vite'
const browserSDK = resolve('node_modules/@firebase/ai/dist/esm/index.esm.js')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false },
  resolve: { alias: { 'firebase/ai': browserSDK } },
  ssr: { noExternal: ['@firebase/ai'] },
  optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
    name: 'nano-offline-check',
    enforce: 'pre',
    resolveId(source) {
      if (source === './account' || source.endsWith('/src/lib/account.ts')) return '\0nano-test-account'
    },
    load(id) {
      if (id === '\0nano-test-account') return `import { initializeApp } from 'firebase/app';
        export const firebaseApp = initializeApp({apiKey:'test-api-key',appId:'test-app-id',projectId:'demo-orbit-nano'},'nano-check');`
    },
  }] })
const originalFetch = globalThis.fetch
const oldWindow = globalThis.window, oldSecure = globalThis.isSecureContext
let networkCalls = 0, blockedFallbacks = 0, sessions = [], prompts = [], creates = 0, probes = []
globalThis.fetch = async (input, ...args) => {
  if (typeof input === 'string' && input.startsWith('data:')) return originalFetch(input, ...args)
  if (String(input).startsWith('firebase-on-device-only:')) { blockedFallbacks++; throw Error('Non-network inference guard') }
  networkCalls++; throw Error('Network access is blocked during the local-only check.')
}
globalThis.createImageBitmap = async blob => ({ type: blob.type, close() {} })
const fakeAPI = {
  async availability(options) { probes.push(options); return 'available' },
  async create(options) {
    creates++
    const session = { destroyed: false, async prompt(messages) { prompts.push(messages); return 'Status READY; total 42.' }, destroy() { this.destroyed = true } }
    options.signal?.addEventListener('abort', () => session.destroy(), { once: true })
    sessions.push(session); return session
  },
}
globalThis.isSecureContext = true
globalThis.window = { LanguageModel: fakeAPI }
const encoded = () => ({ type: 'inlineData', inlineData: { mimeType: 'image/png', data: 'iVBORw0KGgo=' } })
const frame = { width: 2, height: 2, pixels: new ArrayBuffer(16) }
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r }); return { promise, resolve } }
let vision
try {
  const { NanoVision, nanoModalities, createNanoModel } = await server.ssrLoadModule('/src/lib/nano-vision.ts')
  vision = new NanoVision(createNanoModel, undefined, encoded)
  await vision.load(() => {})
  assert.equal(await vision.infer(frame, 'Read the generated fixture.'), 'Status READY; total 42.')
  assert.equal(creates, 1)
  assert.ok(probes.every(options => options.expectedInputs.some(input => input.type === 'image')))
  assert.equal(prompts[0][0].content[1].type, 'image')
  vision.close(); assert.ok(sessions.every(session => session.destroyed), 'Stop must destroy Prompt API sessions')
  assert.equal(networkCalls, 0, 'The actual Firebase browser SDK must not make a cloud request')
  // SDK 3.1.0 routes to cloud if its internal adapter is absent, even with
  // ONLY_ON_DEVICE. Inject that dependency failure to verify the second guard.
  vision = new NanoVision(signal => { const model = createNanoModel(signal); model.chromeAdapter = undefined; return model }, undefined, encoded)
  await vision.load(() => {})
  await assert.rejects(vision.infer(frame, 'Private dependency-failure fixture'), /No cloud fallback/)
  assert.equal(blockedFallbacks, 1); assert.equal(networkCalls, 0)

  let factoryCalls = 0
  const factory = () => { factoryCalls++; throw Error('Must not create a model') }
  globalThis.window = {}
  vision = new NanoVision(factory)
  await assert.rejects(vision.load(() => {}), /desktop Chrome/)
  assert.equal(factoryCalls, 0, 'Missing Prompt API must fail before SDK model creation')
  globalThis.window = { LanguageModel: fakeAPI }; globalThis.isSecureContext = false
  await assert.rejects(vision.load(() => {}), /desktop Chrome/); assert.equal(factoryCalls, 0)
  globalThis.isSecureContext = true
  const unavailable = { availability: async () => 'unavailable' }
  vision = new NanoVision(factory, () => unavailable)
  await assert.rejects(vision.load(() => {}), /unavailable/); assert.equal(factoryCalls, 0)

  let signal, mode = 'on_device', progress = [], inference = null, calls = 0
  const model = { initializeDeviceModel: async callback => { callback(0.42) }, generateContent: async () => {
    calls++; return inference ? inference.promise : { response: { inferenceSource: mode, text: () => 'Local answer' } }
  } }
  const ready = () => fakeAPI
  vision = new NanoVision(value => { signal = value; return model }, ready, encoded)
  await vision.load(value => progress.push(value)); assert.deepEqual(progress, [42, 100])
  mode = 'in_cloud'
  await assert.rejects(vision.infer(frame, 'Private question'), /not marked as on-device/)
  assert.ok(signal.aborted)
  mode = 'on_device'
  await vision.load(() => {})
  const before = calls
  await assert.rejects(vision.infer(frame, 'x'.repeat(1001)), /1,000/)
  assert.equal(calls, before)
  vision.close()

  // Default frame encoder validates the buffer before any model prompt is sent.
  vision = new NanoVision(() => model, ready)
  await vision.load(() => {})
  await assert.rejects(vision.infer({ width: 0, height: 2, pixels: new ArrayBuffer(16) }, 'Read'), /Invalid local screen frame/)
  assert.equal(calls, before)

  const loading = deferred()
  vision = new NanoVision(value => { signal = value; return { ...model, initializeDeviceModel: () => loading.promise } }, ready, encoded)
  const preparing = vision.load(() => {})
  await new Promise(resolve => setTimeout(resolve, 0))
  vision.close(); loading.resolve()
  await assert.rejects(preparing, error => error.name === 'AbortError')
  assert.ok(signal.aborted)

  vision = new NanoVision(() => model, ready, encoded)
  await vision.load(() => {})
  inference = deferred()
  const late = vision.infer(frame, 'Private frame')
  await assert.rejects(vision.infer(frame, 'Concurrent frame'), /another frame/)
  vision.close()
  await vision.load(() => {})
  inference.resolve({ response: { inferenceSource: 'on_device', text: () => 'Late private answer' } })
  await assert.rejects(late, error => error.name === 'AbortError')
  inference = null
  assert.equal(await vision.infer(frame, 'New local request'), 'Local answer', 'Old cancellation must not stop a replacement model')
  assert.equal(networkCalls, 0)
  assert.deepEqual(nanoModalities.expectedOutputs, [{ type: 'text', languages: ['en'] }])
  console.log('NANO_ADAPTER_CHECK passed: real Firebase browser SDK routes image input on-device; no network fallback, unavailable-browser guard, progress, response-source checks, and stop/replacement cancellation verified with a fake Chrome model.')
} finally {
  vision?.close(); globalThis.fetch = originalFetch
  globalThis.window = oldWindow; globalThis.isSecureContext = oldSecure
  delete globalThis.createImageBitmap
  await server.close()
}
