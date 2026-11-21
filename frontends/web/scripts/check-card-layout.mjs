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
    else if (step.op === 'move') layout.move(step.id, step.x, step.y)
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
  // Seeded random property: every card is a full, independent card; slotted cards stay out of the orb zone; all stay inside the stage; the newest is on top; cards that need the user are always shown; slots are sticky; a dragged card stays where it was dropped.
  let seed = 20261119; const random = n => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed % n }
  const sizes = [[1440, 800], [1920, 1000], [1280, 760], [1100, 700], [900, 600], [820, 1030], [700, 900], [390, 720], [844, 350], [1440, 500]]
  let drags = 0
  for (let run = 0; run < 200; run++) {
    const [w, h] = sizes[random(sizes.length)], layout = new CardLayout(w, h), live = new Map()
    for (let step = 0; step < 30; step++) {
      const ids = [...live.keys()], op = random(11)
      const before = new Map(layout.state().placements.map(p => [p.id, p.slot]))
      let dragged = null
      if (op < 5 || !ids.length) { const id = `k${random(40)}`; if (!live.has(id)) { const attention = random(5) === 0; layout.add(id, attention); live.set(id, attention) } }
      else if (op < 7) { const id = ids[random(ids.length)]; layout.remove(id); live.delete(id) }
      else if (op === 7) layout.raise(ids[random(ids.length)])
      else if (op === 8) { const [rw, rh] = sizes[random(sizes.length)]; layout.resize(rw, rh) }
      else if (op === 9) layout.maximize(random(2) ? ids[random(ids.length)] : null)
      else { dragged = { id: ids[random(ids.length)], x: random(layout.w), y: random(layout.h) }; layout.move(dragged.id, dragged.x, dragged.y); drags++ }
      const state = layout.state(), shown = state.placements.filter(p => p.rect)
      for (const p of shown) {
        if (!p.moved) assert.equal(intersects(p.rect, state.zone), false, `${state.class}: card ${p.id} overlaps the orb zone`)
        assert.ok(p.rect.x >= 0 && p.rect.y >= 0 && p.rect.x + p.rect.w <= layout.w && p.rect.y + p.rect.h <= state.contentHeight, `${state.class}: card ${p.id} outside the stage`)
      }
      if (state.placements.length) {
        const top = state.placements.at(-1); assert.equal(top.z, Math.max(...state.placements.map(p => p.z)), 'z-order follows recency')
        if (state.maximized === null) {
          const tallest = Math.max(...shown.map(p => p.rect.h))
          if (state.class === 'S') assert.ok(shown.every(p => p.rect.h * 2 >= tallest - 1), 'S: a later card is at most half a box shorter, never a strip')
          else assert.equal(new Set(shown.map(p => `${p.rect.w}x${p.rect.h}`)).size, 1, `${state.class}: every card is a full card of the same size, never a strip`)
          assert.equal(shown.length, state.placements.length, 'every card is on the stage')
          for (const p of state.placements) if (!p.moved) assert.ok(p.slot >= 0, 'a card that was not dragged has a slot')
        }
      }
      if (dragged && state.maximized === null) {
        const p = state.placements.find(q => q.id === dragged.id)
        assert.ok(p.moved && p.slot === -1 && p.z === state.placements.length, 'a dragged card leaves its slot and comes to the front')
        assert.deepEqual([p.rect.x, p.rect.y], [Math.min(dragged.x, Math.max(0, layout.w - p.rect.w)), Math.min(dragged.y, Math.max(0, state.contentHeight - p.rect.h))], 'a dragged card stays where it was dropped, inside the stage')
      }
      if (op >= 5 && op < 7 && state.class === classify(w, h) && layout.w === w) for (const p of state.placements) if (before.has(p.id) && before.get(p.id) !== p.slot) assert.fail('slots are sticky when unrelated cards close')
    }
  }
  assert.ok(drags > 100, 'the random run exercised dragging')
  // Slots sit at the far edges of the screen on large windows.
  for (const [w, h] of [[1440, 800], [1024, 700], [844, 350]]) {
    const layout = new CardLayout(w, h); layout.add('r', false); layout.add('l', false)
    const [right, left] = layout.state().placements
    assert.equal(left.rect.x, 24, `${w}×${h}: left card at the left edge`); assert.equal(right.rect.x + right.rect.w, w - 24, `${w}×${h}: right card at the right edge`)
  }
  // Four cards (two per side) fit without overlapping on every large window; the fifth is the first to overlay.
  for (const [w, h] of [[1920, 1000], [1440, 800], [1280, 760], [1024, 700], [900, 600]]) {
    const layout = new CardLayout(w, h); for (let i = 1; i <= 5; i++) layout.add(`q${i}`, false)
    const rects = layout.state().placements.map(p => p.rect), four = rects.slice(0, 4)
    for (let a = 0; a < 4; a++) for (let b = a + 1; b < 4; b++) assert.equal(intersects(four[a], four[b]), false, `${w}×${h}: cards ${a + 1} and ${b + 1} overlap`)
    assert.equal(four.filter(r => r.x + r.w / 2 < w / 2).length, 2, `${w}×${h}: two cards on the left`)
    assert.ok(four.some(r => intersects(r, rects[4])), `${w}×${h}: the fifth card overlays an older card`)
  }
  console.log(`ORBIT_CARD_LAYOUT_CHECK success: ${fixture.viewports.length} viewport classes, ${fixture.sequences.length} shared sequences and 200 seeded random layouts with ${drags} drags passed (independent full cards at the screen edges, none over the orb, all inside the stage, newest on top, sticky slots, dragged cards stay put).`)
} finally { await server.close() }
