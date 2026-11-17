import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
try {
  const { browserRequest, browserHandoff, BrowserActions } = await server.ssrLoadModule('/src/lib/browser-actions.ts')
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const fixtures = JSON.parse(await readFile('../../shared/fixtures/browser-requests.json'))
  for (const args of [...fixtures.valid, ...fixtures.desktopOnly]) browserRequest(args)
  for (const args of fixtures.invalid) assert.throws(() => browserRequest(args), JSON.stringify(args))
  const cards = new TaskCardStore(), mac = new BrowserActions(cards, 'macos')
  assert.equal(mac.tool({ action: 'capabilities' }).status, 'ok'); assert.equal(cards.snapshot().length, 0)
  const args = { action: 'new_tab', mode: 'guest', url: 'https://example.com/?a=1&b=2' }
  assert.equal(mac.tool(args).status, 'requires_tap')
  let card = cards.snapshot()[0]
  assert.equal(card.kind, 'browser'); assert.equal(card.browser.fallback, undefined, 'Guest must never offer normal browsing as a fallback')
  const parsed = new URL(card.browser.href)
  assert.deepEqual(JSON.parse(parsed.searchParams.get('request')), args)
  assert.equal(browserHandoff(args), card.browser.href)
  assert.equal(mac.tool({ action: 'new_tab', mode: 'profile', profile: 'Work' }).status, 'requires_tap')
  assert.equal(cards.snapshot().length, 1, 'New explicit browser request replaces the old handoff')
  assert.equal(cards.snapshot()[0].browser.fallback, undefined)
  cards.cancelBrowser(); assert.equal(cards.snapshot().length, 0, 'Cancelled browser requests cannot be launched later')
  mac.tool({ action: 'profiles' }); assert.ok(cards.snapshot()[0].browser.href); cards.clear()
  const android = new BrowserActions(cards, 'android')
  for (const args of fixtures.desktopOnly) assert.equal(android.tool(args).status, 'unsupported')
  assert.equal(cards.snapshot().length, 0, 'Unsupported privacy targets never produce a launch card')
  android.tool({ action: 'open' }); assert.equal(cards.snapshot().length, 1)
  android.tool({ action: 'open', mode: 'guest' }); assert.equal(cards.snapshot().length, 0, 'An unsupported Guest request cannot leave a stale normal-tab handoff')
  android.tool({ action: 'new_tab', url: 'https://example.com' }); assert.ok(cards.snapshot()[0].browser.href)
  cards.submittedBrowser(); cards.cancelBrowser(); assert.equal(cards.snapshot()[0].browser.submitted, true)
  cards.clear(); const other = new BrowserActions(cards, 'other')
  assert.equal(other.tool({ action: 'new_tab', mode: 'guest' }).status, 'unsupported')
  other.tool({ action: 'search', query: 'cafés & tea' }); card = cards.snapshot()[0]
  assert.equal(card.browser.href, undefined); assert.equal(new URL(card.browser.fallback).searchParams.get('q'), 'cafés & tea')
  console.log('Browser checks passed: shared validation, native handoff, platform limits, target privacy, replacement, and cancellation.')
} finally { await server.close() }
