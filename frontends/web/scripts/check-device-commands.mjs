// Device-targeted commands: the real web store and card deck with a scripted transport.
import assert from 'node:assert/strict'
import { createServer } from 'vite'
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
const mac = { id: 'm1', displayName: 'Mac (Studio)', platform: 'macos', online: true }, phone = { id: 'p1', displayName: 'Chrome on phone', platform: 'web', online: true, current: true }
const chart = { type: 'bar', dataKind: 'provided', labels: ['Mon', 'Tue'], series: [{ name: 'Sales', values: [3, 5] }] }
try {
  const { DeviceCommandStore, outcome } = await server.ssrLoadModule('/src/lib/device-commands.ts')
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  // ----- receiving: inbox commands run once and report their outcome -----
  {
    const cards = new TaskCardStore(), log = []
    let inbox = [{ id: 'c1', action: 'show_card', label: 'Show “Sales”', status: 'delivered', sender: phone, target: mac, args: { kind: 'chart', title: 'Sales', body: 'This week', chart } },
      { id: 'c2', action: 'show_card', label: 'Show “Bad”', status: 'delivered', sender: phone, target: mac, args: { kind: 'browser', title: 'Bad' } },
      { id: 'c3', action: 'open_url', label: 'Open https://example.com', status: 'delivered', sender: phone, target: mac, args: { url: 'https://example.com' } }]
    const request = async (method, path, body) => { log.push([method, path, body]); return path === '/device-commands/inbox' ? { status: 200, json: { items: inbox } } : { status: 200, json: {} } }
    const store = new DeviceCommandStore(request, cards, { poll: false })
    await store.poll()
    const shown = cards.snapshot()
    assert.equal(shown.length, 1, 'only the valid chart is shown'); assert.equal(shown[0].kind, 'chart'); assert.equal(shown[0].title, 'Sales'); assert.equal(shown[0].body, 'This week')
    const reports = log.filter(([method]) => method === 'POST').map(([, path, body]) => [path, body.status])
    assert.deepEqual(reports, [['/device-commands/c1/result', 'done'], ['/device-commands/c2/result', 'failed'], ['/device-commands/c3/result', 'failed']])
    assert.match(log.find(([, path]) => path.endsWith('c1/result'))[2].message, /Shown from Chrome on phone/)
    // A lost report means the lease runs out and the command comes back: the outcome is re-sent and the card is not shown twice.
    inbox = inbox.slice(0, 1); log.length = 0
    await store.poll()
    assert.equal(cards.snapshot().length, 1)
    assert.deepEqual(log.filter(([method]) => method === 'POST').map(([, path, body]) => [path, body.status]), [['/device-commands/c1/result', 'done']])
    // After stop, a late poll does nothing.
    store.stop(); inbox = [{ ...inbox[0], id: 'c9' }]; await store.poll()
    assert.equal(cards.snapshot().length, 1)
  }
  // ----- sending: the tool waits briefly for the real outcome and never claims success it hasn't seen -----
  {
    const cards = new TaskCardStore(), sent = []
    const states = ['queued', 'delivered', 'done']
    const request = async (method, path, body) => {
      if (method === 'POST' && path === '/device-commands') { sent.push(body); return { status: 200, json: { command: { id: 'c1', action: body.action, label: 'Show “Sales”', status: 'queued', message: '', sender: phone, target: mac } } } }
      if (path === '/device-commands/c1') return { status: 200, json: { command: { id: 'c1', action: 'show_card', label: 'Show “Sales”', status: states.shift() ?? 'done', message: '', sender: phone, target: mac } } }
      if (path === '/device-commands/devices') return { status: 200, json: { items: [{ ...mac, actions: ['show_card', 'open_url'] }] } }
      return { status: 404, json: {} }
    }
    const store = new DeviceCommandStore(request, cards, { poll: false, waitMs: 500, stepMs: 1, random: () => 'op-1' })
    const result = await store.tool({ operation: 'send', device: 'mac', action: 'show_card', kind: 'chart', title: 'Sales', body: '', chart })
    assert.equal(result.status, 'done'); assert.equal(result.outcome, 'Shown on Mac (Studio).')
    assert.deepEqual(sent, [{ operationId: 'op-1', device: 'mac', action: 'show_card', args: { kind: 'chart', title: 'Sales', body: '', chart } }])
    const note = cards.snapshot().at(-1)
    assert.equal(note.title, 'Sent to Mac (Studio)'); assert.match(note.body, /Shown on Mac \(Studio\)/)
    assert.equal(cards.snapshot().filter(card => card.kind === 'chart').length, 0, 'the chart is not drawn on the sending device')
    assert.equal((await store.tool({ operation: 'devices' })).devices[0].displayName, 'Mac (Studio)')
    assert.equal((await store.tool({ operation: 'send', device: 'mac', action: 'show_card', approve: true })).status, 'error', 'unknown fields are refused')
    assert.equal((await store.tool({ operation: 'approve' })).status, 'error')
    for (const bad of [{ operation: ['devices'] }, { operation: 'send', device: 'mac', action: 'constructor' }, { operation: 'send', device: 'mac', action: 'toString' }, { operation: 'send', device: 'mac', action: ['show_card'] }]) assert.equal((await store.tool(bad)).status, 'error', JSON.stringify(bad))
    assert.equal((await store.tool({ operation: 'send', action: 'show_card', title: 'x' })).error, 'Say which device, for example mac or phone.')
    assert.equal((await store.tool({ operation: 'send', device: '\u200B\u3164 ', action: 'show_card', title: 'x' })).error, 'Say which device, for example mac or phone.', 'invisible-only device names are empty')
    for (const [url, opened] of [['example.com', 'https://example.com'], ['example.com:8080/a?b=https://x.example#c', 'https://example.com:8080/a?b=https://x.example#c'], ['http://example.com', 'http://example.com']]) {
      sent.length = 0; await store.tool({ operation: 'send', device: 'mac', action: 'open_url', url })
      assert.deepEqual(sent.map(body => body.args), [{ url: opened }], `${url} is sent as ${opened}`)
    }
    for (const url of ['javascript:1', 'javascript:alert(1.5)', 'mailto:a@b.example', 'tel:123', 'data:text/html,a.b', 'example', 'user@example.com', '.com', 'example.com:99999', 'https:evil.com', 'https:/evil.com', 'ftp://x.example', 'https://x.example:0', 'https://x.example:70000', 'https://x.example/\u202E', 'https://exa\u200Bmple.com', 'https://x.example/a b', 'https://x.example/' + 'a'.repeat(2048), undefined, 5]) assert.deepEqual(await store.tool({ operation: 'send', device: 'mac', action: 'open_url', url }), { status: 'error', error: 'Use a valid HTTP/HTTPS address.' }, String(url).slice(0, 30))
  }
  // ----- errors from the server reach the assistant with the device names to ask about -----
  {
    const request = async () => ({ status: 409, json: { detail: { code: 'ambiguous_device', message: 'More than one device matches. Ask which one.', devices: [mac, { ...mac, id: 'm2', displayName: 'Mac (Office)' }] } } })
    const result = await new DeviceCommandStore(request, new TaskCardStore(), { poll: false }).tool({ operation: 'send', device: 'mac', action: 'show_card', kind: 'note', title: 'x' })
    assert.deepEqual([result.status, result.code, result.devices], ['error', 'ambiguous_device', ['Mac (Studio)', 'Mac (Office)']])
  }
  // ----- outcome wording for every status -----
  const base = { action: 'show_card', message: '', target: mac }
  assert.equal(outcome({ ...base, status: 'queued', target: { ...mac, online: false } }), 'Mac (Studio) isn’t open right now. It will show this if Orbit opens there within 5 minutes.')
  assert.equal(outcome({ ...base, status: 'needs_tap', action: 'open_url' }), 'Waiting for you to tap Open on Mac (Studio).')
  assert.equal(outcome({ ...base, status: 'done', action: 'open_url' }), 'Opened in Chrome on Mac (Studio).')
  assert.equal(outcome({ ...base, status: 'expired' }), 'Mac (Studio) didn’t pick this up in time. Nothing happened there.')
  assert.equal(outcome({ ...base, status: 'failed', message: 'Chrome is not installed' }), 'Mac (Studio) couldn’t do it: Chrome is not installed')
  assert.equal(outcome({ ...base, status: 'declined' }), 'Dismissed on Mac (Studio).')
  console.log('ORBIT_DEVICE_COMMANDS_CHECK success: inbox commands run once with the real card deck, invalid cards and page opens on a non-Mac fail honestly, lost reports are re-sent without showing twice, sending waits for the real outcome without drawing locally, unknown fields and operations are refused, and outcome wording covers every status.')
} finally { await server.close() }
