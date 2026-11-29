// Google Maps, mail and chat on the web: replays the backend's recorded contract through the real stores and cards.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'Element', 'Node', 'Event', 'MouseEvent']) globalThis[key] = dom.window[key]
globalThis.IS_REACT_ACT_ENVIRONMENT = true
globalThis.orbitGoogleAuth = { currentUser: { uid: 'alice' }, onAuthStateChanged() { return () => {} } }
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
  name: 'google-isolation', enforce: 'pre',
  resolveId(id, importer) { if (id === './account' && (importer?.endsWith('/src/lib/workspace.ts') || importer?.endsWith('/src/lib/maps.ts') || importer?.endsWith('/src/lib/live-voice.ts'))) return '\0google-auth' },
  load(id) { if (id === '\0google-auth') return 'export const accountAuth=globalThis.orbitGoogleAuth' },
}] })
const contract = JSON.parse(await readFile('../../shared/fixtures/google-contract.json'))
const step = name => { const row = contract.steps.find(entry => entry.name === name); assert.ok(row, `missing step ${name}`); return row }
const settle = (ms = 10) => new Promise(resolve => setTimeout(resolve, ms))
const container = document.getElementById('root'), root = createRoot(container)
const user = { uid: 'alice', getIdToken: async () => 'firebase-only' }
try {
  const { MapsStore, mapsUrl } = await server.ssrLoadModule('/src/lib/maps.ts')
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const { WorkspaceStore, safeMailURL } = await server.ssrLoadModule('/src/lib/workspace.ts')
  const { ConversationLog } = await server.ssrLoadModule('/src/lib/conversation.ts')
  const { LiveVoice } = await server.ssrLoadModule('/src/lib/live-voice.ts')
  const { coarseLocation, roundCoarse, forgetLocation } = await server.ssrLoadModule('/src/lib/location.ts')
  const G = await server.ssrLoadModule('/src/app/GoogleCards.tsx')
  const Both = ({ card, onSources }) => createElement('div', null, createElement(G.MapsResultCard, { card }), createElement(G.MapsSourcesFooter, { card, onSources }))
  const { GoogleAccountsCard, WorkspaceActionCard } = await server.ssrLoadModule('/src/app/WorkspaceCard.tsx')
  const text = () => container.textContent
  const render = async element => { await act(async () => { root.render(element) }) }

  // ---- Maps: the tool, location, attribution, disclosure ----
  const requests = []
  const reply = (status, json) => ({ ok: status < 400, status, json: async () => json })
  const fakeMaps = recorded => async (url, init) => { requests.push({ url, body: JSON.parse(init.body), headers: init.headers }); const row = step(recorded.shift()); return reply(row.status, row.response) }
  const cards = new TaskCardStore()
  let located = { status: 'ok', lat: 12.97, lng: 77.59 }, calls = 0
  const queue = ['maps places', 'maps places', 'maps route', 'maps places need an area', 'maps not configured', 'maps weather', 'maps invalid']
  const maps = new MapsStore(user, cards, async () => { calls++; return located }, fakeMaps(queue))
  const first = await maps.tool({ operation: 'places', query: 'quiet cafe', nearMe: true })
  assert.equal(first.status, 'ok'); assert.equal(first.discloseOnce, true); assert.match(first.say, /Google Maps information; sources are on the card/)
  assert.deepEqual(requests[0].body.nearMe, { lat: 12.97, lng: 77.59 }); assert.equal(requests[0].body.params.near, true)
  assert.equal(JSON.stringify(first).includes('https://'), false, 'the assistant is told about places, not given links to repeat')
  assert.ok(first.places.every(place => place.name && place.n !== undefined))
  assert.equal(String(requests[0].headers.Authorization), 'Bearer firebase-only'); assert.equal(JSON.stringify(requests[0]).includes('apiKey'), false)
  const second = await maps.tool({ operation: 'places', query: 'quiet cafe' })
  assert.equal(second.discloseOnce, false, 'the disclosure is spoken once per session')
  maps.endSession(); queue.unshift('maps places'); assert.equal((await maps.tool({ operation: 'places', query: 'x' })).discloseOnce, true, 'a new session discloses again')
  const placesCard = cards.snapshot().find(card => card.kind === 'places')
  assert.ok(placesCard && placesCard.data.sources[0].title === 'Google Maps')
  await render(createElement(Both, { card: placesCard.data, onSources: () => {} }))
  const summary = container.querySelector('.maps-summary'), sources = container.querySelector('.maps-sources')
  assert.ok(summary && sources, 'summary and sources render')
  assert.ok(container.querySelector('.maps-footer')?.contains(sources), 'sources live in the footer after the places')
  assert.ok(text().includes('From Google Maps'))
  const about = container.querySelector('.maps-footer button[aria-label="About Google content"]'); assert.ok(about, 'footer has an About Google content button')
  assert.ok(![...container.querySelectorAll('button')].some(b => b.textContent === 'Sources'), 'no old text Sources button')
  for (const place of placesCard.data.places) for (const label of [`Open ${place.name} in Google Maps`, `Directions to ${place.name}`, `Reviews of ${place.name}`]) { const control = container.querySelector(`[aria-label="${label}"]`); assert.ok(control && control.querySelector('svg') && mapsUrl(control.href), label) }
  assert.ok(!text().includes('Directions ·') && ![...container.querySelectorAll('a')].some(a => a.textContent === 'Reviews'), 'no text link row remains')
  let aboutClicks = 0
  await render(createElement(Both, { card: { ...placesCard.data, sources: [{ title: 'Blue Door - Google Maps', url: 'https://www.google.com/maps/place/?q=place_id:PLACE0' }, { title: ' - Google Maps', url: null }, { title: 'Weather - Google', url: null }] }, onSources: () => { aboutClicks++ } }))
  const links = [...container.querySelectorAll('.maps-sources a')]
  assert.deepEqual(links.map(a => a.textContent), ['Blue Door'], 'source title is a link with the suffix stripped')
  assert.deepEqual([...container.querySelectorAll('.maps-sources span')].map(e => e.textContent), [' - Google Maps', 'Weather'], 'a title that is only the suffix is kept; unsafe sources are plain text')
  await act(async () => { container.querySelector('button[aria-label="About Google content"]').click() }); assert.equal(aboutClicks, 1)
  await render(createElement(Both, { card: placesCard.data, onSources: () => {} }))
  const hrefs = [...container.querySelectorAll('a')].map(a => a.href)
  assert.ok(hrefs.length >= 2 && hrefs.every(href => mapsUrl(href)), 'every link is an https Google Maps link')
  assert.ok([...container.querySelectorAll('a')].every(a => a.rel.includes('noopener') && a.target === '_blank'))
  // W11: a link the model made up is never opened; only one Google returned this session.
  assert.equal((await maps.tool({ operation: 'open', placeUrl: 'https://www.google.com/maps/place/?q=made+up' })).status, 'error')
  assert.equal((await maps.tool({ operation: 'open', placeUrl: 'https://evil.example/maps' })).status, 'error')
  const returned = placesCard.data.places[0].placeUrl
  assert.equal((await maps.tool({ operation: 'open', placeUrl: returned })).status, 'requires_tap')
  assert.equal(mapsUrl('javascript:alert(1)'), null); assert.equal(mapsUrl('https://www.google.com.evil.example/maps'), null); assert.equal(mapsUrl('http://www.google.com/maps'), null)
  const route = await maps.tool({ operation: 'route', origin: 'Indiranagar', destination: 'Kempegowda Airport' })
  assert.equal(route.kind, 'route'); assert.equal(route.duration, '31 min')
  const routeCard = cards.snapshot().find(card => card.kind === 'route')
  await render(createElement(Both, { card: routeCard.data }))
  const open = container.querySelector('a[aria-label="Open directions in Google Maps"]')
  assert.ok(open && open.querySelector('svg') && mapsUrl(open.href), 'the route card has an Open directions icon link')
  assert.ok(container.querySelector('.maps-footer button[aria-label="About Google content"]')); assert.ok(text().includes('Distance and time only'))
  // Missing area, missing key and bad requests are explained, never guessed.
  assert.equal((await maps.tool({ operation: 'places', query: 'coffee', nearMe: true })).status, 'needs_area')
  assert.equal((await maps.tool({ operation: 'places', query: 'x' })).code, 'not_configured')
  const weather = await maps.tool({ operation: 'weather', place: 'Pune', kinds: ['WEATHER'] })
  assert.equal(weather.kind, 'weather')
  // Readable facts from the live lookup_weather shape: words for labels, units on values.
  assert.ok(weather.facts.some(fact => fact.label === 'Temperature' && fact.value === '21.9 °C'))
  const weatherCard = cards.snapshot().find(card => card.kind === 'weather')
  await render(createElement(Both, { card: weatherCard.data }))
  const rows = [...container.querySelectorAll('.maps-facts li')]
  assert.equal(rows.length, weatherCard.data.facts.length - 1, 'the condition fact is not repeated: it is in the summary')
  assert.ok(rows.every(row => row.querySelector('svg')), 'every weather fact has an icon')
  assert.ok(rows.some(row => row.textContent.includes('Temperature') && row.querySelector('svg[data-icon="thermometer"]')))
  assert.ok(![...rows].some(row => row.textContent.startsWith('Conditions')))
  assert.equal(container.querySelector('.maps-weather-icon').dataset.group, 'cloudy'); assert.ok(container.querySelector('.maps-weather-icon svg[data-icon="cloud"]'))
  const { conditionGroup, shortSourceTitle } = await server.ssrLoadModule('/src/lib/maps.ts')
  assert.equal(conditionGroup('LIGHT_RAIN'), 'rain'); assert.equal(conditionGroup('NOPE'), null); assert.equal(conditionGroup(null), null)
  assert.equal(shortSourceTitle('Cafe - Google Maps'), 'Cafe'); assert.equal(shortSourceTitle('Weather for X - Google'), 'Weather for X'); assert.equal(shortSourceTitle(' - Google'), ' - Google')
  assert.ok(container.querySelector('.maps-footer button[aria-label="About Google content"]'))
  assert.equal((await maps.tool({ operation: 'weather', place: 'Pune', kinds: [] })).status, 'error')
  const before = requests.length
  for (const bad of [{ operation: 'places', query: 'x', apiKey: 'k' }, { operation: 'delete' }, { operation: 'places', query: 'x', location: '1,2' }]) assert.equal((await maps.tool(bad)).status, 'error')
  assert.equal(requests.length, before, 'bad requests never reach the network')
  // W9: location denied.
  located = { status: 'denied', message: 'Location access is off. Ask the user for a city or area instead.' }
  const denied = await maps.tool({ operation: 'places', query: 'coffee', nearMe: true })
  assert.equal(denied.status, 'needs_area'); assert.equal(requests.length, before, 'no request without a location')
  // Coarse location: asked only when called, rounded, remembered for five minutes.
  forgetLocation()
  let asks = 0
  const geo = { getCurrentPosition: success => { asks++; success({ coords: { latitude: 12.971599, longitude: 77.594566 } }) } }
  assert.deepEqual(await coarseLocation(geo, 1000), { status: 'ok', lat: 12.97, lng: 77.59 }); await coarseLocation(geo, 2000); assert.equal(asks, 1)
  forgetLocation(); assert.equal((await coarseLocation({ getCurrentPosition: (_, fail) => fail({ code: 1 }) }, 10)).status, 'denied')
  assert.equal(roundCoarse(12.96999), 12.97); assert.equal(roundCoarse(-0.004), -0)

  // ---- Conversation panel: verbatim, in memory, cleared when the session ends (W14) ----
  const log = new ConversationLog()
  log.input('Find '); log.input('coffee near me'); log.endTurn(); log.output('There are two '); log.output('cafés nearby.'); log.card('Places')
  assert.deepEqual(log.snapshot().map(entry => [entry.role, entry.text]), [['user', 'Find coffee near me'], ['orbit', 'There are two cafés nearby.'], ['card', 'Places']])
  await render(createElement(G.ConversationPanel, { log, onClose: () => {} }))
  assert.ok(text().includes('Find coffee near me') && text().includes('Card shown: Places') && text().includes('cleared when the conversation ends'))
  const voice = new LiveVoice(() => {}, {}, cards, undefined, undefined, undefined, undefined, undefined, undefined, maps, log)
  queue.unshift('maps places'); await maps.tool({ operation: 'places', query: 'x' })
  await act(async () => { await voice.stop() })
  assert.equal(log.snapshot().length, 0, 'the record is cleared when the session ends')
  assert.equal(maps.allowed(returned), false, 'links from the ended session are forgotten')
  assert.ok(text().includes('Nothing said yet'))
  await render(createElement(G.AboutGoogle, { onClose: () => {} })); assert.ok(text().includes('Answers may include Google Maps content'))

  // ---- Workspace intents, cards and reviews ----
  const sent = []
  let current = {}
  const workspaceFetch = async (url, init) => {
    const body = init.body ? JSON.parse(init.body) : undefined; sent.push({ url, method: init.method, body })
    if (url.endsWith('/google/disclosure')) { current = { ...current, disclosure: { ...current.disclosure, accepted: true } }; return reply(200, current) }
    if (url.endsWith('/workspace/status')) return reply(200, current)
    if (url.endsWith('/workspace/actions')) return reply(200, { actions: [] })
    const route = nextRoute.shift(); const row = step(route); return reply(row.status, row.response)
  }
  let nextRoute = []
  globalThis.fetch = workspaceFetch
  const workspaceCards = new TaskCardStore()
  const workspace = new WorkspaceStore(user, workspaceCards)
  current = { ...step('status').response, connections: [{ id: 'c1', email: 'me@example.invalid', label: 'Work', services: ['gmail', 'chat'], revision: 1 }], configured: true, services: [] }
  current.disclosure = { ...current.disclosure, accepted: false }
  // The assistant can read and prepare, but there is no approve or send.
  for (const bad of [{ operation: 'approve', taskId: 'x' }, { operation: 'send' }, { operation: 'intent', intent: 'mail.delete' }, { operation: 'intent', intent: 'mail.send', digest: 'f'.repeat(64) }, { operation: 'intent', intent: 'mail.check', paramsJson: '[]' }, { operation: 'intent', intent: 'mail.check', paramsJson: 'nope' }]) {
    const before = sent.length; assert.equal((await workspace.tool(bad)).status, 'error', JSON.stringify(bad)); assert.equal(sent.length, before)
  }
  nextRoute = ['mail check']
  const mail = await workspace.tool({ operation: 'intent', intent: 'mail.check', connectionId: 'c1', paramsJson: '{}' })
  assert.equal(mail.status, 'ok'); assert.equal(sent.at(-1).body.intent, 'mail.check'); assert.equal(sent.at(-1).body.params.connectionId, 'c1')
  const mailCard = workspaceCards.snapshot().find(card => card.kind === 'mail_list'); assert.ok(mailCard)
  await render(createElement(G.MailListCard, { data: mailCard.data }))
  assert.ok(text().includes('Priya') && text().includes('Review time') && text().includes('Untrusted content'))
  nextRoute = ['mail read']; await workspace.tool({ operation: 'intent', intent: 'mail.read', connectionId: 'c1', paramsJson: '{"threadId":"t1"}' })
  const thread = workspaceCards.snapshot().find(card => card.kind === 'mail_thread')
  assert.ok(thread.data.messages[0].doc?.blocks, 'the backend sends a render tree with each message (spec: rich-text)')
  await render(createElement(G.MailThreadCard, { data: thread.data }))
  { const summarize = [...container.querySelectorAll('button')].find(node => node.getAttribute('aria-label') === 'Summarize'); assert.ok(summarize && summarize.textContent.trim() === '✦' && summarize.classList.contains('icon-button'), 'Summarize is a compact icon button') }
  assert.equal(container.querySelector('img'), null, 'a rendered message never loads images')
  // Without a tree (older backend), the text is shown as text, never as HTML.
  await render(createElement(G.MailThreadCard, { data: { messages: [{ ...thread.data.messages[0], doc: undefined, text: '<img src=x onerror=alert(1)> plain text' }] } }))
  assert.equal(container.querySelector('img'), null, 'mail text is rendered as text, never as HTML'); assert.ok(text().includes('<img src=x'))
  nextRoute = ['mail recipients']; const people = await workspace.tool({ operation: 'intent', intent: 'mail.resolve_recipient', connectionId: 'c1', paramsJson: '{"name":"Alex"}' })
  assert.equal(people.card.candidates[0].email, 'alex.kim@example.test')
  nextRoute = ['mail unsupported']; assert.equal((await workspace.tool({ operation: 'intent', intent: 'mail.check', connectionId: 'c1', paramsJson: '{}' })).status, 'unsupported')

  // Content notice before the first connection (W13).
  await act(async () => { await workspace.refresh(false) })
  await render(createElement(GoogleAccountsCard, { store: workspace, stopVoice: () => {} }))
  assert.ok(text().includes('Before you connect Google') && text().includes('never sends an email'))
  assert.ok(!text().includes('Refresh accounts and tasks'), 'no Refresh button: the card refreshes itself')
  { const manage = container.querySelector('.workspace-account details.manage'); if (manage) { assert.ok(!manage.open && manage.querySelector('summary').textContent === 'Manage'); for (const label of ['Save label', 'Reconnect', 'Disconnect']) assert.ok(manage.textContent.includes(label), `Manage holds ${label}`) } }
  const add = [...container.querySelectorAll('button')].find(b => b.textContent === 'Add Google account'); assert.equal(add.disabled, true)
  await act(async () => { [...container.querySelectorAll('button')].find(b => b.textContent === 'I understand').click(); await settle(30) })
  assert.ok(sent.some(entry => entry.url.endsWith('/google/disclosure') && entry.body.version === 'google_disclosure_v1'))
  assert.equal(text().includes('Before you connect Google'), false)

  // The email review: every address, flags, Send, Undo countdown, outcomes.
  const actionOf = name => { const row = step(name).response.action; return { ...row, expiresAt: Date.now() / 1000 + 600 } }
  const review = actionOf('mail send review')
  assert.equal(review.preview.firstTime.length, 1)
  const show = async row => { await render(createElement(WorkspaceActionCard, { row, store: workspace, stopVoice: () => {} })); await settle(5) }
  await show(review)
  { const menu = container.querySelector('.hybrid-rewrite .card-menu'); assert.ok(menu && menu.querySelector('summary').textContent === 'Rewrite', 'one Rewrite menu')
    assert.deepEqual([...menu.querySelectorAll('[role=menuitem]')].map(node => node.textContent), ['Shorter', 'Friendlier'])
    assert.ok(![...container.querySelectorAll('.hybrid-rewrite > .task-card-actions > button')].length, 'no separate Shorter and Friendlier buttons') }
  for (const needle of ['me@example.invalid', 'alex.kim@example.test', 'new.person@example.test', 'Agenda', 'See you Friday.', 'You haven’t emailed new.person@example.test before', 'Nothing is sent until you press Send']) assert.ok(text().includes(needle), needle)
  assert.equal(text().includes('You haven’t emailed alex.kim@example.test'), false)
  nextRoute = ['mail send approved']
  await act(async () => { [...container.querySelectorAll('button')].find(b => b.textContent === 'Send').click(); await settle(30) })
  assert.deepEqual(sent.findLast(entry => entry.url.includes('/approve')).body, { digest: review.digest, via: 'card' })
  const scheduled = { ...actionOf('mail send approved'), result: { undoUntil: Date.now() / 1000 + 4, undoSeconds: 10 } }
  await show(scheduled); assert.match(text(), /Sending in [1-5] s/)
  nextRoute = ['mail send undone']
  await act(async () => { [...container.querySelectorAll('button')].find(b => b.textContent === 'Undo').click(); await settle(30) })
  assert.ok(sent.findLast(entry => entry.url.includes('/cancel')))
  await show(actionOf('mail send undone')); assert.ok(text().includes('Cancelled. Nothing was sent.'))
  await show({ ...actionOf('mail send done'), tool: 'create_draft', result: { draftId: 'd1' } }); assert.ok(text().includes('Draft created in Gmail.') && !text().includes('Sent.'), 'a created draft is never called sent')
  const done = actionOf('mail send done'); await show(done)
  const openGmail = [...container.querySelectorAll('a')].find(a => a.textContent.startsWith('Open in Gmail')); assert.ok(openGmail && safeMailURL(openGmail.href)); assert.ok(text().includes('Sent.'))
  assert.equal(safeMailURL('https://evil.example/mail'), null); assert.equal(safeMailURL('javascript:alert(1)'), null)
  const unknown = { ...actionOf('mail send two approved'), status: 'unknown', result: { message: 'The connection dropped while sending. Check Gmail before trying again.', messageIdHeader: '<x>' } }
  await show(unknown); assert.ok(text().includes('will not be sent again automatically')); assert.equal([...container.querySelectorAll('button')].some(b => b.textContent === 'Send'), false)
  nextRoute = ['mail send checked']
  await act(async () => { [...container.querySelectorAll('button')].find(b => b.textContent === 'Check Gmail').click(); await settle(30) })
  assert.ok(sent.findLast(entry => entry.url.endsWith('/check')))
  await show(actionOf('mail send checked')); assert.ok(text().includes('Sent.'))

  // Spoken and typed confirmations: a Gmail send asks its own question and is decided by a yes only when it is alone in its group.
  {
    const { ApprovalGroup } = await server.ssrLoadModule('/src/lib/approval-group.ts')
    const realNow = Date.now; Date.now = () => (step('mail send review two').response.action.expiresAt - 60) * 1000
    const joined = new ApprovalGroup({ google: workspace.groupActions }); workspace.group = joined
    nextRoute = ['mail send review two']
    const alone = await workspace.tool({ operation: 'intent', intent: 'mail.send', connectionId: 'c1', paramsJson: '{}' })
    assert.match(alone.approvalPrompt, /^Send this email to .+\? Say yes or no\.$/); assert.match(alone.message, /approvalPrompt/)
    assert.equal(joined.members()[0].ownQuestion, true)
    nextRoute = ['mail send two approved']
    assert.equal(await joined.hear('yes please', 'voice'), 'yes')
    assert.deepEqual(sent.findLast(entry => entry.url.includes('/approve')).body, { digest: step('mail send review two').response.action.digest, via: 'voice' }, 'a spoken yes sends the reviewed digest with via voice')
    const together = new ApprovalGroup({ google: workspace.groupActions }); workspace.group = together
    nextRoute = ['chat send review']; const post = await workspace.tool({ operation: 'intent', intent: 'chat.send', connectionId: 'c1', paramsJson: '{}' })
    nextRoute = ['mail send review three']; await workspace.tool({ operation: 'intent', intent: 'mail.send', connectionId: 'c1', paramsJson: '{}' })
    assert.match(post.approvalPrompt, /Should I go ahead\? Say yes or no\.$/)
    assert.match(together.prompt(), /Should I go ahead with the Google change\? Say yes or no\. One needs a tap on its card\.$/)
    nextRoute = ['chat send approved']
    assert.equal(await together.hear('yes', 'typed'), 'yes')
    assert.deepEqual(together.view().entries.map(entry => entry.state), ['approved', 'pending'], 'the email waits for its own card')
    assert.equal(sent.findLast(entry => entry.url.includes('/approve')).body.via, 'typed')
    workspace.group = undefined; Date.now = realNow
    // An extra confirmation without required fields is a yes or no; one that asks for values stays on its card.
    const { googleMember } = await server.ssrLoadModule('/src/lib/workspace.ts')
    const base = { id: 'q', connectionId: 'c1', account: 'a', label: 'Work', service: 'calendar', tool: 'create_event', arguments: {}, preview: { summary: 'Create an event.' }, digest: 'd', readOnly: false, status: 'confirmation_required', expiresAt: 1e10, updatedAt: 0 }
    assert.equal(googleMember({ ...base, confirmation: { challengeId: 'x', mode: 'form', message: 'Sure?', requestedSchema: { type: 'object', properties: {} } } }).voice, true)
    assert.equal(googleMember({ ...base, confirmation: { challengeId: 'x', mode: 'form', message: 'Name?', requestedSchema: { type: 'object', required: ['name'], properties: { name: { type: 'string' } } } } }).voice, false)
    assert.equal(googleMember({ ...base, status: 'pending' }).voice, true)
  }
  // The chat review shows the real conversation name.
  const chat = actionOf('chat send review')
  await show(chat); assert.ok(text().includes('Post to Design') && text().includes('Running ten minutes late.') && [...container.querySelectorAll('button')].some(b => b.textContent === 'Post'))
  await show({ ...chat, status: 'failed', result: { code: 'chat_app_missing', message: 'Google Chat needs a Chat app configured. Nothing was posted.' } }); assert.ok(text().includes('Nothing was posted'))
  nextRoute = ['chat spaces']; await workspace.tool({ operation: 'intent', intent: 'chat.spaces', connectionId: 'c1', paramsJson: '{"query":"design"}' })
  nextRoute = ['chat read']; await workspace.tool({ operation: 'intent', intent: 'chat.read', connectionId: 'c1', paramsJson: '{"conversationId":"spaces/AAAADesign"}' })
  const chatCard = workspaceCards.snapshot().find(card => card.kind === 'chat_messages'); assert.ok(chatCard)
  await render(createElement(G.ChatMessagesCard, { data: chatCard.data })); assert.ok(text().includes('Sam Example') && text().includes('Mockups are ready'))
  // The generic review card still works for anything that isn't curated.
  const generic = { id: 'g1', connectionId: 'c1', account: 'me@example.invalid', label: 'Work', service: 'sheets', tool: 'update_values', arguments: { value: 'x' }, preview: {}, digest: 'd', readOnly: false, status: 'pending', expiresAt: Date.now() / 1000 + 600, updatedAt: 0 }
  await show(generic); assert.ok(text().includes('Approve change') && text().includes('update_values'))
  // Google read views: shown instead of the raw block; bad links get no button; unknown kinds fall back.
  const readRow = view => ({ id: 'v1', connectionId: 'c1', account: 'me@example.invalid', label: 'Work', service: 'calendar', tool: 'list_events', arguments: {}, preview: {}, digest: 'd', readOnly: true, status: 'succeeded', expiresAt: 0, updatedAt: 0, result: { raw: 'RAWDATA', view } })
  await show(readRow({ kind: 'rows', title: 'Events', rows: [{ title: 'Standup', detail: '9:00', meta: 'Room 1', url: 'https://calendar.google.com/e/1' }, { title: 'Evil', detail: 'x', meta: '', url: 'https://calendar.google.com.evil.invalid/e' }, { title: 'Creds', url: 'https://u:p@docs.google.com/x' }, { title: 'Http', url: 'http://docs.google.com/x' }], truncated: true }))
  assert.ok(text().includes('Standup') && text().includes('Room 1') && text().includes('Showing the first 50.') && text().includes('Content from Google is shown as data'))
  assert.ok(!text().includes('Google response') && !text().includes('RAWDATA') && !text().includes('list_events'))
  assert.ok(container.querySelector('a[aria-label="Open Standup"]'))
  for (const name of ['Evil', 'Creds', 'Http']) assert.equal(container.querySelector(`a[aria-label="Open ${name}"]`), null)
  await show(readRow({ kind: 'rows', title: 'Files', rows: [], truncated: false, empty: 'No matching files.' })); assert.ok(text().includes('No matching files.') && !text().includes('Google accounts'))
  await show(readRow({ kind: 'rows', title: 'Files', rows: [], truncated: false })); assert.ok(text().includes('Nothing to show.'))
  await show(readRow({ kind: 'mail_list', threads: [], empty: 'No matching emails.' })); assert.ok(text().includes('No matching emails.'))
  await show(readRow({ kind: 'chat_messages', messages: [], empty: { x: 1 } })); assert.ok(text().includes('No messages.'))
  await show(readRow({ kind: 'text', title: 'Plan', text: '<b>hello</b>', url: 'https://docs.google.com/document/d/1', truncated: true }))
  assert.ok(text().includes('<b>hello</b>') && container.querySelector('b') === null && text().includes('Open in Google Docs') && text().includes('Showing the start of the document.'))
  await show(readRow({ kind: 'text', title: 'Plan', text: 'hi', url: 'https://evil.invalid/x' })); assert.ok(!text().includes('Open in Google Docs'))
  await show(readRow({ kind: 'table', title: 'Sheet', rows: [['Name', 'Qty'], ['Apple', 3]], truncated: true }))
  assert.equal(container.querySelectorAll('th').length, 2); assert.equal(container.querySelectorAll('td').length, 2); assert.ok(container.querySelector('.google-table-scroll') && text().includes('Showing the first 50 rows and 12 columns.') && !text().includes('RAWDATA'))
  await show(readRow({ kind: 'mail_list', threads: [{ threadId: 't1', subject: 'Lunch plans', snippet: 'noon?', from: { name: 'Sam' }, unread: true, date: '2026-01-01T10:00:00Z' }] }))
  assert.ok(text().includes('Lunch plans') && text().includes('Mail') && !text().includes('RAWDATA'))
  await show(readRow({ kind: 'mystery', title: 'X' })); assert.ok(text().includes('Google response') && text().includes('RAWDATA') && text().includes('list_events'))
  console.log('ORBIT_GOOGLE_CHECK success: Maps tool (location rounding and denial, disclosure once per session, sources directly after the text, only Google Maps links, invented links refused), the Conversation panel clearing at session end, mail and chat cards as text, the email review (flags, Send, Undo countdown, unknown and Check Gmail, Open in Gmail), the chat review, the content notice before connecting, and the assistant having no approve or send passed.')
} finally {
  await act(async () => { root.unmount() }); await server.close()
}
