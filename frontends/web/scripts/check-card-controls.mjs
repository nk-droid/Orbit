// Renders the real card deck, shelf and undo toast in an isolated DOM and drives the card controls.
import assert from 'node:assert/strict'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'

const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'Element', 'Node', 'KeyboardEvent']) globalThis[key] = dom.window[key]
globalThis.requestAnimationFrame = callback => setTimeout(() => callback(Date.now()), 0); globalThis.cancelAnimationFrame = id => clearTimeout(id)
globalThis.CSS ??= { escape: value => String(value).replace(/["\\]/g, '\\$&') }
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
const root = createRoot(document.getElementById('root'))
const button = label => [...document.querySelectorAll('button')].find(node => node.getAttribute('aria-label') === label || node.textContent === label)
const tick = () => new Promise(resolve => setTimeout(resolve, 5))
try {
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const { default: TaskCards, TaskCardShelf, CardUndo } = await server.ssrLoadModule('/src/app/TaskCards.tsx')
  const store = new TaskCardStore()
  const reminders = { snapshot: () => ({ items: [], queue: [], online: true, syncing: false }) }
  const render = () => act(async () => root.render(createElement('div', null,
    createElement(TaskCards, { cards: store.snapshot().filter(card => !card.minimized), store, reminders, stopVoice: () => {} }),
    createElement(CardUndo, { store }), createElement(TaskCardShelf, { cards: store.snapshot(), store }))))
  await act(async () => {
    store.present({ kind: 'note', title: 'Plan', body: 'Body' })
    store.present({ kind: 'checklist', title: 'Steps', body: 'Body', items: ['One'] })
    store.recordWorkspace({ action: { id: 'w1', digest: 'd'.repeat(64), status: 'pending', readOnly: false } })
  })
  await render()
  assert.equal(document.querySelectorAll('article.task-card').length, 3)
  assert.ok(document.querySelector('[data-card-id="workspace:w1"] .card-attention'), 'A card that needs the user says so')

  // Maximize shows one card, says how many others there are, and Esc restores focus to its Maximize control.
  await act(async () => button('Maximize Plan').click()); await render()
  assert.equal(document.querySelectorAll('article.task-card').length, 1)
  assert.ok(document.querySelector('article.is-maximized[role=region]'))
  assert.doesNotMatch(document.body.textContent, /more cards?/, 'no “+N more cards” hint line')
  await act(async () => { window.dispatchEvent(new dom.window.KeyboardEvent('keydown', { key: 'Escape' })); await tick() }); await render(); await act(tick)
  assert.equal(store.deckView().maximized, null); assert.equal(document.querySelectorAll('article.task-card').length, 3)
  assert.equal(document.activeElement?.getAttribute('aria-label'), 'Maximize Plan', 'Focus returns to the Maximize control')

  // Minimize to the shelf, which counts cards that need the user; then maximize from the shelf.
  await act(async () => button('Minimize Google task card').click()); await act(async () => button('Minimize Steps card').click()); await render()
  assert.match(document.querySelector('.task-card-shelf').textContent, /In background · 2 · 1 needs you/)
  // Shelf chips only restore: no maximize or close button on a chip (voice-first spec item 1).
  assert.equal(document.querySelectorAll('.task-card-chip').length, 2)
  for (const chip of document.querySelectorAll('.task-card-chip')) assert.equal(chip.querySelectorAll('button').length, 1, 'a chip is one Restore button')
  assert.ok(!button('Maximize Steps') || button('Maximize Steps').closest('.task-card-shelf') === null, 'no Maximize on the shelf')
  assert.ok(![...document.querySelectorAll('.task-card-shelf button')].some(node => /^Close /.test(node.getAttribute('aria-label') || '')), 'no Close on the shelf')
  await act(async () => button('Restore Steps card').click()); await render()
  await act(async () => button('Maximize Steps').click()); await render()
  assert.equal(store.deckView().maximized, store.snapshot().find(card => card.kind === 'checklist').id)
  await act(async () => button('Restore Steps to normal size').click()); await render()

  // Close offers Undo, and Undo brings the card back.
  await act(async () => button('Close Plan card').click()); await render()
  assert.match(document.querySelector('.card-undo').textContent, /Closed ‘Plan’/)
  await act(async () => button('Undo').click()); await render()
  assert.ok(store.snapshot().some(card => card.title === 'Plan'))

  // Close all keeps the pending Google review and reports it.
  await act(async () => { store.closeAll() }); await render()
  assert.deepEqual(store.snapshot().map(card => card.kind), ['workspace'])
  assert.match(document.querySelector('.card-undo').textContent, /Closed 2 cards/)
  await act(async () => button('Undo').click()); await render()
  assert.equal(store.snapshot().length, 3)
  await act(async () => { store.minimizeAll() }); await render(); assert.equal(document.querySelectorAll('article.task-card').length, 0)
  await act(async () => button('Restore all').click()); await render(); assert.equal(document.querySelectorAll('article.task-card').length, 3)
  // Fixed header and footer, scrolling body: the footer is a sibling after the body, only on Maps cards.
  await act(async () => { store.recordGoogle('places', 'Places · Cafe', { kind: 'places', summary: 'Nearby', places: [], sources: [{ title: 'Cafe - Google Maps', url: null }] }) }); await render()
  const shape = article => [...article.children].map(node => node.tagName.toLowerCase() + (node.className ? '.' + String(node.className).split(' ')[0] : ''))
  const maps = document.querySelector('article[aria-label="Places · Cafe"]'), plain = document.querySelector('article[aria-label="Plan"]')
  assert.ok(maps && plain)
  assert.deepEqual(shape(maps), ['header', 'div.task-card-body', 'footer.maps-footer'], 'header, body, footer in order')
  assert.ok(maps.querySelector('.maps-footer') && !maps.querySelector('.task-card-body').contains(maps.querySelector('.maps-footer')), 'footer is outside the scrolling body')
  assert.ok(!maps.querySelector('header').contains(maps.querySelector('.task-card-body')) && maps.querySelector('header').parentElement === maps)
  assert.deepEqual(shape(plain), ['header', 'div.task-card-body'], 'a note card has no footer element')
  assert.equal(document.querySelectorAll('article.task-card footer').length, 1)
  await act(async () => { store.dismiss(maps.dataset.cardId) }); await render()
  // Stage mode (spec: card-layout): positions from the layout model, newest on top, every card a full independent card, press to raise, header drag to move, opened announcement.
  const staged = new TaskCardStore()
  const renderStage = () => act(async () => root.render(createElement(TaskCards, { stage: true, cards: staged.snapshot().filter(card => !card.minimized), store: staged, reminders, stopVoice: () => {} })))
  await act(async () => { staged.setStage(1440, 800); for (let i = 1; i <= 8; i++) staged.present({ kind: 'note', title: `Note ${i}`, body: 'Body' }) })
  await renderStage(); await act(tick)
  const slots = [...document.querySelectorAll('.task-card-slot')]
  assert.equal(slots.length, 8)
  const placed = staged.layoutState().placements
  assert.equal(placed.filter(p => p.level > 0 && !p.hidden && p.rect).length, 4, 'four slots: cards five to eight cascade as full cards over earlier ones, which stay open')
  assert.equal(document.querySelectorAll('.task-card-raise, .is-covered').length, 0, 'no card is reduced to a header strip')
  const newest = slots.find(slot => slot.querySelector('h2')?.textContent === 'Note 8')
  assert.equal(Number(newest.style.zIndex), 8, 'the newest card has the highest z-order')
  assert.equal(newest.style.transform, `translate(${placed.find(p => p.z === 8).rect.x}px, ${placed.find(p => p.z === 8).rect.y}px)`, 'position comes from the layout model')
  assert.match(document.querySelector('.task-card-stage [role=status]').textContent, /opened/, 'new cards are announced')
  assert.equal([...document.querySelectorAll('article')].map(a => a.getAttribute('aria-label'))[0], 'Note 8', 'reading order is newest first')
  const pointer = (type, target, x, y) => { const event = new dom.window.MouseEvent(type, { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y }); Object.defineProperty(event, 'pointerId', { value: 3 }); target.dispatchEvent(event) }
  const slotOf = title => [...document.querySelectorAll('.task-card-slot')].find(slot => slot.querySelector('h2')?.textContent === title)
  const idOf = title => staged.snapshot().find(c => c.title === title).id
  // Pressing an older card's body brings it to the front without moving it.
  const before1 = staged.layoutState().placements.find(p => p.id === idOf('Note 1')).rect
  await act(async () => pointer('pointerdown', slotOf('Note 1').querySelector('.task-card-body'), 10, 10))
  await act(async () => pointer('pointerup', slotOf('Note 1').querySelector('.task-card-body'), 10, 10))
  const raised = staged.layoutState().placements.at(-1)
  assert.equal(raised.id, idOf('Note 1'), 'pressing a card brings it to the front'); assert.deepEqual(raised.rect, before1, 'raising does not move the card')
  assert.equal(Number(slotOf('Note 1').style.zIndex), 8)
  // Dragging the header moves the card; dragging from a header button does not.
  const title2 = slotOf('Note 2').querySelector('header h2'), from = staged.layoutState().placements.find(p => p.id === idOf('Note 2')).rect
  await act(async () => { pointer('pointerdown', title2, 100, 100); pointer('pointermove', title2, 150, 120); pointer('pointermove', title2, 300, 160) })
  assert.ok(slotOf('Note 2').classList.contains('is-dragging'), 'the card follows the pointer while dragging')
  assert.equal(slotOf('Note 2').style.transform, `translate(${from.x + 200}px, ${from.y + 60}px)`)
  await act(async () => pointer('pointerup', title2, 300, 160))
  const dropped = staged.layoutState().placements.find(p => p.id === idOf('Note 2'))
  assert.deepEqual([dropped.rect.x, dropped.rect.y, dropped.moved, dropped.slot, dropped.z], [from.x + 200, from.y + 60, true, -1, 8], 'a dropped card stays where it was put, leaves its slot and is on top')
  assert.equal(slotOf('Note 2').style.transform, `translate(${from.x + 200}px, ${from.y + 60}px)`)
  const close = slotOf('Note 3').querySelector('header button[aria-label^="Close"]'), from3 = staged.layoutState().placements.find(p => p.id === idOf('Note 3')).rect
  await act(async () => { pointer('pointerdown', close, 10, 10); pointer('pointermove', close, 200, 200); pointer('pointerup', close, 200, 200) })
  assert.deepEqual(staged.layoutState().placements.find(p => p.id === idOf('Note 3')).rect, from3, 'a drag that starts on a header button does not move the card')
  // R11: the Upcoming reminders card lists pending reminders only, also after one is completed or cancelled.
  {
    const due = '2031-01-01T10:00:00.000Z'
    const rows = [{ id: 'r-open', title: 'Keep me', revision: 1, status: 'pending', dueAt: due }, { id: 'r-done', title: 'Finished one', revision: 1, status: 'completed', dueAt: due }, { id: 'r-gone', title: 'Cancelled one', revision: 1, status: 'cancelled', dueAt: due }]
    const live = { snapshot: () => ({ items: rows, queue: [], online: true, syncing: false }) }, deck = new TaskCardStore()
    const draw = () => act(async () => root.render(createElement(TaskCards, { cards: deck.snapshot(), store: deck, reminders: live, stopVoice: () => {} })))
    await act(async () => { deck.recordReminder({ action: 'list' }, { items: rows, complete: true, nextOffset: null }, live) }); await draw()
    let text = document.body.textContent
    assert.ok(text.includes('Upcoming reminders') && text.includes('Keep me') && !text.includes('Finished one') && !text.includes('Cancelled one'))
    rows[0] = { ...rows[0], status: 'cancelled', revision: 2 }; await draw()
    text = document.body.textContent
    assert.ok(!text.includes('Keep me') && text.includes('No upcoming reminders.'), 'a reminder cancelled after listing leaves the upcoming card')
    await act(async () => { deck.recordReminder({ action: 'list', includeHistory: true }, { items: rows, complete: true, nextOffset: null }, live) }); await draw()
    text = document.body.textContent
    assert.ok(text.includes('Your reminders') && text.includes('Keep me') && text.includes('Finished one') && text.includes('Cancelled one'), 'the history list keeps every status')
  }
  console.log('ORBIT_CARD_CONTROLS_CHECK success: maximize with count and Esc focus return, shelf with attention count and maximize, close with undo, close all keeping cards that need the user, minimize all and restore all, stage raise on press and header drag passed in the DOM.')
} finally { await act(async () => root.unmount()); await server.close(); dom.window.close() }
