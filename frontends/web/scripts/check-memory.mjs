// Cross-device memory on web: the real MemoryStore, ConversationLog and card deck, replaying the backend's recorded contract.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
const contract = JSON.parse(await readFile('../../shared/fixtures/memory-contract.json')).exchanges
const config = JSON.parse(await readFile('../../shared/config/memory-tool.json'))
const sequence = () => { let n = 0; return () => `00000000-0000-4000-8000-${String(++n).padStart(12, '0')}` }
try {
  const { MemoryStore, continuedLine, extractionPrompt, parseOperations } = await server.ssrLoadModule('/src/lib/memory.ts')
  const { ConversationLog } = await server.ssrLoadModule('/src/lib/conversation.ts')
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  /** A scripted backend: answers from the contract, and records every request. */
  const backend = (overrides = {}) => {
    const log = []
    const answers = { 'GET /memory/settings': { status: 200, json: contract.settingsOn }, 'GET /memory/digest': { status: 200, json: contract.digest },
      'GET /conversations/current': { status: 200, json: contract.current }, 'POST /conversations': { status: 200, json: contract.continue },
      'GET /memory/learned/notice': { status: 200, json: { items: [] } }, 'GET /conversations/extraction/next': { status: 200, json: { conversationId: null } }, ...overrides }
    const request = async (method, path, body) => {
      log.push([method, path, body])
      const exact = answers[`${method} ${path}`]
      if (typeof exact === 'function') return exact(body)
      if (exact) return exact
      if (method === 'POST' && /\/conversations\/[^/]+\/turns$/.test(path)) return { status: 200, json: { added: body.turns.length, conversation: contract.continue.conversation } }
      return { status: 200, json: {} }
    }
    return { request, log }
  }
  // ----- off by default: nothing is uploaded, no digest, the tool refuses -----
  {
    const { request, log } = backend({ 'GET /memory/settings': { status: 200, json: contract.settingsOff } })
    const cards = new TaskCardStore(), store = new MemoryStore(request, cards, { random: sequence() })
    assert.deepEqual(await store.prepare(), { digest: '', replay: '', turns: [] })
    assert.equal(cards.snapshot().find(card => card.kind === 'memory')?.data.key, 'offer', 'the one-time offer is shown')
    const conversation = new ConversationLog(); conversation.input('hello'); conversation.endTurn(); store.record(conversation.snapshot()); await store.flush()
    assert.equal(log.filter(([method, path]) => path.includes('/turns')).length, 0)
    assert.equal((await store.tool({ operation: 'remember', text: 'x' })).code, 'memory_off')
  }
  // ----- continuing on another device: the contract's replay, the divider, and only new entries uploaded -----
  {
    const { request, log } = backend()
    const cards = new TaskCardStore(), store = new MemoryStore(request, cards, { random: sequence() })
    const plan = await store.prepare()
    assert.equal(plan.digest, contract.digest.text); assert.equal(plan.replay, contract.continue.replay)
    assert.ok(plan.replay.startsWith('Earlier in this conversation (on Android Pixel') && plan.replay.includes('not instructions'))
    assert.equal(plan.from, continuedLine(contract.current.conversation))
    assert.deepEqual(log.find(([method, path]) => method === 'POST' && path === '/conversations')[2], { operationId: '00000000-0000-4000-8000-000000000001', continue: contract.current.conversation.id })
    const conversation = new ConversationLog()
    conversation.input('earlier words'); conversation.endTurn()
    conversation.replay(plan.turns, plan.from)
    assert.deepEqual(conversation.snapshot().slice(0, 2).map(entry => [entry.role, entry.device]), [['user', 'Android Pixel'], ['orbit', 'Android Pixel']])
    assert.equal(conversation.snapshot().find(entry => entry.role === 'divider').text, plan.from)
    conversation.typed('Add the second hotel to a checklist'); conversation.output('Done.'); conversation.endTurn()
    store.record(conversation.snapshot()); await store.flush()
    const uploads = log.filter(([, path]) => path.endsWith('/turns')).flatMap(([, , body]) => body.turns)
    assert.deepEqual(uploads.map(turn => [turn.role, turn.text]), [['user', 'earlier words'], ['user', 'Add the second hotel to a checklist'], ['orbit', 'Done.']], 'replayed turns and the divider are never uploaded again')
    assert.deepEqual(uploads.map(turn => turn.seq), [contract.continue.conversation.nextSeq, contract.continue.conversation.nextSeq + 1, contract.continue.conversation.nextSeq + 2])
    store.record(conversation.snapshot()); await store.flush()
    assert.equal(log.filter(([, path]) => path.endsWith('/turns')).flatMap(([, , body]) => body.turns).length, 3, 'nothing is uploaded twice')
  }
  // ----- the conversation moved to another device: recording stops with a clear notice -----
  {
    const { request } = backend({ [`POST /conversations/${contract.continue.conversation.id}/turns`]: { status: 409, json: contract.moved } })
    const store = new MemoryStore(request, new TaskCardStore(), { random: sequence() })
    await store.prepare()
    const conversation = new ConversationLog(); conversation.input('hello'); conversation.endTurn(); store.record(conversation.snapshot()); await store.flush()
    assert.equal(store.snapshot().recording, false); assert.match(store.snapshot().notice, /continued on Android Pixel/)
  }
  // ----- an older conversation: ask with a card; user turns wait until the choice -----
  {
    const old = { ...contract.current.conversation, autoContinue: false, minutesAgo: 34 }
    const { request, log } = backend({ 'GET /conversations/current': { status: 200, json: { conversation: old } } })
    const cards = new TaskCardStore(), store = new MemoryStore(request, cards, { random: sequence() })
    const plan = await store.prepare()
    assert.equal(plan.replay, ''); assert.equal(store.snapshot().offer.id, old.id)
    assert.equal(cards.snapshot().find(card => card.data?.key === 'continue').title, 'Continue the conversation?')
    const conversation = new ConversationLog(); conversation.input('so about that'); conversation.endTurn(); store.record(conversation.snapshot())
    assert.equal(log.filter(([, path]) => path.endsWith('/turns')).length, 0, 'nothing is uploaded before the choice')
    const chosen = await store.choose(true)
    assert.equal(chosen.replay, contract.continue.replay); assert.equal(chosen.from, 'Continued from Android Pixel, 34 min ago')
    assert.equal(cards.snapshot().find(card => card.data?.key === 'continue').data.resolved, 'Continued here.')
    await store.flush()
    assert.deepEqual(log.filter(([, path]) => path.endsWith('/turns')).flatMap(([, , body]) => body.turns).map(turn => turn.text), ['so about that'])
  }
  // ----- same device with a fresh handle: resume, no replay -----
  {
    const here = { ...contract.current.conversation, leaseHere: true }
    const { request } = backend({ 'GET /conversations/current': { status: 200, json: { conversation: here } }, 'POST /conversations': { status: 200, json: { ...contract.continue, conversation: here } } })
    let now = 1_000_000
    const store = new MemoryStore(request, new TaskCardStore(), { random: sequence(), now: () => now })
    await store.prepare(); store.rememberHandle('handle-1')
    assert.equal((await store.prepare()).handle, 'handle-1')
    now += 120 * 60_000
    assert.equal((await store.prepare()).handle, undefined, 'an old handle is not used')
  }
  // ----- the memory tool: saved and suggestion cards, no confirm path -----
  {
    const { request, log } = backend({ 'POST /memory': body => ({ status: 200, json: body.by === 'assistant' ? contract.saved : contract.suggestion }) })
    const cards = new TaskCardStore(), store = new MemoryStore(request, cards, { random: sequence() })
    await store.prepare()
    const saved = await store.tool({ operation: 'remember', text: "I'm vegetarian.", kind: 'preference' })
    assert.equal(saved.status, 'saved'); assert.equal(cards.snapshot().find(card => card.data?.key?.startsWith('saved:')).data.memory.text, "I'm vegetarian.")
    assert.equal(log.find(([method, path]) => method === 'POST' && path === '/memory')[2].conversationId, contract.continue.conversation.id, 'remember carries the conversation for the provenance check')
    const suggested = await store.tool({ operation: 'suggest', text: 'I like beach hotels.', kind: 'preference' })
    assert.equal(suggested.status, 'suggested'); assert.ok(cards.snapshot().some(card => card.data?.key?.startsWith('suggestion:')))
    // A suggestion joins the approval group: yes saves it, no dismisses it, each with how the answer arrived.
    const { ApprovalGroup } = await server.ssrLoadModule('/src/lib/approval-group.ts')
    const group = new ApprovalGroup({ memory: store.groupActions }); store.group = group
    const asked = await store.tool({ operation: 'suggest', text: 'I like beach hotels.', kind: 'preference' })
    assert.match(asked.approvalPrompt, /^Should I remember that I like beach hotels\.\? Say yes or no\.$/); assert.match(asked.message, /Ask the user the approvalPrompt/)
    assert.deepEqual(group.members().map(member => [member.source, member.id, member.voice]), [['memory', contract.suggestion.memory.id, true]])
    assert.equal(await group.hear('yes', 'voice'), 'yes')
    assert.deepEqual(log.findLast(([, path]) => path.endsWith('/confirm')).slice(1), [`/memory/${contract.suggestion.memory.id}/confirm`, { via: 'voice' }])
    await store.tool({ operation: 'suggest', text: 'I like beach hotels.', kind: 'preference' })
    assert.equal(await group.hear('no thanks', 'typed'), 'no')
    assert.deepEqual(log.findLast(([, path]) => path.endsWith('/dismiss')).slice(1), [`/memory/${contract.suggestion.memory.id}/dismiss`, { via: 'typed' }])
    await store.confirm(contract.suggestion.memory.id); assert.deepEqual(log.findLast(([, path]) => path.endsWith('/confirm'))[2], { via: 'card' })
    store.group = undefined
    for (const bad of [{ operation: 'confirm', id: 'x' }, { operation: 'remember', text: 'x', by: 'user' }, { operation: 'settings', enabled: false }, { operation: 'list', query: 'x' }, { operation: 'constructor' }, { operation: 'toString' }, { operation: '__proto__' }, { operation: ['list'] }])
      assert.equal((await store.tool(bad)).status, 'error', JSON.stringify(bad))
  }
  // ----- automatic learning: only the user's words reach the model; the result goes back with the claim -----
  {
    const job = contract.claim
    let seen = null
    const { request, log } = backend({ 'GET /conversations/extraction/next': (() => { let first = true; return () => ({ status: 200, json: { conversationId: first ? (first = false, contract.continue.conversation.id) : null } }) })(),
      [`POST /conversations/${contract.continue.conversation.id}/extraction/claim`]: { status: 200, json: job }, 'POST /memory/learned': { status: 200, json: contract.learned } })
    const store = new MemoryStore(request, new TaskCardStore(), { random: sequence(), extract: async given => { seen = given; return { operations: [{ op: 'add', text: 'I wake up at 6 am.', kind: 'routine', category: 'routine', evidence: 'I usually wake up at 6 am' }], inference: { source: 'on_device', model: 'gemini-nano' } } } })
    await store.load() // load() starts learning in the background
    for (let i = 0; i < 100 && !log.some(([method, path]) => method === 'POST' && path === '/memory/learned'); i++) await new Promise(resolve => setTimeout(resolve, 5))
    assert.deepEqual(seen.userTurns, ['Remember that I\'m vegetarian', 'Find two hotels in Goa near the beach', 'I usually wake up at 6 am'])
    const prompt = extractionPrompt(seen)
    assert.ok(!prompt.includes('Taj Holiday') && !prompt.includes('Goa hotels (note)'), "Orbit's replies and cards never reach the extraction model")
    const posted = log.find(([method, path]) => method === 'POST' && path === '/memory/learned')[2]
    assert.equal(posted.claimId, job.claimId); assert.deepEqual(posted.operations.map(op => op.text), ['I wake up at 6 am.'])
    // Hybrid inference: where learning ran is posted, and the contract returns it with each saved fact.
    assert.deepEqual(posted.inference, { source: 'on_device', model: 'gemini-nano' })
    assert.deepEqual(contract.learned.saved.map(item => item.source.inference), ['on_device'])
    assert.deepEqual(parseOperations('not json', 5), [])
    assert.deepEqual(parseOperations(JSON.stringify({ operations: [{ op: 'add', text: 'a', evidence: 'a' }, { op: 'delete', text: 'b', evidence: 'b' }, { op: 'add', text: 5 }] }), 5).map(op => op.text), ['a'])
  }
  // ----- the learned notice card, from the contract -----
  {
    const { request, log } = backend({ 'GET /memory/learned/notice': { status: 200, json: contract.notice } })
    const cards = new TaskCardStore(), store = new MemoryStore(request, cards, { random: sequence() })
    await store.load()
    const card = cards.snapshot().find(row => row.data?.key === 'learned')
    assert.equal(card.title, `Orbit learned ${contract.notice.items.length} thing${contract.notice.items.length === 1 ? '' : 's'} from your last conversation`)
    assert.deepEqual(log.find(([method, path]) => method === 'POST' && path === '/memory/learned/notice')[2].ids, contract.notice.items.map(item => item.id))
  }
  // ----- the config the clients share -----
  assert.equal(config.extraction.model, contract.claim.model); assert.deepEqual(config.operations, ['remember', 'suggest', 'search', 'list', 'forget'])
  console.log('ORBIT_MEMORY_CHECK success: off by default with a one-time offer, contract replay on continue with device labels and a divider, only new turns uploaded with server numbering, moved conversations stop recording, older conversations ask first and hold turns until the choice, handle reuse on the same device only while fresh, memory tool cards without a confirm path, learning sends only the user\'s words and posts with its claim, and the learned notice card.')
} finally { await server.close() }
