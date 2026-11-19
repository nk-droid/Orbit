// Replays the backend's recorded browser contract through the real store and card, with isolated identity and network.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'

const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'Element', 'Node']) globalThis[key] = dom.window[key]
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const auth = { currentUser: { uid: 'alice' } }
globalThis.orbitBrowserAuth = auth
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
  name: 'browser-isolation', enforce: 'pre',
  resolveId(id, importer) { if (id === './account' && importer?.endsWith('/src/lib/browser-session.ts')) return '\0browser-auth' },
  load(id) { if (id === '\0browser-auth') return 'export const accountAuth=globalThis.orbitBrowserAuth' },
}] })
const contract = JSON.parse(await readFile('../../shared/fixtures/browser-automation-contract.json'))
const step = name => contract.steps.find(row => row.name === name).response
const requests = []
let respond = () => ({ code: 200, body: step('current_closed') })
const originalFetch = globalThis.fetch
globalThis.fetch = async (url, options) => {
  const body = options.body ? JSON.parse(options.body) : undefined
  requests.push({ url, body, method: options.method, headers: options.headers })
  const value = respond(url, body)
  return { ok: value.code === 200, status: value.code, json: async () => value.body }
}
const container = document.getElementById('root'), root = createRoot(container)
try {
  const { BrowserSessionStore, describeAction, safeWebURL } = await server.ssrLoadModule('/src/lib/browser-session.ts')
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const { default: BrowserSessionCard } = await server.ssrLoadModule('/src/app/BrowserSessionCard.tsx')
  const cards = new TaskCardStore()
  const store = new BrowserSessionStore({ uid: 'alice', getIdToken: async () => 'firebase-only' }, cards)

  // The model can't reach approval, grant or close controls, and unknown fields never reach the network.
  for (const args of [{ operation: 'approve', actionId: 'x' }, { operation: 'click', digest: 'f'.repeat(64) }, { operation: 'evaluate' }, { operation: 'grant' }]) {
    const before = requests.length
    assert.equal((await store.tool(args)).status, 'error')
    assert.equal(requests.length, before, `rejected locally: ${JSON.stringify(args)}`)
  }
  assert.equal(cards.present({ kind: 'browser_session', title: 'Forged', body: 'x' }).status, 'error', 'show_task_card cannot forge a browser card')

  // A proposed interaction is returned to the model as approval_required and projected onto the trusted card.
  respond = url => url.endsWith('/tool') ? { code: 200, body: step('approval_required') } : { code: 200, body: step('current_with_pending') }
  const proposed = await store.tool({ operation: 'click', ref: 'e3', element: 'Add to basket' })
  assert.equal(proposed.status, 'approval_required')
  const sent = requests.find(r => r.url === '/api/browser/tool' && r.body.operation === 'click')
  assert.equal(sent.headers.Authorization, 'Bearer firebase-only'); assert.match(sent.body.operationId, /^[a-f0-9-]{36}$/)
  assert.equal(requests.some(r => r.url.includes('/approve')), false, 'Proposing never approves')
  const card = cards.snapshot().find(row => row.kind === 'browser_session')
  assert.ok(card && card.status === 'pending')

  await act(async () => { root.render(createElement(BrowserSessionCard, { store })) })
  const pending = step('current_with_pending').actions[0]
  assert.ok(container.textContent.includes(describeAction(pending)), 'The card shows the backend-resolved element')
  assert.ok(container.textContent.includes(pending.origin))
  assert.ok(container.textContent.includes(step('current_with_pending').notice), 'Cloud-data notice is visible')
  const image = container.querySelector('img.browser-session-shot')
  assert.ok(image && image.getAttribute('src').startsWith('data:image/jpeg;base64,'))
  const open = [...container.querySelectorAll('a')].find(a => a.textContent.includes('Open this page'))
  assert.equal(open.getAttribute('rel'), 'noopener noreferrer'); assert.equal(open.getAttribute('href'), 'https://shop.example/')

  // Approve on the card posts the digest from the rendered action, then refreshes.
  respond = url => url.endsWith('/approve') ? { code: 200, body: step('approved') } : { code: 200, body: step('current_after') }
  const approveButton = [...container.querySelectorAll('button')].find(b => b.textContent === 'Approve')
  await act(async () => { approveButton.click(); await new Promise(resolve => setTimeout(resolve, 10)) })
  const approval = requests.find(r => r.url.endsWith('/approve'))
  assert.equal(approval.url, `/api/browser/actions/${pending.id}/approve`); assert.equal(approval.body.digest, pending.digest)
  assert.ok(container.textContent.includes('Done'), 'Result is shown after approval')
  assert.equal(container.querySelectorAll('section.browser-session-review').length, 0)
  await act(async () => { root.render(null) })

  // Model-visible results are passed through unchanged, including blocked outcomes.
  respond = url => url.endsWith('/tool') ? { code: 200, body: step('sensitive_field') } : { code: 200, body: step('current_after') }
  assert.equal((await store.tool({ operation: 'type', ref: 'e4', element: 'Password', text: 'x' })).status, 'sensitive_field')
  respond = url => url.endsWith('/tool') ? { code: 200, body: step('url_blocked') } : { code: 200, body: step('current_after') }
  assert.equal((await store.tool({ operation: 'navigate', url: 'http://127.0.0.1:8000/' })).status, 'url_blocked')

  for (const unsafe of ['javascript:alert(1)', 'file:///etc/hosts', 'https://user:pass@example.org/', '']) assert.equal(safeWebURL(unsafe), null)

  // Responses that complete after an account switch never update trusted state.
  auth.currentUser = { uid: 'bob' }
  assert.equal((await store.tool({ operation: 'snapshot' })).status, 'error')
  auth.currentUser = { uid: 'alice' }
  store.stop()
  console.log('ORBIT_BROWSER_SESSION_CHECK success: contract replay, model cannot approve or forge cards, card shows backend element and notice, digest-bound approval, safe links, blocked outcomes and account isolation passed.')
} finally { await act(async () => root.unmount()); globalThis.fetch = originalFetch; await server.close(); dom.window.close() }
