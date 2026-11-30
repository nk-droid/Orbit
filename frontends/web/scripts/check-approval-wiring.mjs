// The approval group the voice session listens to must be the one every store adds its reviews to, also in React StrictMode, which
// runs useMemo twice and keeps the first result: the stores used to hold the second, so a typed or spoken yes reached no review.
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom = new JSDOM('<div id="root"></div>'); Object.assign(globalThis, { window: dom.window, document: dom.window.document, IS_REACT_ACT_ENVIRONMENT: true }); globalThis.sessionStorage = { getItem: () => null, setItem() {}, removeItem() {} }
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
try {
  const React = await import('react'), { createRoot } = await import('react-dom/client'), { useApprovalGroup } = await server.ssrLoadModule('/src/lib/use-approval-group.ts')
  const decided = [], store = name => ({ groupActions: { approve: async member => { decided.push([name, member.id]) }, reject: async () => {} } })
  for (const strict of [false, true]) {
    const stores = { notion: store('notion'), github: store('github'), workspace: store('workspace'), browse: store('browse'), workflows: store('workflows'), tasks: store('tasks'), memory: store('memory'), orbitSettings: store('settings'), screen: { groupActions: {} } }
    let group; const Probe = () => { group = useApprovalGroup(stores); return null }
    const root = createRoot(document.getElementById('root')); await React.act(async () => root.render(strict ? React.createElement(React.StrictMode, null, React.createElement(Probe)) : React.createElement(Probe)))
    for (const [name, value] of Object.entries(stores)) assert.equal(value.group, group, `${name} adds to the group the voice session hears${strict ? ' (strict mode)' : ''}`)
    for (const name of ['notion', 'github', 'workspace']) assert.ok(value => value && stores[name].outcomes === group.outcomes, name)
    assert.ok(group.outcomes && stores.notion.outcomes === group.outcomes && stores.workspace.outcomes === group.outcomes && stores.github.outcomes === group.outcomes && stores.workflows.outcomes === group.outcomes)
    decided.length = 0; stores.notion.group.add({ source: 'notion', id: 'n', summary: 'Create a page.', targets: [], voice: true, tap: true }); stores.workspace.group.add({ source: 'google', id: 'g', summary: 'Add an event.', targets: [], voice: true, tap: true })
    assert.equal(await group.hear('yes', 'typed'), 'yes'); assert.deepEqual(decided.sort(), [['notion', 'n'], ['workspace', 'g']])
    stores.workspace.group.add({ source: 'browser', id: 'run:1', summary: 'Save.', targets: [], voice: true, tap: true }); await group.hear('yes', 'typed'); assert.deepEqual(decided.at(-1), ['workflows', 'run:1'])
    await React.act(async () => root.unmount())
  }
  const { readFile } = await import('node:fs/promises'), app = await readFile('src/app/App.tsx', 'utf8')
  assert.ok(!/useMemo\([^]*?\.group = /.test(app), 'stores are never wired inside useMemo')
  const send = app.match(/<button type="submit"[^>]*disabled=\{([^}]*)\}/)[1]
  assert.ok(!/busy/.test(send), 'Enter must work while Orbit is working: a form whose submit button is disabled ignores it')
  console.log('ORBIT_APPROVAL_WIRING_CHECK success: in plain and strict mode every store adds its reviews to the group the voice session hears, a yes reaches Notion and Google, and the composer accepts an answer while Orbit is working.')
} finally { await server.close() }
