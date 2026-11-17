import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'

// Simulated component DOM; no real accounts, microphone, OAuth, or OS permissions.
const dom = new JSDOM('<!doctype html><div id="root"></div>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'Element', 'Node']) globalThis[key] = dom.window[key]
Object.defineProperty(globalThis, 'navigator', { configurable: true, value: dom.window.navigator })
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
  name: 'setup-component-service-labels', enforce: 'pre',
  resolveId(id, importer) { if (id === '../lib/workspace' && importer?.endsWith('/SetupCard.tsx')) return '\0setup-labels' },
  load(id) { if (id === '\0setup-labels') return 'export const googleServices = {gmail:"Gmail",chat:"Google Chat",calendar:"Google Calendar",docs:"Google Docs",sheets:"Google Sheets"}' },
}] })
const memory = new Map(), storage = { getItem: key => memory.get(key), setItem: (key, value) => memory.set(key, value) }
const readiness = { googleConfigured: false, googleConnections: 0, googleServices: [], notificationsEnabled: false, voiceEnabled: false, screenReady: false }
const root = createRoot(document.getElementById('root'))
try {
  const { SetupStore } = await server.ssrLoadModule('/src/lib/setup.ts')
  const store = new SetupStore('alice', () => readiness, storage)
  const fixtures = JSON.parse(await readFile('../../shared/fixtures/setup.json'))
  for (const args of fixtures.invalidGoogle) {
    assert.equal(store.tool(args).status, 'error', JSON.stringify(args))
    assert.equal(store.snapshot().index, 0); assert.deepEqual(store.snapshot().services, [])
  }
  assert.equal(store.choose('next').status, 'error', 'Spoken yes cannot invent a connection')
  store.tool({ action: 'services', step: 'google', services: ['gmail', 'docs'] })
  assert.equal(store.choose('prepare').status, 'error', 'Host configuration is not a user permission')
  readiness.googleConfigured = true
  assert.equal(store.choose('prepare').status, 'requires_tap')
  assert.equal(store.status().externalActionExecuted, false)
  assert.equal(store.status().permissionGrantedByTool, false)
  readiness.googleConnections = 1; readiness.googleServices = ['gmail']
  assert.equal(store.choose('next').status, 'error', 'The selected Docs grant is missing')
  readiness.googleServices.push('docs')
  assert.equal(store.choose('next').step, 'notifications')
  assert.equal(store.choose('next').status, 'error')
  assert.equal(store.choose('prepare').status, 'requires_tap')
  assert.equal(readiness.notificationsEnabled, false)
  readiness.notificationsEnabled = true
  store.choose('next'); assert.equal(store.step.id, 'voice')
  assert.equal(store.choose('next').status, 'error')
  readiness.voiceEnabled = true; store.choose('next'); assert.equal(store.step.id, 'screen')
  assert.equal(store.choose('prepare').status, 'requires_tap'); assert.equal(readiness.screenReady, false)
  store.choose('skip'); assert.equal(store.step.id, 'done'); store.choose('next')
  assert.equal(store.snapshot().active, false)
  const restored = new SetupStore('alice', () => readiness, storage)
  assert.equal(restored.snapshot().active, false); assert.deepEqual(restored.snapshot().services, ['gmail', 'docs'])
  assert.equal(new SetupStore('bob', () => readiness, storage).snapshot().active, true)
  restored.restart(); assert.equal(restored.step.id, 'google')
  restored.choose('skip'); restored.choose('back'); assert.equal(restored.step.id, 'google')
  restored.choose('dismiss'); assert.equal(restored.tool({ action: 'skip', step: 'google' }).status, 'error')
  restored.dispose(); assert.equal(restored.tool({ action: 'restart' }).status, 'error')
  const unavailableStorage = new SetupStore('alice', () => readiness, { getItem: () => { throw Error() }, setItem: () => { throw Error() } })
  unavailableStorage.choose('skip'); assert.equal(unavailableStorage.step.id, 'notifications'); assert.match(unavailableStorage.snapshot().error, /Device storage/)

  // The visible choices and Live tool use the same store. OAuth is an explicit link.
  const { default: SetupCard } = await server.ssrLoadModule('/src/app/SetupCard.tsx')
  const ui = new SetupStore('ui', () => readiness, storage)
  let mic = 0, alerts = 0, screen = 0, connects = 0, stopped = 0
  let workspaceState = { busy: false, error: '', status: { configured: false, connections: [] }, authorizationUrl: '', authorizationServices: [] }
  const workspace = { subscribe: () => () => {}, snapshot: () => workspaceState, connect: async services => { connects++; assert.deepEqual(services, ['gmail']) }, refresh: async () => {} }
  const props = { store: ui, workspace, onVoice: () => mic++, onNotifications: async () => alerts++, onScreen: () => screen++, onStopVoice: () => stopped++ }
  const render = () => act(async () => { root.render(createElement(SetupCard, props)) })
  const button = label => [...document.querySelectorAll('button')].find(node => node.textContent === label)
  await render(); assert.equal(mic + alerts + screen + connects + stopped, 0, 'Rendering cannot request permissions or connect accounts')
  assert.equal(button('Connect Google account').disabled, true)
  await act(async () => { document.querySelector('input[type=checkbox]').click() })
  assert.deepEqual(ui.snapshot().services, ['gmail'])
  workspaceState = { ...workspaceState, status: { configured: true, connections: [] } }; await render()
  await act(async () => button('Connect Google account').click()); assert.equal(connects, 1); assert.equal(stopped, 0)
  workspaceState = { ...workspaceState, authorizationUrl: 'https://accounts.google.com/o/oauth2/v2/auth', authorizationServices: ['docs'] }; await render()
  assert.equal(document.querySelector('a'), null, 'An old authorization link for different apps stays hidden')
  workspaceState = { ...workspaceState, authorizationServices: ['gmail'] }; await render(); assert.ok(document.querySelector('a'))
  await act(async () => ui.choose('skip')); assert.match(document.body.textContent, /Want reminder notifications/)
  await act(async () => button('Talk through setup').click()); assert.equal(mic, 1)
  await act(async () => ui.choose('skip')); await act(async () => ui.choose('skip'))
  await act(async () => button('Open screen setup').click()); assert.equal(screen, 1); assert.equal(alerts, 0)
  await act(async () => ui.choose('dismiss')); assert.equal(document.querySelector('aside'), null)
  console.log('ORBIT_SETUP_CHECK success: shared validation, actual grants, button/tool parity, permissions, account isolation, persistence, and optional setup DOM passed.')
} finally { await act(async () => root.unmount()); await server.close(); dom.window.close() }
