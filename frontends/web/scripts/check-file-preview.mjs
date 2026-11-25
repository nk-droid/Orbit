// File previews on the web: replays shared/fixtures/file-preview-contract.json through the workspace client and the cards.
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
  resolveId(id, importer) { if (id === './account' && importer?.endsWith('/src/lib/workspace.ts')) return '\0google-auth' },
  load(id) { if (id === '\0google-auth') return 'export const accountAuth=globalThis.orbitGoogleAuth' },
}] })
const contract = JSON.parse(await readFile('../../shared/fixtures/file-preview-contract.json'))
const step = name => { const row = contract.steps.find(entry => entry.name === name); assert.ok(row, `missing step ${name}`); return row }
const settle = (ms = 10) => new Promise(resolve => setTimeout(resolve, ms))
const container = document.getElementById('root'), root = createRoot(container)
const render = async element => { await act(async () => { root.render(element); await settle() }); await act(async () => { await settle(20) }) }
const calls = [], created = [], revoked = []
let n = 0
URL.createObjectURL = blob => { const url = `blob:orbit/${++n}`; created.push({ url, type: blob.type }); return url }
URL.revokeObjectURL = url => { revoked.push(url) }
// Which fixture steps answer a POST (by previewId) and a GET (by previewId).
const answers = { post: new Map(), get: new Map() }
for (const [index, row] of contract.steps.entries()) { const id = row.response?.preview?.previewId; if (id) answers.post.set(id + ':' + row.name, row) }
let nextPost, nextGet
globalThis.fetch = async (url, init = {}) => {
  calls.push({ url: String(url), method: init.method || 'GET', auth: init.headers?.Authorization, body: init.body })
  const row = (init.method === 'POST' ? nextPost : nextGet)
  assert.ok(row, `unexpected ${init.method || 'GET'} ${url}`)
  const resp = row.response
  if ('bytes' in resp) return new Response(new Uint8Array(resp.bytes), { status: row.status, headers: { 'content-type': resp.contentType } })
  return new Response(JSON.stringify(resp), { status: row.status, headers: { 'content-type': 'application/json' } })
}
const user = { uid: 'alice', getIdToken: async () => 'firebase-only' }
try {
  const W = await server.ssrLoadModule('/src/lib/workspace.ts')
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const G = await server.ssrLoadModule('/src/app/GoogleCards.tsx')
  const F = await server.ssrLoadModule('/src/app/FilePreview.tsx')
  const WC = await server.ssrLoadModule('/src/app/WorkspaceCard.tsx')
  const store = new W.WorkspaceStore(user, new TaskCardStore())
  // 1. Every recorded preview record parses with the right kind and a safe open link; content maps to a viewer.
  const pairs = [['image preview', 'image content', 'image'], ['google doc preview', 'google doc content', 'pdf'], ['office preview', 'office content', 'pdf'], ['markdown preview', 'markdown content', 'doc'], ['gmail html preview', 'gmail html content', 'doc'], ['gmail octet-stream pdf', null, 'pdf']]
  for (const [previewName, contentName, kind] of pairs) {
    const record = step(previewName).response.preview
    const preview = W.parseFilePreview(record)
    assert.equal(preview.kind, kind, previewName); assert.equal(preview.name, record.name)
    assert.equal(preview.openUrl, W.safeViewURL(record.openUrl))
    if (contentName) {
      nextGet = step(contentName); const content = await store.previewContent(preview.previewId)
      assert.equal(content.kind, kind, contentName)
      if (kind === 'doc') assert.ok(Array.isArray(content.doc.blocks)); else assert.equal(content.blob.size, step(contentName).response.bytes)
    }
  }
  assert.equal(W.parseFilePreview(step('svg preview').response.preview).kind, 'other')
  assert.equal(W.parseFilePreview({ ...step('image preview').response.preview, kind: 'video' }).kind, 'other', 'unknown kinds become other')
  { // R6: size, names and ids
    const good = step('image preview').response.preview
    const parse = patch => W.parseFilePreview({ ...good, ...patch })
    for (const size of [0, 5, 1e15]) assert.equal(parse({ size }).size, size)
    for (const size of [-1, 1.5, NaN, Infinity, -Infinity, 1e15 + 2, 2 ** 60, '12', null, {}, true]) assert.equal(parse({ size }).size, null, 'size ' + String(size))
    assert.equal(parse({ name: 'a\u202Eexe.png\u2066\u200B\u200E\u200F\u202A\u2069\u200C\uFEFF' }).name, 'aexe.png', 'bidi controls and zero-width characters are stripped')
    assert.equal(parse({ name: '\u202E\u200B' }).name, 'File')
    for (const previewId of [5, null, undefined, {}, ['x'], '']) assert.equal(parse({ previewId }), null, 'non-string id: ' + String(previewId))
    assert.equal(parse({ kind: undefined }).kind, 'other'); assert.equal(parse({ kind: 42 }).kind, 'other')
  }
  assert.equal(W.parseFilePreview({ ...step('image preview').response.preview, openUrl: 'https://evil.example/x' }).openUrl, null, 'only Google hosts are linked')
  // 2. The requests carry the Firebase token only; errors surface the backend's message.
  nextPost = step('image preview')
  await store.previewFile({ source: 'drive', connectionId: 'c1', fileId: 'img1' })
  assert.ok(calls.at(-1).url.endsWith('/files/preview') && calls.at(-1).auth === 'Bearer firebase-only')
  for (const name of ['svg content refused', 'too large', "other user's preview", 'missing attachment']) {
    nextGet = step(name); await assert.rejects(() => store.previewContent('preview-x'), error => error.message === step(name).response.detail.message, name)
  }
  nextGet = step('invalid file id'); await assert.rejects(() => store.previewContent('preview-x'), /Orbit could not show this preview/)
  await assert.rejects(() => store.previewContent('../etc'), /could not read/)
  // 3. The "file" view kind is recognised; unknown kinds still fall back.
  const viewSource = await readFile('src/app/WorkspaceCard.tsx', 'utf8')
  assert.match(viewSource, /viewKinds = \[[^\]]*'file'/)
  // 4. FilePreview renders each kind.
  const show = async (previewName, contentName) => { nextGet = contentName ? step(contentName) : undefined; await render(createElement(F.FilePreview, { preview: W.parseFilePreview(step(previewName).response.preview), store })) }
  await show('image preview', 'image content')
  assert.equal(container.querySelector('img')?.getAttribute('src'), created.at(-1).url); assert.equal(created.at(-1).type, 'image/png')
  assert.match(container.textContent, /photo\.png/); assert.match(container.textContent, /Image · 70 B/)
  assert.equal(container.querySelector('a.file-open')?.getAttribute('href'), 'https://drive.google.com/file/d/img1/view')
  assert.match(container.textContent, /Open in Google Drive/)
  const before = revoked.length
  await show('google doc preview', 'google doc content')
  assert.ok(revoked.length > before, 'the previous blob URL is revoked')
  const object = container.querySelector('object'); assert.equal(object.getAttribute('type'), 'application/pdf'); assert.match(object.getAttribute('data'), /^blob:/)
  await show('markdown preview', 'markdown content')
  assert.ok(container.querySelector('.rt, .rich-text, h1, .file-doc') && container.textContent.includes('Title'), 'the doc tree renders')
  const callsBefore = calls.length
  await show('svg preview', null)
  assert.equal(calls.length, callsBefore, 'an "other" file fetches nothing'); assert.match(container.textContent, /Open in Google Drive/); assert.equal(container.querySelector('img, object'), null)
  nextGet = step('too large'); await render(createElement(F.FilePreview, { preview: W.parseFilePreview(step('image preview').response.preview), store }))
  assert.match(container.querySelector('[role=alert]').textContent, /larger than 20 MB/); assert.ok(container.querySelector('a.file-open'))
  await render(createElement('span')); assert.ok(revoked.length >= created.length - 1)
  // 5. Gmail chips: one per file, POST only on tap, one open at a time, close hides.
  const data = { connectionId: 'c1', messages: [{ messageId: 'm1', from: { email: 'a@b.c' }, to: [], date: '', subject: 'S', text: 'hi', attachments: ['notes.html', 'scan.pdf'], files: [
    { name: 'notes.html', mimeType: 'text/html', size: 60, messageId: 'm1', attachmentId: 'a1' }, { name: 'scan.pdf', mimeType: 'application/pdf', size: 44, messageId: 'm1', attachmentId: 'a2' }] }] }
  const posts = () => calls.filter(call => call.method === 'POST' && call.url.endsWith('/files/preview')).length
  const base = posts()
  await render(createElement(G.MailThreadCard, { data, store }))
  const buttons = () => [...container.querySelectorAll('button')].filter(b => /^Preview /.test(b.getAttribute('aria-label') || ''))
  assert.deepEqual(buttons().map(b => b.getAttribute('aria-label')), ['Preview notes.html', 'Preview scan.pdf'])
  assert.equal(container.querySelectorAll('.file-chip').length, 2); assert.match(container.textContent, /60 B/)
  assert.equal(posts(), base, 'rendering never requests a preview')
  nextPost = step('gmail html preview'); nextGet = step('gmail html content')
  await act(async () => { buttons()[0].dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true })); await settle(30) }); await act(async () => { await settle(30) })
  assert.equal(posts(), base + 1)
  const body = JSON.parse(calls.filter(call => call.method === 'POST').at(-1).body)
  assert.deepEqual(body, { source: 'gmail', connectionId: 'c1', messageId: 'm1', attachmentId: 'a1' })
  assert.equal(container.querySelectorAll('.file-preview').length, 1); assert.match(container.textContent, /Open in Gmail/)
  nextPost = step('gmail octet-stream pdf'); nextGet = step('office content')
  await act(async () => { buttons()[1].dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true })); await settle(30) }); await act(async () => { await settle(30) })
  assert.equal(container.querySelectorAll('.file-preview').length, 1, 'one preview at a time'); assert.ok(container.querySelector('object'))
  await act(async () => { container.querySelector('.file-close').dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true })); await settle() })
  assert.equal(container.querySelectorAll('.file-preview').length, 0)
  // Older backends send no files: the plain attachment line stays.
  await render(createElement(G.MailThreadCard, { data: { messages: [{ ...data.messages[0], files: undefined }] } }))
  assert.match(container.textContent, /Attachments: notes\.html, scan\.pdf/); assert.equal(container.querySelectorAll('.file-chip').length, 0)
  console.log('file preview checks passed')
} finally { act(() => root.unmount()); await server.close() }
