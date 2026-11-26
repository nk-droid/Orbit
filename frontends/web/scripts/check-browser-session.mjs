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

  // A confirmation dialog: the card shows what the page asks, with Accept and Dismiss. Dismiss posts the review's reject.
  respond = url => url.endsWith('/reject') ? { code: 200, body: step('dialog_dismissed') } : { code: 200, body: step('current_with_dialog') }
  await store.refresh(true)
  await act(async () => { root.render(createElement(BrowserSessionCard, { store })) })
  const dialogReview = step('current_with_dialog').actions.find(a => a.tool === 'dialog' && a.status === 'pending_approval')
  assert.ok(container.textContent.includes('The page asks: "Delete this list?'), 'the dialog text is on the card')
  const labels = [...container.querySelectorAll('section.browser-session-review button')].map(b => b.textContent)
  assert.deepEqual(labels, ['Accept', 'Dismiss'])
  const dismiss = [...container.querySelectorAll('button')].find(b => b.textContent === 'Dismiss')
  await act(async () => { dismiss.click(); await new Promise(resolve => setTimeout(resolve, 10)) })
  assert.ok(requests.some(r => r.url === `/api/browser/actions/${dialogReview.id}/reject`))
  assert.equal(step('dialog_open').status, 'dialog_open'); assert.equal(step('dialog_open').dialog.kind, 'confirm')
  await act(async () => { root.render(null) })

  // Scroll and hover pass straight through as reads; the new fields reach the backend.
  respond = url => url.endsWith('/tool') ? { code: 200, body: step('scroll') } : { code: 200, body: step('current_after') }
  assert.equal((await store.tool({ operation: 'scroll', direction: 'bottom' })).scroll.atEnd, true)
  assert.equal(requests.findLast(r => r.url === '/api/browser/tool').body.direction, 'bottom')
  respond = url => url.endsWith('/tool') ? { code: 200, body: step('hover') } : { code: 200, body: step('current_after') }
  assert.match((await store.tool({ operation: 'hover', ref: 'e3', element: 'Products' })).snapshot, /Laptops/)
  respond = url => url.endsWith('/tool') ? { code: 200, body: step('dialog_open') } : { code: 200, body: step('current_after') }
  await store.tool({ operation: 'dialog', accept: false })
  assert.equal(requests.findLast(r => r.url === '/api/browser/tool').body.accept, false)

  // Screenshots: the card asks, the user allows, and only then does a result carry an image for the model.
  respond = url => url.endsWith('/tool') ? { code: 200, body: step('screenshot_permission_required') } : { code: 200, body: step('current_screenshot_requested') }
  const asked = await store.tool({ operation: 'screenshot' })
  assert.equal(asked.status, 'permission_required'); assert.equal(asked.modelImage, undefined)
  await act(async () => { root.render(createElement(BrowserSessionCard, { store })) })
  assert.ok(container.textContent.includes('Orbit wants to see this page') && container.textContent.includes('sent to Gemini'))
  respond = url => url.endsWith('/screenshots') ? { code: 200, body: step('screenshots_allowed') } : { code: 200, body: step('screenshots_allowed') }
  const allow = [...container.querySelectorAll('button')].find(b => b.textContent === 'Let Orbit see this browser')
  await act(async () => { allow.click(); await new Promise(resolve => setTimeout(resolve, 10)) })
  const permission = requests.findLast(r => r.url.endsWith('/screenshots'))
  assert.deepEqual(permission.body, { allow: true, via: 'card' }); assert.match(permission.url, /^\/api\/browser\/sessions\/[^/]+\/screenshots$/)
  assert.ok(container.textContent.includes('Stop sharing screenshots'))
  respond = url => url.endsWith('/tool') ? { code: 200, body: step('screenshot') } : { code: 200, body: step('screenshots_allowed') }
  let shot; await act(async () => { shot = await store.tool({ operation: 'screenshot' }) })
  assert.equal(shot.modelImage.mimeType, 'image/jpeg'); assert.ok(shot.modelImage.data.length > 10)
  await act(async () => { root.render(null) })

  // Model-visible results are passed through unchanged, including blocked outcomes.
  respond = url => url.endsWith('/tool') ? { code: 200, body: step('sensitive_field') } : { code: 200, body: step('current_after') }
  assert.equal((await store.tool({ operation: 'type', ref: 'e4', element: 'Password', text: 'x' })).status, 'sensitive_field')
  respond = url => url.endsWith('/tool') ? { code: 200, body: step('url_blocked') } : { code: 200, body: step('current_after') }
  assert.equal((await store.tool({ operation: 'navigate', url: 'http://127.0.0.1:8000/' })).status, 'url_blocked')

  for (const unsafe of ['javascript:alert(1)', 'file:///etc/hosts', 'https://user:pass@example.org/', '']) assert.equal(safeWebURL(unsafe), null)

  // Spoken and typed confirmations: actions and the screenshot permission join the approval group; the same-site grant never does.
  {
    const { ApprovalGroup } = await server.ssrLoadModule('/src/lib/approval-group.ts')
    const realNow = Date.now; Date.now = () => 1794999000000 // the recorded actions expire at 1795000000
    const group = new ApprovalGroup({ browser: store.groupActions }); store.group = group
    respond = url => url.endsWith('/tool') ? { code: 200, body: step('approval_required') } : { code: 200, body: step('current_with_pending') }
    const click = await store.tool({ operation: 'click', ref: 'e3', element: 'Add to basket' })
    assert.equal(click.status, 'approval_required'); assert.match(click.approvalPrompt, /^Click .*Add to basket.*Should I go ahead\? Say yes or no\.$/); assert.match(click.message, /Ask the user the approvalPrompt/)
    assert.deepEqual(group.members().map(member => [member.source, member.voice]), [['browser', true]])
    respond = url => url.endsWith('/approve') ? { code: 200, body: step('approved') } : { code: 200, body: step('current_after') }
    assert.equal(await group.hear('go ahead', 'voice'), 'yes')
    const spoken = requests.findLast(r => r.url.endsWith('/approve'))
    assert.deepEqual(spoken.body, { digest: step('approval_required').action.digest, via: 'voice' }); assert.equal(spoken.url, `/api/browser/actions/${step('approval_required').action.id}/approve`)
    respond = url => url.endsWith('/tool') ? { code: 200, body: step('dialog_click') } : { code: 200, body: step('current_with_pending') }
    await store.tool({ operation: 'click', ref: 'e3', element: 'Delete list' })
    respond = url => url.endsWith('/reject') ? { code: 200, body: step('dialog_dismissed') } : { code: 200, body: step('current_after') }
    assert.equal(await group.hear('no', 'typed'), 'no')
    assert.deepEqual(requests.findLast(r => r.url.endsWith('/reject')).body, { via: 'typed' })
    respond = url => url.endsWith('/tool') ? { code: 200, body: step('screenshot_permission_required') } : { code: 200, body: step('current_screenshot_requested') }
    const wants = await store.tool({ operation: 'screenshot' })
    assert.equal(wants.approvalPrompt, 'Can Orbit see the Orbit browser for this session? Say yes or no.')
    respond = () => ({ code: 200, body: step('screenshots_allowed') })
    assert.equal(await group.hear('yes', 'voice'), 'yes')
    assert.deepEqual(requests.findLast(r => r.url.endsWith('/screenshots')).body, { allow: true, via: 'voice' })
    // The 10-minute same-site grant has no spoken or typed path: no member, no via.
    const before = group.size()
    await store.grant('https://shop.example')
    assert.deepEqual(requests.findLast(r => r.url.endsWith('/grants')).body, { origin: 'https://shop.example' }); assert.equal(group.size(), before)
    group.add({ source: 'browser', id: 'x', summary: 'x', targets: [], voice: false, tap: true })
    assert.equal(await group.hear('yes', 'voice'), null, 'a member that is not voice-approvable is never decided by a yes')
    store.group = undefined; Date.now = realNow
  }
  // Responses that complete after an account switch never update trusted state.
  auth.currentUser = { uid: 'bob' }
  assert.equal((await store.tool({ operation: 'snapshot' })).status, 'error')
  auth.currentUser = { uid: 'alice' }
  store.stop()
  console.log('ORBIT_BROWSER_SESSION_CHECK success: contract replay, model cannot approve or forge cards, card shows backend element and notice, digest-bound approval, safe links, blocked outcomes, dialogs answered only on the card with Accept and Dismiss, scroll and hover fields, screenshots only after permission on the card, and account isolation passed.')
} finally { await act(async () => root.unmount()); globalThis.fetch = originalFetch; await server.close(); dom.window.close() }
