// Voice-first card chrome: Settings Connections, Delete menu, reminder overflow menu, short eyebrows, screen panel setup button.
import assert from 'node:assert/strict'
import { createElement, act } from 'react'
import { JSDOM } from 'jsdom'
import { createServer } from 'vite'
const dom = new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>', { url: 'http://orbit.test' })
for (const key of ['window', 'document', 'HTMLElement', 'Element', 'Node', 'KeyboardEvent']) globalThis[key] = dom.window[key]
Object.defineProperty(globalThis, 'navigator', { value: dom.window.navigator, configurable: true })
globalThis.localStorage = dom.window.localStorage
globalThis.requestAnimationFrame = callback => setTimeout(() => callback(Date.now()), 0); globalThis.cancelAnimationFrame = id => clearTimeout(id)
globalThis.CSS ??= { escape: value => String(value).replace(/["\\]/g, '\\$&') }
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const { createRoot } = await import('react-dom/client')
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
const root = createRoot(document.getElementById('root'))
const render = element => act(async () => root.render(element))
const buttons = () => [...document.querySelectorAll('button')]
try {
  // Settings: a Connections section with one plain button per line; each closes Settings then opens its card.
  const { SettingsPanel } = await server.ssrLoadModule('/src/app/SettingsPanel.tsx')
  const opened = []; let closed = 0
  const connections = ['Google accounts', 'Notion workspaces', 'GitHub accounts', 'Saved workflows', 'Orbit browser'].map(label => ({ label, open: () => opened.push(label) }))
  await render(createElement(SettingsPanel, { email: 'a@b.test', onClose: () => { closed++ }, onSetUp: () => {}, interruptions: false, onInterruptions: () => {}, onEnableAlerts: async () => {}, pending: 2, screenOn: true, connections }))
  const sections = [...document.querySelectorAll('h2, h3')].map(node => node.textContent)
  assert.ok(sections.indexOf('Connections') > sections.indexOf('Account') && sections.indexOf('Connections') >= 0, 'Connections comes after Account')
  assert.deepEqual([...document.querySelectorAll('.settings-connections button')].map(node => node.textContent), connections.map(row => row.label))
  await act(async () => document.querySelectorAll('.settings-connections button')[2].click())
  assert.deepEqual(opened, ['GitHub accounts']); assert.equal(closed, 1, 'Settings closes first')
  assert.ok(!buttons().some(node => /^Sync saved changes/.test(node.textContent)), 'no Sync saved changes button')
  assert.ok(!buttons().some(node => node.textContent === 'Stop screen access'), 'Stop screen access is not in Settings')
  // Memory: one Delete… menu with both confirmations.
  const { MemorySettings } = await server.ssrLoadModule('/src/app/MemorySettings.tsx')
  const calls = []
  const state = { loaded: true, available: true, enabled: true, learn: false, items: [] }
  const store = { snapshot: () => state, subscribe: () => () => {}, refresh: async () => {}, removeAll: async () => { calls.push('all') }, forgetAllConversations: async () => { calls.push('history') } }
  await render(createElement(MemorySettings, { store }))
  const names = buttons().map(node => node.textContent)
  assert.ok(!names.includes('Delete all memories…') || document.querySelector('.delete-menu')?.contains(buttons().find(node => node.textContent === 'Delete all memories…')), 'delete actions only inside the menu')
  const del = document.querySelector('.delete-menu'); assert.equal(del.querySelector('summary').textContent, 'Delete…')
  assert.deepEqual([...del.querySelectorAll('[role=menuitem]')].map(node => node.textContent), ['Delete all memories…', 'Delete conversation history…'])
  await act(async () => del.querySelectorAll('[role=menuitem]')[1].click())
  assert.ok(buttons().some(node => node.textContent === 'Delete conversation history'), 'the existing confirmation opens')
  await act(async () => buttons().find(node => node.textContent === 'Delete conversation history').click()); assert.deepEqual(calls, ['history'])
  // Cards: reminder overflow menu, short eyebrows, no list extras.
  const { TaskCardStore } = await server.ssrLoadModule('/src/lib/task-cards.ts')
  const { default: TaskCards } = await server.ssrLoadModule('/src/app/TaskCards.tsx')
  const cards = new TaskCardStore()
  const due = new Date(Date.now() + 3600_000).toISOString()
  const item = { id: 'r1', title: 'Call Sam', dueAt: due, status: 'pending', revision: 1, timezone: 'UTC' }
  const enqueued = []
  const reminders = { snapshot: () => ({ items: [item], queue: [], online: true, syncing: false }), enqueue: (action, body) => enqueued.push([action, body.id]), tool: async () => ({}) }
  await act(async () => { cards.recordReminder({ action: 'list' }, { status: 'ok', items: [item], complete: true }, reminders); cards.present({ kind: 'checklist', title: 'Steps', body: 'b', items: ['One'] }); cards.recordGoogle('places', 'Places', { kind: 'places', summary: 's', places: [], sources: [] }) })
  await render(createElement(TaskCards, { cards: cards.snapshot(), store: cards, reminders, stopVoice: () => {} }))
  for (const eyebrow of document.querySelectorAll('.task-card-eyebrow')) assert.ok(eyebrow.textContent.trim().split(/\s+/).length <= 3, `eyebrow “${eyebrow.textContent}” is at most 3 words`)
  const row = document.querySelector('.task-reminder-row')
  assert.ok(row, 'a reminder row renders')
  assert.ok([...row.querySelectorAll('.task-card-actions > button')].map(node => node.textContent).join() === 'Done', 'Done is the one visible action')
  const menu = row.querySelector('.card-menu'); assert.equal(menu.querySelector('summary').getAttribute('aria-label'), 'More actions for Call Sam')
  assert.deepEqual([...menu.querySelectorAll('[role=menuitem]')].map(node => node.textContent), ['Snooze 10 min', 'Cancel reminder'])
  await act(async () => menu.querySelectorAll('[role=menuitem]')[0].click()); assert.deepEqual(enqueued, [['snooze', 'r1']])
  assert.ok(!document.body.textContent.includes('Next page') && !document.body.textContent.includes('Account snapshot') && !document.body.textContent.includes('Device cache') && !/checked · this session/.test(document.body.textContent))
  const panels = document.querySelectorAll('article.task-card')
  assert.equal(panels.length, 3)
  // Screen panel: one Set up local model button, no separate Setup instructions until a failure.
  const { default: ScreenAwarenessPanel } = await server.ssrLoadModule('/src/app/ScreenAwareness.tsx')
  const base = { phase: 'result', pending: null, ready: false, loading: false, progress: 0, question: '', answer: '', readAloud: false, speechNote: '', sourceReady: false, error: '' }
  const noop = new Proxy({}, { get: () => () => {} })
  await render(createElement(ScreenAwarenessPanel, { store: noop, state: base }))
  assert.equal(buttons().filter(node => node.textContent === 'Set up local model').length, 1)
  assert.ok(!document.body.textContent.includes('Prepare Gemini Nano') && !document.body.textContent.includes('Setup instructions'))
  await render(createElement(ScreenAwarenessPanel, { store: noop, state: { ...base, error: 'Model unavailable' } }))
  assert.ok([...document.querySelectorAll('a')].some(node => node.textContent === 'Setup instructions'), 'instructions appear on failure')
  console.log('ORBIT_VOICE_FIRST_CHECK success: Settings Connections, one Delete menu, reminder overflow menu, three-word eyebrows, no list extras, one Set up local model button passed.')
} finally { await act(async () => root.unmount()); await server.close() }
