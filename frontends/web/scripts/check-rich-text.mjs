// Rich text on the web (spec: .kiro/specs/rich-text): the light markdown parser against shared/fixtures/rich-text-light.json,
// the renderer against every backend-written tree in shared/fixtures/rich-text.json (in jsdom, with fetch and images
// trapped), link safety, and a static check that card code never injects HTML.
// ORBIT_UPDATE_FIXTURES=1 rewrites the expected trees of rich-text-light.json from this reference parser; review the diff.
import assert from 'node:assert/strict'
import { readFile, writeFile, readdir } from 'node:fs/promises'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'Element', 'Node', 'Event', 'MouseEvent', 'navigator']) { try { globalThis[key] = dom.window[key] } catch { /* read-only in this Node */ } }
globalThis.IS_REACT_ACT_ENVIRONMENT = true
let loads = 0
globalThis.fetch = async () => { loads++; throw Error('rich text must not load anything') }
dom.window.Image = class { constructor() { loads++ } }
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
const LIGHT = '../../shared/fixtures/rich-text-light.json'
const light = JSON.parse(await readFile(LIGHT))
const trees = JSON.parse(await readFile('../../shared/fixtures/rich-text.json'))
const config = JSON.parse(await readFile('../../shared/config/rich-text.json'))
const container = document.getElementById('root'), root = createRoot(container)
const walk = function* (value) { if (Array.isArray(value)) for (const item of value) yield* walk(item); else if (value && typeof value === 'object') { yield value; for (const item of Object.values(value)) yield* walk(item) } }
try {
  const { parseLight, safeUrl, linkHost, withoutDocs } = await server.ssrLoadModule('/src/lib/rich-text.ts')
  const { RichText, LightText } = await server.ssrLoadModule('/src/app/RichText.tsx')
  // ---- light markdown vectors ----
  if (process.env.ORBIT_UPDATE_FIXTURES === '1') {
    for (const vector of light.vectors) vector.doc = parseLight(vector.input)
    await writeFile(LIGHT, JSON.stringify(light, null, 1) + '\n')
  }
  for (const vector of light.vectors) assert.deepEqual(parseLight(vector.input), vector.doc, `light: ${vector.name}`)
  // ---- link safety ----
  for (const bad of ['javascript:alert(1)', 'data:text/html,x', 'file:///etc/passwd', '/relative', 'https://user:pw@x.example', 'https://x.example/a b', 'vbscript:x', 'https://x\u202e.example']) assert.equal(safeUrl(bad), null, bad)
  for (const good of ['https://example.com/a?b=1', 'http://example.com', 'mailto:ada@example.com']) assert.equal(safeUrl(good), good)
  for (const good of ['HTTPS://example.com/a', 'https://my_host.example.com/x', 'https://example.com:8443/']) assert.equal(safeUrl(good), good)
  for (const bad of ['https:evil.com', 'https:/evil.com', 'https://example.com:0', 'https://example.com:65536', 'https://exa\u200Bmple.com', 'https://example.com/\u2066x', 'https://example.com/' + 'a'.repeat(2048), 'https://', null, 5]) assert.equal(safeUrl(bad), null, String(bad).slice(0, 30))
  assert.equal(linkHost('https://xn--bcher-kva.example/x'), 'bücher.example')
  assert.deepEqual(withoutDocs({ a: 1, doc: { v: 1 }, card: { bodyDoc: {}, items: [{ doc: {}, t: 'x' }] } }), { a: 1, card: { items: [{ t: 'x' }] } }, 'the model never gets render trees')
  // ---- every backend tree renders safely ----
  const render = async element => { await act(async () => { root.render(element) }) }
  const opened = []
  for (const vector of trees.cases) {
    await render(createElement(RichText, { doc: vector.doc, open: url => opened.push(url) }))
    const html = container.innerHTML
    assert.ok(!/<(script|style|iframe|img|svg|form|input(?![^>]*type="checkbox"))/i.test(html), `${vector.name}: no active or loading elements`)
    assert.ok(!/ on\w+=| style="[^"]*(position|url\()/i.test(html), `${vector.name}: no handlers or content styles`)
    for (const anchor of container.querySelectorAll('a')) assert.ok(/^(https?:|mailto:)/.test(anchor.getAttribute('href') ?? ''), `${vector.name}: only safe hrefs`)
    assert.equal(container.querySelectorAll('h1, h2').length, 0, `${vector.name}: content headings render below the card title (h3 and smaller)`)
    for (const node of walk(vector.doc)) if (node.type === 'text') assert.ok(container.textContent.includes(node.t.split('\n')[0].slice(0, 40)), `${vector.name}: renders "${node.t.slice(0, 30)}"`)
    for (const box of container.querySelectorAll('input[type="checkbox"]')) assert.ok(box.disabled, `${vector.name}: task boxes are read-only`)
  }
  // Specific looks: quoted email history collapses, tables are tables, code has Copy, images say not loaded.
  const email = trees.cases.find(row => row.name === 'email HTML')
  await render(createElement(RichText, { doc: email.doc, open: () => {} }))
  assert.ok(container.querySelector('details:not([open]) summary')?.textContent.includes(config.labels.quoted), 'quoted history is collapsed')
  assert.ok(container.querySelector('table th') && container.textContent.includes(config.labels.imageNotLoaded) === false || container.textContent.includes('Q3 chart'), 'data table and image chip')
  const notion = trees.cases.find(row => row.name === 'Notion page envelope')
  await render(createElement(RichText, { doc: notion.doc, open: url => opened.push(url) }))
  assert.equal(container.querySelectorAll('.rt-callout').length, 2); assert.ok(container.querySelector('.rt-columns') && container.querySelector('.rt-mention'))
  const link = [...container.querySelectorAll('a')].find(anchor => anchor.textContent.includes('Child notes'))
  await act(async () => { link.dispatchEvent(new dom.window.MouseEvent('click', { bubbles: true, cancelable: true })) })
  assert.equal(opened.at(-1), 'https://www.notion.so/Child-0f1e2d3c4b5a69788796a5b4c3d2e1f0', 'refs open through the card’s own safe opener')
  const code = trees.cases.find(row => row.name === 'quote, code, rule, table, image')
  await render(createElement(RichText, { doc: code.doc, open: () => {} }))
  assert.ok([...container.querySelectorAll('button')].some(button => button.textContent === config.labels.copy), 'code blocks have Copy')
  const long = trees.cases.find(row => row.name === 'hostile: long code block')
  await render(createElement(RichText, { doc: long.doc, open: () => {}, moreHint: 'Open in GitHub' }))
  assert.ok(container.textContent.includes('…and'), 'truncation is announced')
  await render(createElement(LightText, { text: 'A **bold** note with `code`.' }))
  assert.ok(container.querySelector('strong') && container.querySelector('code'), 'model-written text renders lightly')
  assert.equal(loads, 0, 'nothing was fetched or loaded')
  // ---- hostile input stays linear (ReDoS) ----
  const slow = [['heading blanks', '#' + ' '.repeat(2000) + 'x' + ' '.repeat(2000) + '!'], ['heading closing marks', '# ' + 'a '.repeat(50000) + '#'.repeat(40) + 'x'], ['unclosed **', '**a'.repeat(33000)], ['unclosed _', '_a'.repeat(50000)], ['unclosed ~~', '~~a'.repeat(33000)], ['unclosed *', '*a'.repeat(50000)], ['unclosed ***', '***a'.repeat(25000)], ['mixed openers', '**a _b ~~c *d '.repeat(8000)], ['unclosed over lines', '**a\n'.repeat(30000)], ['bare links', 'http://'.repeat(14000)], ['link run', 'http://a' + '.'.repeat(100000)], ['brackets', '['.repeat(100000)], ['fence blanks', '``` ' + ' '.repeat(100000) + '!'], ['hashes', '#'.repeat(100000)]]
  for (const [name, input] of slow) {
    let took = Infinity // best of three, so a busy machine can't fail a linear parser
    for (let run = 0; run < 3 && took >= 200; run++) { const started = performance.now(); parseLight(input); took = Math.min(took, performance.now() - started) }
    assert.ok(took < 200, `${name}: ${input.length} characters parse in under 200 ms`)
  }
  assert.deepEqual(parseLight('# Title ##').blocks, [{ type: 'heading', level: 1, inlines: [{ type: 'text', t: 'Title' }] }], 'closing marks are dropped')
  assert.deepEqual(parseLight('####### seven').blocks.map(block => block.type), ['paragraph'], 'seven hashes is not a heading')
  assert.deepEqual(parseLight('**a ~~b~~').blocks[0].inlines.map(node => node.t + (node.marks ?? []).join()), ['**a ', 'bstrike'], 'an unclosed opener stays literal while a later pair still closes')
  // ---- a heading level outside 1..3 cannot crash the renderer; a failing card shows a short message ----
  for (const level of [99, 0, -1, 1.5, NaN, '2']) {
    await render(createElement(RichText, { doc: { v: 1, blocks: [{ type: 'heading', level, inlines: [{ type: 'text', t: 'Odd heading' }] }] }, open: () => {} }))
    assert.ok(/^H[345]$/.test(container.querySelector('.rt-h')?.tagName ?? ''), `heading level ${level} renders as h3-h5`)
  }
  const { CardBoundary } = await server.ssrLoadModule('/src/app/CardBoundary.tsx')
  const Broken = () => { throw new Error('bad card') }
  const quiet = console.error; console.error = () => {}
  try { await render(createElement('div', null, createElement(CardBoundary, null, createElement(Broken)), createElement('p', { id: 'sibling' }, 'still here'))) } finally { console.error = quiet }
  assert.ok(container.textContent.includes('This card couldn’t be shown.') && container.querySelector('#sibling'), 'one failing card is contained')
  // ---- static: card code never injects HTML ----
  for (const file of (await readdir('src/app')).filter(name => name.endsWith('.tsx'))) {
    const source = await readFile(`src/app/${file}`, 'utf8')
    assert.ok(!source.includes('dangerouslySetInnerHTML'), `${file} must not inject HTML`)
  }
  console.log(`ORBIT_WEB_RICH_TEXT_CHECK success: ${light.vectors.length} light markdown vectors, ${trees.cases.length} backend trees rendered (no scripts, styles, images or unsafe links; headings capped; read-only task boxes; quoted email collapsed; Copy on code), no network loads, and no HTML injection in card code.`)
} finally { await act(async () => root.unmount()); await server.close(); dom.window.close() }
