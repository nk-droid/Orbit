// Replays the shared card stage layout fixture and checks the geometry properties on random layouts.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
try {
  const { CardLayout, classify } = await server.ssrLoadModule('/src/lib/card-layout.ts')
  const fixture = JSON.parse(await readFile('../../shared/fixtures/card-layout.json'))
  for (const viewport of fixture.viewports) {
    const state = new CardLayout(viewport.w, viewport.h).state()
    assert.deepEqual(JSON.parse(JSON.stringify(state)), viewport.state, `${viewport.w}×${viewport.h}`)
  }
  const apply = (layout, step) => {
    if (step.op === 'add') layout.add(step.id, step.attention ?? false, step.explicit ?? false)
    else if (step.op === 'remove') layout.remove(step.id)
    else if (step.op === 'raise') layout.raise(step.id)
    else if (step.op === 'attention') layout.setAttention(step.id, step.value)
    else if (step.op === 'resize') layout.resize(step.w, step.h)
    else if (step.op === 'maximize') layout.maximize(step.id ?? null)
    return JSON.parse(JSON.stringify(layout.state()))
  }
  for (const sequence of fixture.sequences) {
    const layout = new CardLayout(sequence.w, sequence.h)
    sequence.steps.forEach((step, index) => assert.deepEqual(apply(layout, step), step.state, `${sequence.name} · step ${index + 1}`))
  }
  const intersects = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
  // Seeded random property: cards stay out of the orb zone and inside the stage, the newest card is on top, cards that need the user keep a strip, slots are sticky.
  let seed = 20261119; const random = n => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed % n }
  const sizes = [[1440, 800], [1920, 1000], [1280, 760], [1100, 700], [900, 600], [820, 1030], [700, 900], [390, 720], [844, 350], [1440, 500]]
  for (let run = 0; run < 200; run++) {
    const [w, h] = sizes[random(sizes.length)], layout = new CardLayout(w, h), live = new Map()
    for (let step = 0; step < 30; step++) {
      const ids = [...live.keys()], op = random(10)
      const before = new Map(layout.state().placements.map(p => [p.id, p.slot]))
      if (op < 5 || !ids.length) { const id = `k${random(40)}`; if (!live.has(id)) { const attention = random(5) === 0; layout.add(id, attention); live.set(id, attention) } }
      else if (op < 7) { const id = ids[random(ids.length)]; layout.remove(id); live.delete(id) }
      else if (op === 7) layout.raise(ids[random(ids.length)])
      else if (op === 8) { const [rw, rh] = sizes[random(sizes.length)]; layout.resize(rw, rh) }
      else layout.maximize(random(2) ? ids[random(ids.length)] : null)
      const state = layout.state(), shown = state.placements.filter(p => p.rect)
      for (const p of shown) {
        assert.equal(intersects(p.rect, state.zone), false, `${state.class}: card ${p.id} overlaps the orb zone`)
        assert.ok(p.rect.x >= 0 && p.rect.y >= 0 && p.rect.x + p.rect.w <= layout.w && p.rect.y + p.rect.h <= state.contentHeight, `${state.class}: card ${p.id} outside the stage`)
      }
      if (state.placements.length) {
        const top = state.placements.at(-1); assert.equal(top.z, Math.max(...state.placements.map(p => p.z)), 'z-order follows recency')
        if (state.maximized === null) {
          const peekMax = state.class === 'S' ? 4 : 3
          for (const id of live.keys()) if (live.get(id)) {
            const slotMates = state.placements.filter(p => p.slot === state.placements.find(q => q.id === id).slot)
            const attentionCovered = slotMates.filter(p => p.covered && live.get(p.id)).length
            if (attentionCovered <= peekMax) assert.ok(state.placements.find(p => p.id === id).rect, 'a card that needs the user keeps a visible strip')
          }
        }
      }
      if (op >= 5 && op < 7 && state.class === classify(w, h) && layout.w === w) for (const p of state.placements) if (before.has(p.id) && before.get(p.id) !== p.slot) assert.fail('slots are sticky when unrelated cards close')
    }
  }
  console.log(`ORBIT_CARD_LAYOUT_CHECK success: ${fixture.viewports.length} viewport classes, ${fixture.sequences.length} shared sequences and 200 seeded random layouts passed (no card over the orb, all inside the stage, newest on top, strips for cards that need you, sticky slots).`)
} finally { await server.close() }
