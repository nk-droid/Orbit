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
  // R7: one shared URL validator
  const { webUrl } = await server.ssrLoadModule('/src/lib/url.ts')
  const { safeWebURL } = await server.ssrLoadModule('/src/lib/browser-session.ts')
  const good = ['https://example.com', 'HTTPS://EXAMPLE.COM/a', 'Http://example.com:8080/x?y=1#z', 'https://my_host.example.com/', 'https://a.example:65535', 'https://a.example:1', 'https://[2001:db8::1]:8443/']
  const bad = ['https:evil.com', 'https:/evil.com', 'http:evil.com', 'https:///x', 'https://', 'https://:80', 'ftp://example.com', 'javascript:alert(1)', 'https://example.com:0', 'https://example.com:65536', 'https://example.com:99999', 'https://user:pw@example.com', 'https://exa mple.com', 'https://example.com/a b', 'https://example.com/\n', 'https://example.com/\t', 'https://exa\u200Bmple.com', 'https://example.com/\u202E', 'https://example.com/\u2066', 'https://\u200Fexample.com', 'https://example.com/\u0000', 'https://example.com\\@evil.com', 'https://example.com/' + 'a'.repeat(2048), '', ' https://example.com', 'https://example.com ', null, undefined, 5, {}, ['https://example.com']]
  for (const url of good) assert.ok(webUrl(url), url); for (const url of bad) assert.equal(webUrl(url), null, String(url).slice(0, 40))
  assert.ok(webUrl('https://example.com/' + 'a'.repeat(2048 - 'https://example.com/'.length))); assert.equal(webUrl('https://example.com/' + 'a'.repeat(2049 - 'https://example.com/'.length)), null)
  for (const url of good) assert.equal(safeWebURL(url), webUrl(url)); for (const url of bad) assert.equal(safeWebURL(url), null)
  for (const url of ['https:evil.com', 'https:/evil.com', 'HTTPS:evil.com', 'https://example.com:0', 'https://example.com:65536', 'https://exa\u200Bmple.com', 'https://example.com/\u202E']) assert.throws(() => browserRequest({ action: 'open', url }), /valid HTTP\/HTTPS address/, url)
  assert.equal(browserRequest({ action: 'open', url: 'HTTPS://Example.com:8080/a_b' }).url, 'https://example.com:8080/a_b')
  assert.equal(browserRequest({ action: 'open', url: 'my_host.example.com' }).url, 'https://my_host.example.com/')
  // R5: blank and long text
  for (const query of ['\u200B\u3164 ', '\u115F\u1160\uFFA0']) assert.throws(() => browserRequest({ action: 'search', query }))
  browserRequest({ action: 'search', query: '\ud83d\ude00'.repeat(512) }); assert.throws(() => browserRequest({ action: 'search', query: '\ud83d\ude00'.repeat(513) }))
  console.log('Browser checks passed: shared validation, native handoff, platform limits, target privacy, replacement, and cancellation.')
} finally { await server.close() }
