// Buttons and settings by voice or typing: matcher vectors, confirm flow, DOM discovery and the orbit_settings tool.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'HTMLInputElement', 'HTMLDetailsElement', 'Element', 'Node', 'Event', 'getComputedStyle']) globalThis[key] = dom.window[key]
const storage = new Map()
Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, String(value)) } })
const fixture = JSON.parse(await readFile(new URL('../../../shared/fixtures/voice-controls.json', import.meta.url), 'utf8'))
const settingsConfig = JSON.parse(await readFile(new URL('../../../shared/config/settings.json', import.meta.url), 'utf8'))
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
try {
  const { matchControl } = await server.ssrLoadModule('/src/lib/voice-controls.ts')
  const { ControlRouter, discoverControls, mergeControls } = await server.ssrLoadModule('/src/lib/control-router.ts')
  const { OrbitSettings, MODEL_FIELDS } = await server.ssrLoadModule('/src/lib/orbit-settings.ts')
  const { ApprovalGroup } = await server.ssrLoadModule('/src/lib/approval-group.ts')
  // 1. Shared vectors.
  for (const vector of fixture.vectors) {
    const match = matchControl(vector.text, fixture.controls)
    const got = match === null ? null : match.outcome === 'ambiguous' ? { outcome: 'ambiguous', label: match.label }
      : { control: match.control.id, action: match.outcome, ...(match.value ? { value: match.value } : {}) }
    assert.deepEqual(got, vector.expect, `vector ${JSON.stringify(vector.text)}`)
  }
  // 2. Confirm flow: a destructive control runs only on the next own yes.
  for (const flow of fixture.confirmFlow) {
    const ran = [], said = []
    const controls = fixture.controls.map(control => ({ ...control, run: () => { ran.push(control.id) } }))
    const router = new ControlRouter(() => controls, text => said.push(text))
    for (const step of flow.steps) await router.hear(step)
    assert.deepEqual(ran, flow.ran, JSON.stringify(flow.steps))
    assert.match(said[0], /This can't be undone\. Say yes or no\./)
    if (!flow.ran.length) assert.match(said.at(-1), /^Cancelled: /)
  }
  // 3. DOM discovery.
  document.body.innerHTML = `
    <section data-voice-scope="cards">
      <article><h3>Reminder one</h3><button>Done</button><details class="card-menu"><summary role="button">⋯</summary><div role="menu"><button role="menuitem">Snooze 10 min</button></div></details></article>
      <article><h3>Reminder two</h3><button>Done</button></article>
      <article><button>Approve</button><button data-voice="off">Allow clicks on this site for 10 min</button><button disabled>Stop browsing</button><button>Preview</button>
        <div hidden><button>Summarize</button></div><div style="display:none"><button>Hidden thing</button></div>
        <form><input type="password"><button>Keep</button></form></article>
    </section>
    <aside data-voice-scope="panel"><label><span>Learn from conversations</span><input type="checkbox" role="switch" data-voice-setting="memory_learn"></label></aside>
    <button>Outside any scope</button>`
  const found = discoverControls(document, settingsConfig.settings)
  const labels = found.map(item => item.label)
  assert.deepEqual([...labels].sort(), ['Approve', 'Done', 'Done', 'Learn from conversations', 'Preview', 'Snooze 10 min'].sort(), labels.join('|'))
  assert.equal(found.find(item => item.label === 'Learn from conversations').kind, 'toggle')
  const clicks = []
  document.querySelectorAll('button').forEach(button => button.addEventListener('click', () => clicks.push(button.textContent)))
  const said = []
  const router = new ControlRouter(() => mergeControls(discoverControls(document, settingsConfig.settings), []), text => said.push(text))
  await router.hear('snooze 10 min'); assert.deepEqual(clicks, ['Snooze 10 min']); assert.equal(said.at(-1), 'Snooze 10 min.')
  await router.hear('done'); assert.deepEqual(clicks, ['Snooze 10 min'], 'ambiguous presses nothing'); assert.match(said.at(-1), /More than one control is called “Done”/)
  for (const text of ['approve', 'allow clicks on this site for 10 min', 'stop browsing', 'hidden thing', 'summarize', 'keep', 'outside any scope']) assert.equal(await router.hear(text), false, text)
  assert.deepEqual(clicks, ['Snooze 10 min'])
  const toggle = document.querySelector('input[type=checkbox]')
  await router.hear('turn learning off'); assert.equal(toggle.checked, false, 'off when already off stays off')
  await router.hear('turn learning on'); assert.equal(toggle.checked, true)
  await router.hear('turn off learn from conversations'); assert.equal(toggle.checked, false)
  // 4. orbit_settings.
  const memoryState = { available: true, enabled: true, learn: true, loaded: true }, calls = []
  let interruptions = false, panel = null
  const host = { memory: { snapshot: () => memoryState, configure: async patch => { calls.push(['configure', patch]); Object.assign(memoryState, { enabled: patch.enabled ?? memoryState.enabled, learn: patch.learn ?? memoryState.learn }) }, removeAll: async () => { calls.push(['removeAll']) }, forgetAllConversations: async () => {}, forgetConversation: async () => {} },
    interruptions: () => interruptions, setInterruptions: value => { interruptions = value }, openPanel: (name, section) => { panel = [name, section] }, signOut: () => { calls.push(['signOut']) } }
  const settings = new OrbitSettings(() => host)
  const group = new ApprovalGroup({ settings: settings.groupActions }); settings.group = group
  const status = []; settings.onStatus = text => status.push(text)
  assert.deepEqual([...MODEL_FIELDS], settingsConfig.modelFields)
  const listed = (await settings.tool({ operation: 'list' })).settings
  assert.deepEqual(listed.map(item => item.id), settingsConfig.settings.filter(item => item.clients.includes('web')).map(item => item.id))
  assert.deepEqual(listed.find(item => item.id === 'memory_learn'), { id: 'memory_learn', label: 'Learn from conversations', type: 'toggle', value: 'on', available: true, needs: 'none', destructive: false })
  assert.equal(listed.find(item => item.id === 'delete_all_memories').destructive, true)
  assert.deepEqual(await settings.tool({ operation: 'open', panel: 'memory' }), { status: 'opened', panel: 'memory' }); assert.deepEqual(panel, ['settings', 'memory'])
  assert.equal((await settings.tool({ operation: 'open', panel: 'nope' })).status, 'error')
  assert.equal((await settings.tool({ operation: 'prepare', setting: 'memory_learn', value: 'off', approve: true })).status, 'error', 'unknown field refused')
  assert.equal((await settings.tool({ operation: 'apply', setting: 'memory_learn' })).status, 'error', 'unknown operation refused')
  assert.deepEqual(calls, [], 'nothing changed so far')
  const prepared = await settings.tool({ operation: 'prepare', setting: 'memory_learn', value: 'off' })
  assert.equal(prepared.status, 'review_required'); assert.equal(prepared.approvalPrompt, 'Turn off Learn from conversations? Say yes or no.')
  assert.deepEqual(calls, [], 'prepare changes nothing'); assert.equal(memoryState.learn, true)
  assert.equal(await group.hear('yes', 'voice'), 'yes')
  assert.deepEqual(calls, [['configure', { learn: false }]]); assert.equal(memoryState.learn, false); assert.equal(status.at(-1), 'Done: Learn from conversations is off.')
  // learn needs memory on; a toggle needs a value; an action takes none; destructive asks its own wording.
  Object.assign(memoryState, { enabled: false })
  assert.equal((await settings.tool({ operation: 'prepare', setting: 'memory_learn', value: 'on' })).status, 'unavailable')
  Object.assign(memoryState, { enabled: true })
  { const same = await settings.tool({ operation: 'prepare', setting: 'memory_learn', value: 'off' }); assert.equal(same.status, 'unchanged', 'a toggle already off is not reviewed again'); assert.equal(same.message, 'Learn from conversations is already off.') }
  assert.equal((await settings.tool({ operation: 'prepare', setting: 'voice_interruptions' })).status, 'error')
  assert.equal((await settings.tool({ operation: 'prepare', setting: 'sign_out', value: 'on' })).status, 'error')
  assert.equal((await settings.tool({ operation: 'prepare', setting: 'hey_orbit', value: 'on' })).status, 'unavailable')
  assert.equal((await settings.tool({ operation: 'prepare', setting: 'delete_all_memories' })).approvalPrompt, 'Delete all memories? This can\'t be undone. Say yes or no.')
  assert.equal(await group.hear('no', 'voice'), 'no'); assert.equal(calls.some(call => call[0] === 'removeAll'), false, 'no leaves it unchanged')
  await settings.tool({ operation: 'prepare', setting: 'voice_interruptions', value: 'on' })
  assert.equal(await group.hear('yes', 'typed'), 'yes'); assert.equal(interruptions, true)
  // Registered settings answer the user's own words even when not on screen; destructive ones confirm first.
  const direct = new ControlRouter(() => settings.controls(), text => status.push(text))
  await direct.hear('turn off voice interruptions'); assert.equal(interruptions, false)
  await direct.hear('delete my memories'); assert.match(status.at(-1), /This can't be undone/); assert.equal(calls.some(call => call[0] === 'removeAll'), false)
  await direct.hear('yes'); assert.equal(calls.some(call => call[0] === 'removeAll'), true)
  await direct.hear('sign out'); await direct.hear('no'); assert.equal(calls.some(call => call[0] === 'signOut'), false)
  console.log('voice controls checks passed')
} finally { await server.close() }
