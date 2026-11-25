// Notion on the web: replays the backend's recorded contract (shared/fixtures/notion-contract.json) through the real store and cards.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'HTMLInputElement', 'Element', 'Node', 'Event', 'MouseEvent', 'InputEvent']) globalThis[key] = dom.window[key]
globalThis.IS_REACT_ACT_ENVIRONMENT = true
globalThis.orbitNotionAuth = { currentUser: { uid: 'alice' }, onAuthStateChanged() { return () => {} } }
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
  name: 'notion-isolation', enforce: 'pre',
  resolveId(id, importer) { if (id === './account' && (importer?.endsWith('/src/lib/notion.ts') || importer?.endsWith('/src/lib/live-voice.ts') || importer?.endsWith('/src/lib/workspace.ts'))) return '\0notion-auth' },
  load(id) { if (id === '\0notion-auth') return 'export const accountAuth=globalThis.orbitNotionAuth' },
}] })
const contract = JSON.parse(await readFile('../../shared/fixtures/notion-contract.json'))
// The fixture normalises timestamps to a fixed past time; live reviews expire 10 minutes after they're prepared.
for (const row of contract.steps) for (const action of [row.response?.action, ...(row.response?.actions ?? [])]) if (action?.status === 'pending') action.expiresAt = Date.now() / 1000 + 600
const toolConfig = JSON.parse(await readFile('../../shared/config/notion-tool.json'))
const intentConfig = JSON.parse(await readFile('../../shared/config/notion-intents.json'))
const step = name => { const row = contract.steps.find(entry => entry.name === name); assert.ok(row, `missing step ${name}`); return row }
const container = document.getElementById('root'), root = createRoot(container)
const user = { uid: 'alice', getIdToken: async () => 'firebase-only' }
const L = intentConfig.labels
try {
  const { NotionStore, safeNotionURL, safeAuthorizationURL, checkModelArgs, MODEL_FIELDS } = await server.ssrLoadModule('/src/lib/notion.ts')
  const { TaskCardStore, cardNeedsAttention } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const { notionDeclaration } = await server.ssrLoadModule('/src/lib/firebase.ts')
  const { NotionReviewCard, NotionAccountsCard, NotionListCard } = await server.ssrLoadModule('/src/app/NotionCards.tsx')
  const render = async element => { await act(async () => { root.render(element) }) }
  // ---- declaration and model-field allowlist (Requirement 7.1) ----
  assert.deepEqual(Object.keys(notionDeclaration.parameters.properties).sort(), [...toolConfig.modelFields].sort(), 'the declaration has exactly the shared model fields')
  assert.deepEqual([...MODEL_FIELDS].sort(), [...toolConfig.modelFields].sort())
  for (const forbidden of ['approve', 'digest', 'typedConfirmation', 'confirm', 'tier', 'token']) assert.ok(!toolConfig.modelFields.includes(forbidden), `no ${forbidden} field for the model`)
  const requests = []
  const reply = (status, json) => ({ ok: status < 400, status, json: async () => json })
  let queue = []
  const fetcher = async (url, init) => { requests.push({ url, method: init.method, body: init.body ? JSON.parse(init.body) : undefined }); const row = step(queue.shift()); return reply(row.status, row.response) }
  const cards = new TaskCardStore()
  const notion = new NotionStore(user, cards, fetcher)
  for (const bad of [{ operation: 'approve' }, { operation: 'intent', intent: 'search', digest: 'x' }, { operation: 'intent', intent: 'approve_all' }, { operation: 'call', toolName: 'notion-delete-pages', typedConfirmation: 'x' }]) {
    const result = await notion.tool(bad)
    assert.equal(result.status, 'error', JSON.stringify(bad))
  }
  assert.equal(requests.length, 0, 'unknown fields and operations are refused before any network call')
  assert.throws(() => checkModelArgs({ operation: 'call', argumentsJson: '[1]' }), /JSON object/)
  // ---- status and accounts card ----
  queue = ['status connected', 'pending actions']
  await notion.refresh(true)
  assert.equal(notion.snapshot().status.connections[0].workspaceName, 'Acme')
  assert.ok(requests[0].url.endsWith('/notion/status') && requests[1].url.endsWith('/notion/actions'))
  assert.ok(cards.snapshot().some(card => card.kind === 'notion_accounts'), 'the accounts card is shown on request')
  assert.ok(cards.snapshot().some(card => card.kind === 'notion_review' && card.notion.status === 'pending'), 'pending reviews from the backend appear on every device')
  await render(createElement(NotionAccountsCard, { store: notion, stopVoice: () => {} }))
  for (const label of [L.connect, L.disconnect, L.check, L.readOnly, L.saveLabel, L.reconnect]) assert.ok(container.textContent.includes(label), `accounts card shows ${label}`)
  assert.ok(!container.textContent.includes(L.refresh), 'no Refresh button: the card refreshes itself')
  {
    const manage = container.querySelector('.workspace-account details.manage')
    assert.ok(manage && manage.querySelector('summary').textContent === 'Manage' && !manage.open, 'row actions sit in a collapsed Manage disclosure')
    for (const label of [L.saveLabel, L.reconnect, L.check, L.disconnect, L.readOnly]) assert.ok(manage.textContent.includes(label), `Manage holds ${label}`)
    assert.ok(container.querySelector('input[type=radio]'), 'the row keeps its selection control')
  }
  // ---- reads become cards ----
  await act(async () => root.render(null))
  queue = ['search']
  const searched = await notion.tool({ operation: 'intent', intent: 'search', paramsJson: JSON.stringify({ query: 'plan' }) })
  assert.equal(searched.card.kind, 'notion_list')
  const listCard = cards.snapshot().find(card => card.kind === 'notion_list')
  assert.ok(listCard && listCard.data.items[0].title === 'Launch plan')
  assert.equal(requests.at(-1).body.connectionId, notion.snapshot().selected, 'the selected workspace is sent explicitly')
  assert.ok(requests.at(-1).body.operationId, 'every request carries an operationId')
  await render(createElement(NotionListCard, { data: listCard.data, stopVoice: () => {} }))
  assert.ok(!container.textContent.includes(L.openInNotion) || container.querySelectorAll('a.task-row-link').length > 0, 'list rows are links themselves, with no separate Open button')
  assert.ok(container.textContent.includes('Launch plan') && container.textContent.includes(L.untrusted))
  queue = ['page']
  const page = await notion.tool({ operation: 'intent', intent: 'page', paramsJson: JSON.stringify({ pageId: 'x' }) })
  assert.equal(page.card.kind, 'notion_page')
  { const { NotionPageCard } = await server.ssrLoadModule('/src/app/NotionCards.tsx')
    assert.ok(page.card.doc?.blocks, 'pages arrive with a render tree (spec: rich-text)')
    await render(createElement(NotionPageCard, { data: page.card, stopVoice: () => {} }))
    assert.ok(container.querySelector('.rt') && !container.querySelector('pre.notion-body'), 'the page renders as a document, not raw markdown')
    await act(async () => root.render(null)) }
  queue = ['recent rate limited']
  const limited = await notion.tool({ operation: 'intent', intent: 'recent' })
  assert.equal(limited.code, 'rate_limited')
  queue = ['invalid params']
  const invalid = await notion.tool({ operation: 'intent', intent: 'search', paramsJson: JSON.stringify({ query: 'x', secret: 'y' }) })
  assert.equal(invalid.status, 'error'); assert.equal(invalid.code, 'invalid_params')
  // ---- writes are reviews: the model gets review_required, never a success ----
  // ---- the shared yes/no matcher (shared/fixtures/voice-approval.json) ----
  const { decideApproval } = await server.ssrLoadModule('/src/lib/voice-approval.ts')
  const vectors = JSON.parse(await readFile('../../shared/fixtures/voice-approval.json')).vectors
  for (const vector of vectors) assert.equal(decideApproval(vector.text), vector.expect, JSON.stringify(vector.text))
  const { UserAnswer } = await server.ssrLoadModule('/src/lib/voice-approval.ts')
  const heardCalls = [], answer = new UserAnswer(async (text, via) => { heardCalls.push([text, via]) })
  answer.speech(' ye'); answer.speech('s'); await answer.boundary(); await answer.boundary()
  assert.deepEqual(heardCalls, [['ye' + 's', 'voice']], 'a turn of speech is heard once, when it is complete')
  answer.speech('no'); answer.reset(); await answer.boundary(); await answer.typed('ok')
  assert.deepEqual(heardCalls.at(-1), ['ok', 'typed'], 'a stopped session forgets half-heard speech; typed text is heard as typed')
  // ---- writes: the assistant asks, the user's own yes or no decides ----
  queue = ['comment review']
  const prepared = await notion.tool({ operation: 'intent', intent: 'comment', paramsJson: JSON.stringify({ pageId: 'x', text: 'Copy is final' }) })
  assert.equal(prepared.status, 'review_required'); assert.match(prepared.approvalPrompt, /Should I go ahead\? Say yes or no\.$/); assert.match(prepared.message, /Ask the user the approvalPrompt/)
  assert.ok(!('digest' in prepared), 'the model never sees the digest')
  const reviewCard = cards.snapshot().find(card => card.id === `notion:${prepared.taskId}`)
  assert.ok(reviewCard && cardNeedsAttention(reviewCard), 'a pending review needs the user and is never evicted or closed by the assistant')
  assert.notEqual(cards.manage({ action: 'close', cardId: reviewCard.id }).status, 'ok', 'the assistant cannot close a pending review')
  await render(createElement(NotionReviewCard, { row: reviewCard.notion, store: notion, stopVoice: () => {} }))
  const text = container.textContent
  assert.ok(text.indexOf('Notion · Work · Acme') < text.indexOf('Launch plan') && text.includes(L.approve) && text.includes(L.reject) && text.includes(L.voiceHint) && text.includes(reviewCard.notion.approvalPrompt), 'review card order, the question and the hint')
  assert.equal(container.querySelector('input'), null, 'nothing to type on the card')
  {
    const details = [...container.querySelectorAll('details.card-disclosure')].filter(node => node.querySelector('summary').textContent === 'Details')
    assert.equal(details.length, 1, 'one Details disclosure'); assert.equal(details[0].open, false, 'collapsed')
    assert.ok(details[0].textContent.includes(L.exactArguments), 'raw arguments live in Details')
    assert.ok(!details[0].contains(container.querySelector('.task-card-actions button.primary')), 'approve stays outside Details')
  }
  await act(async () => root.render(null))
  let before = requests.length
  assert.equal(await notion.hearUser('what does it change?', 'voice'), null); assert.equal(requests.length, before, 'a question decides nothing')
  assert.equal(await notion.hearUser('yes but put it under projects instead please', 'voice'), null); assert.equal(requests.length, before, 'a long answer decides nothing')
  queue = ['approve comment']
  assert.equal(await notion.hearUser('Yes, go ahead.', 'typed'), 'yes')
  const approval = requests.at(-1)
  assert.ok(approval.url.endsWith(`/notion/actions/${reviewCard.notion.id}/approve`) && approval.body.digest === reviewCard.notion.digest && approval.body.via === 'typed', 'the typed yes approves with the displayed digest')
  before = requests.length
  assert.equal(await notion.hearUser('yes', 'voice'), null, 'an answer only decides the review the assistant just asked about, once'); assert.equal(requests.length, before)
  // ---- high tier: asked by voice, no typing; a spoken yes approves ----
  queue = ['trash review']
  let trash; await act(async () => { trash = await notion.tool({ operation: 'intent', intent: 'trash', paramsJson: JSON.stringify({ pageIds: ['x'] }) }) })
  assert.match(trash.approvalPrompt, /“Old spec”/)
  queue = ['approve trash by voice']
  assert.equal(await notion.hearUser('yeah', 'voice'), 'yes')
  assert.equal(requests.at(-1).body.via, 'voice'); assert.ok(!('typedConfirmation' in requests.at(-1).body))
  // ---- a spoken no rejects ----
  queue = ['stale review']
  const stale = await notion.tool({ operation: 'intent', intent: 'comment', paramsJson: JSON.stringify({ pageId: 'x', text: 'Later' }) })
  queue = ['comment done']  // any recorded action reply; the request itself is what's checked
  assert.equal(await notion.hearUser("no, don't", 'voice'), 'no')
  assert.ok(requests.at(-1).url.endsWith(`/notion/actions/${stale.taskId}/cancel`), 'a no rejects the review')
  // ---- several pages in one call, several changes decided by one yes (spec: parallel-tools) ----
  // ---- "all my pages": browse every section, no query needed ----
  queue = ['all pages']
  const everything = await notion.tool({ operation: 'intent', intent: 'all_pages' })
  assert.equal(requests.at(-1).body.intent, 'all_pages'); assert.deepEqual(requests.at(-1).body.params, {})
  assert.ok(everything.card.items.length >= 2 && everything.card.items.every(item => item.id && item.section), 'every page has an ID and its section')
  const allCard = cards.snapshot().find(card => card.kind === 'notion_list' && card.data.intent === 'all_pages')
  assert.equal(allCard?.title, L.allPagesTitle)
  assert.match(toolConfig.instruction, /intent=all_pages/); assert.match(toolConfig.instruction, /never ask the user for a search query/)
  queue = ['pages in parallel']
  const pages = await notion.tool({ operation: 'intent', intent: 'pages', paramsJson: JSON.stringify({ pageIds: ['a', 'b', 'c'] }) })
  assert.equal(pages.card.kind, 'notion_pages'); assert.deepEqual(pages.card.items.map(item => item.status), ['succeeded', 'succeeded', 'failed'])
  const pagesCard = cards.snapshot().find(card => card.kind === 'notion_pages')
  assert.ok(pagesCard && pagesCard.title.startsWith(L.pagesTitle))
  const { NotionPagesCard } = await server.ssrLoadModule('/src/app/NotionCards.tsx')
  await render(createElement(NotionPagesCard, { data: pagesCard.data, stopVoice: () => {} }))
  assert.ok(container.textContent.includes('Launch plan') && container.textContent.includes('Roadmap') && container.textContent.includes(L.pageFailed), 'one section per page, the failed one says so')
  await act(async () => root.render(null))
  queue = ['pages over the limit']
  assert.equal((await notion.tool({ operation: 'intent', intent: 'pages', paramsJson: JSON.stringify({ pageIds: Array.from({ length: 11 }, (_, index) => `p${index}`) }) })).code, 'invalid_params')
  await notion.hearUser('show me the comments', 'voice')  // the user's next turn
  notion.group.subscribe(() => cards.recordGroup(notion.group.view()))
  const grouped = []
  for (const name of ['group review 1', 'group review 2', 'group review 3']) { queue = [name]; grouped.push(await notion.tool({ operation: 'intent', intent: 'comment', paramsJson: JSON.stringify({ pageId: 'x', text: 'Shipped' }) })) }
  assert.ok(grouped.every(result => result.status === 'review_required'))
  assert.match(notion.group.prompt(), /^3 changes are ready: .*“Launch plan”.*“Old spec”.*“Roadmap”\. Should I go ahead with all 3\? Say yes or no\.$/)
  const groupCard = cards.snapshot().find(card => card.kind === 'pending_changes')
  assert.ok(groupCard && cardNeedsAttention(groupCard), 'the Pending changes card needs the user')
  assert.notEqual(cards.manage({ action: 'close', cardId: groupCard.id }).status, 'ok', 'the assistant cannot close it')
  queue = ['group approve 1', 'group approve 2', 'group approve 3']
  before = requests.length
  assert.equal(await notion.hearUser('yes', 'voice'), 'yes')
  const groupApprovals = requests.slice(before)
  assert.deepEqual(groupApprovals.map(row => row.url.split('/notion')[1]).sort(), grouped.map(result => `/actions/${result.taskId}/approve`).sort(), 'one yes approves all three')
  assert.ok(groupApprovals.every(row => row.body.via === 'voice' && /^[0-9a-z-]+$/.test(row.body.digest)), 'each with its own digest')
  assert.ok(notion.group.view().entries.every(entry => entry.state !== 'pending'))
  // ---- refusals are surfaced, not retried ----
  for (const [name, args, code] of [['blocked tool', { operation: 'call', toolName: 'notion-create-file-upload', argumentsJson: '{}' }, 'unsupported_in_orbit'],
    ['backend-only field', { operation: 'call', toolName: 'notion-delete-pages', argumentsJson: JSON.stringify({ page_ids: ['x'], user_confirmed: true }) }, 'backend_only_argument'],
    ['read-only refuses changes', { operation: 'intent', intent: 'comment', paramsJson: JSON.stringify({ pageId: 'x', text: 'x' }) }, 'read_only_connection'],
    ['two workspaces need a choice', { operation: 'intent', intent: 'recent' }, 'account_selection_required']]) {
    queue = [name]; const before = requests.length
    const result = await notion.tool(args)
    assert.equal(result.code, code, name); assert.equal(requests.length, before + 1, `${name} isn't retried`)
  }
  // ---- URLs ----
  assert.equal(safeNotionURL('https://www.notion.so/abc'), 'https://www.notion.so/abc')
  for (const bad of ['http://www.notion.so/a', 'https://notion.so.evil.test/a', 'https://a:b@www.notion.so/', 'javascript:alert(1)', 'https://www.notion.site/x', 'https://www.notion.so:8443/x']) assert.equal(safeNotionURL(bad), null, bad)
  assert.ok(safeAuthorizationURL('https://mcp.notion.com/authorize?x=1') && !safeAuthorizationURL('https://mcp.notion.test/authorize'))
  // ---- account switch drops late responses ----
  queue = ['status connected']
  globalThis.orbitNotionAuth.currentUser = { uid: 'bob' }
  const late = await notion.tool({ operation: 'status' })
  assert.equal(late.status, 'error'); assert.match(late.error, /account changed/)
  console.log(`ORBIT_NOTION_CHECK success: ${contract.steps.length} recorded backend steps replayed through the web store and cards (allowlist before network, read cards, review_required for writes, the user's own yes/no by voice or typing (shared vectors), digest-bound approve, refusals, safe URLs, account switch).`)
} finally { await act(async () => root.unmount()); await server.close(); dom.window.close() }
