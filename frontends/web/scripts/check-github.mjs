// GitHub on the web: replays the backend's recorded contract (shared/fixtures/github-contract.json) through the real store and cards.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'HTMLInputElement', 'Element', 'Node', 'Event', 'MouseEvent', 'InputEvent']) globalThis[key] = dom.window[key]
globalThis.IS_REACT_ACT_ENVIRONMENT = true
globalThis.orbitGitHubAuth = { currentUser: { uid: 'alice' }, onAuthStateChanged() { return () => {} } }
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error', plugins: [{
  name: 'github-isolation', enforce: 'pre',
  resolveId(id, importer) { if (id === './account' && ['/src/lib/github.ts', '/src/lib/notion.ts', '/src/lib/live-voice.ts', '/src/lib/workspace.ts'].some(path => importer?.endsWith(path))) return '\0github-auth' },
  load(id) { if (id === '\0github-auth') return 'export const accountAuth=globalThis.orbitGitHubAuth' },
}] })
const contract = JSON.parse(await readFile('../../shared/fixtures/github-contract.json'))
const toolConfig = JSON.parse(await readFile('../../shared/config/github-tool.json'))
const intentConfig = JSON.parse(await readFile('../../shared/config/github-intents.json'))
const step = name => { const row = contract.steps.find(entry => entry.name === name); assert.ok(row, `missing step ${name}`); return row }
const container = document.getElementById('root'), root = createRoot(container)
const user = { uid: 'alice', getIdToken: async () => 'firebase-only' }
const L = intentConfig.labels
try {
  const { GitHubStore, safeGitHubURL, safeAuthorizationURL, checkModelArgs, MODEL_FIELDS } = await server.ssrLoadModule('/src/lib/github.ts')
  const { TaskCardStore, cardNeedsAttention } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const { githubDeclaration } = await server.ssrLoadModule('/src/lib/firebase.ts')
  const { GitHubReviewCard, GitHubAccountsCard, GitHubListCard, GitHubItemCard, GitHubCodeCard } = await server.ssrLoadModule('/src/app/GitHubCards.tsx')
  const render = async element => { await act(async () => { root.render(element) }) }
  // ---- declaration and model-field allowlist ----
  assert.deepEqual(Object.keys(githubDeclaration.parameters.properties).sort(), [...toolConfig.modelFields].sort(), 'the declaration has exactly the shared model fields')
  assert.deepEqual([...MODEL_FIELDS].sort(), [...toolConfig.modelFields].sort())
  for (const forbidden of ['approve', 'digest', 'typedConfirmation', 'confirm', 'tier', 'token']) assert.ok(!toolConfig.modelFields.includes(forbidden), `no ${forbidden} field for the model`)
  const requests = []
  const reply = (status, json) => ({ ok: status < 400, status, json: async () => json })
  let queue = []
  const fetcher = async (url, init) => { requests.push({ url, method: init.method, body: init.body ? JSON.parse(init.body) : undefined }); const row = step(queue.shift()); return reply(row.status, row.response) }
  const cards = new TaskCardStore()
  const github = new GitHubStore(user, cards, fetcher)
  for (const bad of [{ operation: 'approve' }, { operation: 'intent', intent: 'comment', typedConfirmation: 'ada/site' }, { operation: 'intent', intent: 'merge_everything' }, { operation: 'call', toolName: 'merge_pull_request', digest: 'x' }]) {
    assert.equal((await github.tool(bad)).status, 'error', JSON.stringify(bad))
  }
  assert.equal(requests.length, 0, 'unknown fields and operations are refused before any network call (G10 has no shortcut either)')
  assert.throws(() => checkModelArgs({ operation: 'call', argumentsJson: '[1]' }), /JSON object/)
  // ---- accounts ----
  queue = ['status connected', 'pending actions']
  await github.refresh(true)
  assert.ok(requests[0].url.endsWith('/github/status?installations=true'), 'opening the card asks for installations')
  assert.equal(github.snapshot().status.connections[0].login, 'ada')
  assert.ok(cards.snapshot().some(card => card.kind === 'github_accounts'))
  assert.ok(cards.snapshot().some(card => card.kind === 'github_review' && card.github.status === 'pending'), 'pending reviews from the backend appear on every device')
  await render(createElement(GitHubAccountsCard, { store: github, stopVoice: () => {} }))
  for (const label of [L.connect, L.disconnect, L.readOnly, L.saveLabel, L.reconnect]) assert.ok(container.textContent.includes(label), `accounts card shows ${label}`)
  assert.ok(container.textContent.includes(L.installations) && container.textContent.includes('ada'), 'installations are listed')
  assert.ok(!container.textContent.includes(L.refresh), 'no Refresh button: the card refreshes itself')
  {
    const manage = container.querySelector('.workspace-account details.manage')
    assert.ok(manage && manage.querySelector('summary').textContent === 'Manage' && !manage.open, 'row actions sit in a collapsed Manage disclosure')
    for (const label of [L.saveLabel, L.reconnect, L.disconnect, L.readOnly]) assert.ok(manage.textContent.includes(label), `Manage holds ${label}`)
  }
  assert.ok(!container.textContent.includes(L.installMore), 'the recorded install link is on a test host, so it is not offered')
  queue = ['read-only on', 'pending actions']
  await act(async () => { await github.refresh() })
  assert.equal(github.snapshot().status.connections[0].installations?.[0]?.account, 'ada', 'polling without installations keeps the last list')
  await act(async () => root.render(null))
  // ---- reads become cards ----
  queue = ['inbox']
  const inbox = await github.tool({ operation: 'intent', intent: 'inbox' })
  assert.equal(inbox.card.kind, 'github_list')
  const listCard = cards.snapshot().find(card => card.kind === 'github_list')
  for (const title of ['Fix login', 'Speed up build']) assert.ok(listCard.data.items.some(item => item.title === title), title)
  assert.equal(requests.at(-1).body.connectionId, github.snapshot().selected); assert.ok(requests.at(-1).body.operationId)
  await render(createElement(GitHubListCard, { data: listCard.data, stopVoice: () => {} }))
  assert.ok(container.querySelectorAll('a.task-row-link').length > 0 && !container.querySelector('a.browser-handoff'), 'list rows are links themselves, with no separate Open button')
  assert.ok(container.textContent.includes('Fix login') && container.textContent.includes(L.untrusted) && container.querySelectorAll('a').length >= 2)
  queue = ['pr with checks']
  const pr = await github.tool({ operation: 'intent', intent: 'pr', paramsJson: JSON.stringify({ repo: 'ada/site', number: 4 }) })
  assert.deepEqual(pr.card.checks, { passing: 1, failing: 1, pending: 0 })
  await render(createElement(GitHubItemCard, { data: pr.card, stopVoice: () => {} }))
  assert.match(container.textContent, /1 failing/)
  queue = ['file']
  const file = await github.tool({ operation: 'intent', intent: 'file', paramsJson: JSON.stringify({ repo: 'ada/site', path: 'README.md' }) })
  assert.ok(file.card.doc?.blocks && file.card.language === 'markdown', 'a markdown file arrives as a render tree (spec: rich-text)')
  await render(createElement(GitHubCodeCard, { data: file.card, stopVoice: () => {} }))
  assert.match(container.textContent, /Old line/)
  await act(async () => root.render(null))
  queue = ['invalid params']
  assert.equal((await github.tool({ operation: 'intent', intent: 'comment', paramsJson: JSON.stringify({ repo: 'not a repo', number: 1, body: 'x' }) })).code, 'invalid_params')
  // ---- writes are reviews ----
  queue = ['comment review']
  const prepared = await github.tool({ operation: 'intent', intent: 'comment', paramsJson: JSON.stringify({ repo: 'ada/site', number: 3, body: 'Fixed in #4' }) })
  assert.equal(prepared.status, 'review_required'); assert.ok(!('digest' in prepared), 'the model never sees the digest')
  const reviewCard = cards.snapshot().find(card => card.id === `github:${prepared.taskId}`)
  assert.ok(reviewCard && cardNeedsAttention(reviewCard))
  assert.notEqual(cards.manage({ action: 'close', cardId: reviewCard.id }).status, 'ok', 'the assistant cannot close a pending review')
  await render(createElement(GitHubReviewCard, { row: reviewCard.github, store: github, stopVoice: () => {} }))
  {
    const details = [...container.querySelectorAll('details.card-disclosure')].filter(node => node.querySelector('summary').textContent === 'Details')
    assert.equal(details.length, 1, 'one Details disclosure'); assert.equal(details[0].open, false, 'collapsed')
    assert.ok(details[0].textContent.includes(L.exactArguments), 'raw arguments live in Details')
  }
  let text = container.textContent
  assert.ok(text.indexOf('GitHub · Personal · @ada') < text.indexOf('ada/site') && text.indexOf('ada/site') < text.indexOf('#3 Fix login'), 'account, then repository, then target')
  assert.ok(text.includes(L.visibility.public) && text.includes(L.approve) && text.includes(L.reject))
  queue = ['approve comment']
  await act(async () => { await github.approve(reviewCard.github) })
  assert.ok(requests.at(-1).url.endsWith(`/github/actions/${reviewCard.github.id}/approve`) && requests.at(-1).body.digest === reviewCard.github.digest && !('typedConfirmation' in requests.at(-1).body) && requests.at(-1).body.via === 'card')
  assert.ok(prepared.approvalPrompt && prepared.approvalPrompt.includes('Say yes or no') && prepared.message.includes('approvalPrompt'), 'the model gets the question to ask and the shared message')
  // ---- parallel-tools: two comment reviews from one turn, approved together with Approve all (never by voice) ----
  const { ApprovalGroup } = await server.ssrLoadModule('/src/lib/approval-group.ts')
  const realNow = Date.now; Date.now = () => 1699999000000 // the recorded reviews expire at 1700000000
  github.group = new ApprovalGroup({ github: github.groupActions })
  for (const name of ['parallel issue read 3', 'parallel issue read 5']) { queue = [name]; assert.equal((await github.tool({ operation: 'intent', intent: 'issue', paramsJson: '{}' })).action.status, 'succeeded') }
  const groupReviews = []
  for (const name of ['group review 1', 'group review 2']) { queue = [name]; groupReviews.push(await github.tool({ operation: 'intent', intent: 'comment', paramsJson: '{}' })) }
  assert.equal(github.group.size(), 2); assert.match(github.group.prompt(), /Should I go ahead with both\? Say yes or no\.$/)
  let before = requests.length
  queue = ['group approve 1', 'group approve 2']
  assert.equal(await github.group.hear('yes', 'voice'), 'yes')
  assert.deepEqual(requests.slice(before).map(row => row.url.split('/github')[1]).sort(), groupReviews.map(review => `/actions/${review.taskId}/approve`).sort(), 'a spoken yes approves ordinary GitHub changes')
  assert.ok(requests.slice(before).every(row => row.body.via === 'voice' && row.body.digest), 'via voice and the reviewed digest are sent')
  github.group = undefined
  // ---- G6: a merge with failing checks needs the typed owner/name ----
  let merge; queue = ['merge review']
  await act(async () => { merge = await github.tool({ operation: 'intent', intent: 'merge_pr', paramsJson: JSON.stringify({ repo: 'ada/site', number: 4, method: 'squash' }) }) })
  const mergeRow = cards.snapshot().find(card => card.id === `github:${merge.taskId}`).github
  assert.equal(mergeRow.confirmationText, 'ada/site')
  await render(createElement(GitHubReviewCard, { row: mergeRow, store: github, stopVoice: () => {} }))
  text = container.textContent
  assert.match(text, /1 failing/); assert.ok(text.includes('Checks aren’t all passing'))
  const approveButton = () => [...container.querySelectorAll('button')].find(button => button.textContent === L.approve)
  const input = container.querySelector('.notion-typed input')
  const type = async value => { await act(async () => { Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, 'value').set.call(input, value); input.dispatchEvent(new dom.window.Event('input', { bubbles: true })) }) }
  assert.equal(approveButton().disabled, true)
  await type('site'); assert.equal(approveButton().disabled, true, 'the repository name must be exact')
  await type('ada/site'); assert.equal(approveButton().disabled, false)
  queue = ['approve merge']
  await act(async () => { approveButton().click(); await new Promise(resolve => setTimeout(resolve, 20)) })
  assert.equal(requests.at(-1).body.typedConfirmation, 'ada/site')
  await act(async () => root.render(null))
  // ---- G13 diff, G5 guard, G9 reconcile, refusals ----
  github.group = new ApprovalGroup({ github: github.groupActions })
  queue = ['push to default branch']
  const push = await github.tool({ operation: 'call', toolName: 'push_files', argumentsJson: JSON.stringify({ owner: 'ada', repo: 'site', branch: 'main', message: 'docs', files: [{ path: 'README.md', content: 'x' }] }) })
  const pushRow = cards.snapshot().find(card => card.id === `github:${push.taskId}`).github
  assert.equal(pushRow.tier, 'high'); assert.match(pushRow.preview.diff, /-Old line/)
  // A change that needs the repository name: a spoken yes or name points to the message box; only the typed name approves.
  assert.ok(pushRow.requiresTypedConfirmation && push.approvalPrompt.includes(pushRow.confirmationText) && push.approvalPrompt.includes('message box'), 'the model is told to ask for the typed name')
  assert.equal(github.group.members()[0].confirmText, pushRow.confirmationText)
  let sent = requests.length
  assert.equal(await github.group.hear('yes', 'voice'), 'typed_needed'); assert.equal(github.group.typedNeeded(), pushRow.confirmationText)
  assert.equal(await github.group.hear(pushRow.confirmationText, 'voice'), 'typed_needed')
  assert.equal(await github.group.hear('something else', 'typed'), null); assert.equal(requests.length, sent, 'nothing is approved without the typed name')
  queue = ['approve merge']
  assert.equal(await github.group.hear(` ${pushRow.confirmationText.toUpperCase()} `, 'typed'), 'yes')
  assert.deepEqual([requests.at(-1).body.typedConfirmation, requests.at(-1).body.via], [pushRow.confirmationText, 'typed'])
  github.group = undefined; Date.now = realNow
  queue = ['public write after private read']
  const guarded = await github.tool({ operation: 'intent', intent: 'comment', paramsJson: JSON.stringify({ repo: 'ada/site', number: 3, body: 'hello' }) })
  const guardRow = cards.snapshot().find(card => card.id === `github:${guarded.taskId}`).github
  assert.equal(guardRow.tier, 'high'); assert.ok(guardRow.preview.warnings.some(warning => warning.includes('private repository content')))
  queue = ['check github reconciles']
  const issueRow = step('create issue unknown').response.action
  await act(async () => { await github.check(issueRow) })
  assert.equal(cards.snapshot().find(card => card.id === `github:${issueRow.id}`).github.status, 'succeeded')
  for (const [name, args, code] of [['blocked tool', { operation: 'call', toolName: 'delete_repository', argumentsJson: '{"owner":"ada","repo":"site"}' }, 'unsupported_in_orbit'],
    ['read-only refuses changes', { operation: 'intent', intent: 'comment', paramsJson: JSON.stringify({ repo: 'ada/site', number: 3, body: 'x' }) }, 'read_only_connection'],
    ['two accounts need a choice', { operation: 'intent', intent: 'inbox' }, 'account_selection_required']]) {
    queue = [name]; const before = requests.length
    const result = await github.tool(args)
    assert.equal(result.code, code, name); assert.equal(requests.length, before + 1, `${name} isn't retried`)
  }
  // ---- G16: only github.com https links open ----
  assert.equal(safeGitHubURL('https://github.com/ada/site/pull/4'), 'https://github.com/ada/site/pull/4')
  for (const bad of ['http://github.com/a', 'https://github.com.evil.example/a', 'https://a:b@github.com/', 'javascript:alert(1)', 'https://gist.github.com/x', 'https://github.com:8443/x']) assert.equal(safeGitHubURL(bad), null, bad)
  assert.ok(safeAuthorizationURL('https://github.com/login/oauth/authorize?client_id=x') && !safeAuthorizationURL('https://github.com/evil') && !safeAuthorizationURL('https://github.test/login/oauth/authorize'))
  // ---- account switch drops late responses ----
  globalThis.orbitGitHubAuth.currentUser = { uid: 'bob' }
  queue = ['status connected']
  const late = await github.tool({ operation: 'status' })
  assert.equal(late.status, 'error'); assert.match(late.error, /account changed/)
  console.log(`ORBIT_GITHUB_CHECK success: ${contract.steps.length} recorded backend steps replayed through the web store and cards (allowlist before network, inbox/PR/file cards, review_required, typed owner/name for merges, diff, private-to-public guard, Check GitHub, refusals, github.com-only links, account switch).`)
} finally { await act(async () => root.unmount()); await server.close(); dom.window.close() }
