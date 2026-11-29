import type { NotionAction } from './notion'
import type { GitHubAction } from './github'
import type { GroupView } from './approval-group'
import { chartData, type OrbitChart } from './chart-data'
import definition from '../../../../shared/config/card-tool.json'
import config from '../../../../shared/config/notion-intents.json'
import type { WorkspaceAction } from './workspace'
import type { ReminderStore } from './reminders'
import type { Task } from './tasks'
import type { BrowserRequest } from './browser-actions'
import { CardDeck, needsAttention, type CloseBy } from './card-deck'
import { CardLayout, type LayoutState } from './card-layout'
import { codePointLength, isBlank, plainMessage, truncate } from './text'

export interface BrowserCard { request: BrowserRequest; href?: string; fallback?: string; label: string; body: string; submitted?: boolean }

export interface TaskCard {
  id: string; kind: 'chart' | 'note' | 'checklist' | 'reminder' | 'reminder_list' | 'reminder_draft' | 'result' | 'google_accounts' | 'workspace' | 'browser' | 'browser_session' | 'workflow_draft' | 'workflow_run' | 'workflows' | 'task' | 'places' | 'route' | 'weather' | 'mail_list' | 'mail_thread' | 'chat_messages' | 'memory' | 'notion_accounts' | 'notion_list' | 'notion_page' | 'notion_pages' | 'notion_review' | 'github_accounts' | 'github_list' | 'github_item' | 'github_code' | 'github_review' | 'pending_changes'
  workflowRef?: string; taskRef?: string; data?: Record<string, any>
  title: string; body: string; items: string[]; checked: number[]; reminderIds: string[]
  minimized?: boolean; workspace?: WorkspaceAction; notion?: NotionAction; github?: GitHubAction; status?: string; nextOffset?: number; includeHistory?: boolean
  chart?: OrbitChart
  browser?: BrowserCard
}
/** What the deck UI needs besides the cards: the maximized card, the pending undo and the last notice. */
export interface DeckView { maximized: string | null; undo: { title: string; count: number } | null; notice: string }

const GENERATED = new Set(['note', 'checklist', 'chart'])
const tool = definition.manageCards
export const cardNeedsAttention = (card: TaskCard) => needsAttention(card.kind, card.workspace?.status ?? card.status, card.browser?.submitted === true)
const reasons = tool.reasons as Record<string, string>

export class TaskCardStore {
  private deck = new CardDeck<TaskCard>({
    id: card => card.id, attention: cardNeedsAttention, trusted: card => !GENERATED.has(card.kind),
    minimized: card => card.minimized === true, withMinimized: (card, minimized) => ({ ...card, minimized }),
  })
  private cards: TaskCard[] = []
  private layout = new CardLayout()
  private layoutSnap: LayoutState = this.layout.state()
  private view: DeckView = { maximized: null, undo: null, notice: '' }
  private listeners = new Set<() => void>()
  private undoTimer?: ReturnType<typeof setTimeout>
  /** Opaque per-workspace IDs for the assistant, so it never sees or guesses internal card IDs. */
  private handles = new Map<string, string>()
  snapshot = () => this.cards
  /** Where each visible card sits on the stage (spec: card-layout). Changes only when the deck or the stage size changes. */
  layoutState = () => this.layoutSnap
  deckView = () => this.view
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  /** Keeps the layout model in step with the deck: minimized and closed cards leave the stage, restored cards come back as the newest. */
  private syncLayout() {
    const visible = this.deck.items.filter(card => !card.minimized)
    const ids = new Set(visible.map(card => card.id))
    for (const id of this.layout.ids()) if (!ids.has(id)) this.layout.remove(id)
    for (const card of visible) { if (this.layout.has(card.id)) this.layout.setAttention(card.id, cardNeedsAttention(card)); else this.layout.add(card.id, cardNeedsAttention(card)) }
    this.layout.maximize(this.deck.maximized)
    this.layoutSnap = this.layout.state()
  }
  /** Called by the stage when its size changes. */
  setStage(width: number, height: number) {
    if (width === this.layout.w && height === this.layout.h) return
    this.layout.resize(width, height); this.layoutSnap = this.layout.state(); this.listeners.forEach(listener => listener())
  }
  /** Pressing anywhere on a card brings it to the front (no-op when it already is). */
  raise(id: string) {
    const top = this.layoutSnap.placements.at(-1)
    if (top?.id === id || !this.layout.has(id)) return
    this.layout.raise(id); this.layoutSnap = this.layout.state(); this.listeners.forEach(listener => listener())
  }
  /** The user dropped a card dragged by its header at stage position (x, y): it stays there and comes to the front. */
  move(id: string, x: number, y: number) {
    if (!this.layout.has(id)) return
    this.layout.move(id, x, y); this.layoutSnap = this.layout.state(); this.listeners.forEach(listener => listener())
  }
  private publish(notice = this.view.notice) {
    this.cards = [...this.deck.items]
    this.syncLayout()
    const undo = this.deck.undoEntry
    this.view = { maximized: this.deck.maximized, notice, undo: undo ? { title: undo.entries[0]?.card.title ?? '', count: undo.entries.length } : null }
    this.listeners.forEach(listener => listener())
  }
  private upsert(card: TaskCard, explicit = false) {
    const known = this.deck.items.some(item => item.id === card.id)
    const result = this.deck.add(card, explicit)
    if (known && explicit && this.layout.has(card.id)) this.layout.raise(card.id) // an explicit show brings a visible card forward
    this.publish(this.view.notice)
    return result
  }
  private armUndo() {
    clearTimeout(this.undoTimer)
    if (this.deck.undoEntry) this.undoTimer = setTimeout(() => { this.deck.expireUndo(); this.publish() }, tool.undoSeconds * 1000)
  }
  private explicitGuard(id: string, explicit: boolean) { return !explicit && (this.deck.suppressed.has(id) || !this.cards.some(card => card.id === id)) }

  // ----- user controls (card buttons and menus) -----
  minimize(id: string) { this.deck.minimize(id); this.publish() }
  restore(id: string) { this.deck.restore(id); this.publish() }
  maximize(id: string) { this.deck.maximize(id); this.publish() }
  unmaximize() { this.deck.unmaximize(); this.publish() }
  dismiss(id: string, by: CloseBy = 'user') { const result = this.deck.close(id, by); this.armUndo(); this.publish(''); return result }
  closeAll(by: CloseBy = 'user') { const result = this.deck.closeAll(by); this.armUndo(); this.publish(result.remaining ? `${result.remaining} card${result.remaining === 1 ? '' : 's'} still need${result.remaining === 1 ? 's' : ''} you.` : ''); return result }
  minimizeAll() { this.deck.minimizeAll(); this.publish() }
  restoreAll() { this.deck.restoreAll(); this.publish() }
  undo(by: CloseBy = 'user') { const result = this.deck.undo(by); clearTimeout(this.undoTimer); this.publish(''); return result }
  clearNotice() { this.publish('') }
  /** Account change or sign-out: forget everything. Trusted cards stay suppressed so late background updates can't resurrect them. */
  clear() {
    clearTimeout(this.undoTimer)
    const trusted = this.cards.filter(card => !GENERATED.has(card.kind)).map(card => card.id)
    this.deck.reset(); trusted.forEach(id => this.deck.suppressed.add(id)) // stale background updates must not bring them back
    this.handles.clear(); this.publish('')
  }

  recordBrowser(browser: BrowserCard) { this.upsert({ id: 'browser-request', kind: 'browser', title: 'Chrome', body: '', items: [], checked: [], reminderIds: [], browser }, true) }
  submittedBrowser() { for (const card of this.cards) if (card.browser) this.upsert({ ...card, browser: { ...card.browser, submitted: true } }) }
  cancelBrowser() { for (const card of this.cards) if (card.kind === 'browser' && !card.browser?.submitted) { this.deck.close(card.id, 'user'); this.deck.expireUndo() }
    this.publish()
  }
  toggle(id: string, index: number) {
    const card = this.cards.find(row => row.id === id)
    if (!card || card.kind !== 'checklist' || !Number.isInteger(index) || index < 0 || index >= card.items.length) return
    this.upsert({ ...card, checked: card.checked.includes(index) ? card.checked.filter(row => row !== index) : [...card.checked, index] })
  }
  present(args: Record<string, unknown>): object {
    try {
      if (Object.keys(args).some(key => !['kind', 'title', 'body', 'items', 'chart'].includes(key))) throw Error('Unsupported card field.')
      if (!['note', 'checklist', 'chart'].includes(args.kind as string)) throw Error('Choose a note, checklist, or chart card.')
      function text(value: unknown, max: number) { if (typeof value !== 'string' || isBlank(value) || codePointLength(value.trim()) > max) throw Error('Card text is missing or too long.'); return value.trim() }
      const title = text(args.title, 120), body = text(args.body, 1200)
      if (args.items !== undefined && !Array.isArray(args.items)) throw Error('Card items must be a list of text.')
      const items = (args.items as unknown[] | undefined || []).map(item => text(item, 200))
      if (items.length > 12 || (args.kind === 'checklist' && !items.length) || (args.kind !== 'checklist' && items.length)) throw Error('A checklist needs 1-12 items; a note has no checklist items.')
      if (args.kind !== 'chart' && args.chart !== undefined) throw Error('Only chart cards can include chart data.')
      const chart = args.kind === 'chart' ? chartData(args.chart) : undefined
      const id = crypto.randomUUID()
      if (this.upsert({ id, kind: args.kind as TaskCard['kind'], title, body, items, checked: [], reminderIds: [], chart }).result === 'full') throw Error('The screen has 16 cards, the most it can show. Tell the user how many cards were shown and ask whether to close some; close cards only if the user asks.')
      return { status: 'displayed', cardId: id, localOnly: true, externalActionExecuted: false }
    } catch (error) { return { status: 'error', error: plainMessage(error, 'Invalid card.') } }
  }
  recordWorkspace(result: any, explicit = true) {
    if (result?.connections) {
      const id = 'google-accounts'
      if (this.explicitGuard(id, explicit)) return
      this.upsert({ id, kind: 'google_accounts', title: 'Google accounts', body: '', items: [], checked: [], reminderIds: [] }, explicit); return
    }
    const row: WorkspaceAction | undefined = result?.action
    if (!row || typeof row.id !== 'string' || typeof row.digest !== 'string') return
    const id = `workspace:${row.id}`
    if (!explicit && this.deck.suppressed.has(id)) return
    this.upsert({ id, kind: 'workspace', title: row.readOnly ? 'Google result' : 'Google task', body: '', items: [], checked: [], reminderIds: [], workspace: row }, explicit)
  }
  /** Notion cards, projected only from authenticated /api/notion responses; the model can't create these kinds (spec §9). */
  recordNotion(result: any, explicit = true) {
    if (result?.connections) {
      const id = 'notion-accounts'
      if (this.explicitGuard(id, explicit)) return
      this.upsert({ id, kind: 'notion_accounts', title: 'Notion workspaces', body: '', items: [], checked: [], reminderIds: [] }, explicit); return
    }
    const row: NotionAction | undefined = result?.action
    if (row && typeof row.id === 'string' && typeof row.digest === 'string' && !row.readOnly) {
      const id = `notion:${row.id}`
      if (!explicit && this.deck.suppressed.has(id)) return
      this.upsert({ id, kind: 'notion_review', title: row.tier === 'high' ? 'Notion change · confirm' : 'Notion change', body: '', items: [], checked: [], reminderIds: [], status: row.status, notion: row }, explicit)
      return
    }
    const card = result?.card
    if (explicit && card && (card.kind === 'notion_list' || card.kind === 'notion_page' || card.kind === 'notion_pages')) {
      const title = card.kind === 'notion_pages' ? `${config.labels.pagesTitle} (${Array.isArray(card.items) ? card.items.length : 0})` : card.kind === 'notion_page' ? String(card.title || 'Notion page') : card.intent === 'recent' ? 'Recent Notion pages' : card.intent === 'all_pages' ? config.labels.allPagesTitle : card.intent === 'query_database' ? 'Notion database' : 'Notion search'
      this.upsert({ id: `notion-card:${++this.notionCards}`, kind: card.kind, title: truncate(title, 120), body: '', items: [], checked: [], reminderIds: [], data: { ...card, workspace: row?.workspace } }, true)
    }
  }
  private notionCards = 0
  /** GitHub cards, projected only from authenticated /api/github responses; the model can't create these kinds (spec §9). */
  recordGitHub(result: any, explicit = true) {
    if (result?.connections) {
      const id = 'github-accounts'
      if (this.explicitGuard(id, explicit)) return
      this.upsert({ id, kind: 'github_accounts', title: 'GitHub accounts', body: '', items: [], checked: [], reminderIds: [] }, explicit); return
    }
    const row: GitHubAction | undefined = result?.action
    if (row && typeof row.id === 'string' && typeof row.digest === 'string' && !row.readOnly) {
      const id = `github:${row.id}`
      if (!explicit && this.deck.suppressed.has(id)) return
      this.upsert({ id, kind: 'github_review', title: row.tier === 'high' ? 'GitHub change · confirm' : 'GitHub change', body: '', items: [], checked: [], reminderIds: [], status: row.status, github: row }, explicit)
      return
    }
    const card = result?.card
    if (explicit && card && ['github_list', 'github_item', 'github_code'].includes(card.kind)) {
      const title = card.kind === 'github_list' ? String(card.title || '') || (card.intent === 'inbox' ? 'GitHub · needs your attention' : card.intent === 'search' ? 'GitHub search' : card.intent === 'my_prs' ? 'Your pull requests' : 'Your issues')
        : card.kind === 'github_code' ? String(card.title || 'GitHub file') : `${card.repo || 'GitHub'}${card.number ? ` #${card.number}` : ''}`
      this.upsert({ id: `github-card:${++this.githubCards}`, kind: card.kind, title: truncate(title, 120), body: '', items: [], checked: [], reminderIds: [], data: { ...card, account: row?.account } }, true)
    }
  }
  private githubCards = 0
  /** The Pending changes card for an approval group of two or more (spec: parallel-tools §4.5). Never created by the model. */
  recordGroup(view: GroupView) {
    const id = `group:${view.id}`, known = this.cards.some(card => card.id === id)
    if (view.entries.length < 2 && !known) return
    if (!known && this.deck.suppressed.has(id)) return
    const status = view.entries.some(entry => entry.state === 'pending') ? 'pending' : 'done'
    this.upsert({ id, kind: 'pending_changes', title: 'Pending changes', body: '', items: [], checked: [], reminderIds: [], status, data: view as unknown as Record<string, any> }, !known)
  }
  /** Projected only from authenticated /api/browser state; the model can't create this kind. */
  recordBrowserSession(state: { session: { status: string; title: string } | null; actions: { status: string }[] }, explicit = false) {
    const id = 'browser-session'
    if (this.explicitGuard(id, explicit)) return
    const status = state.actions.some(row => row.status === 'pending_approval') ? 'pending' : state.session?.status || 'closed'
    this.upsert({ id, kind: 'browser_session', title: state.session?.title || 'Orbit browser', body: '', items: [], checked: [], reminderIds: [], status }, explicit)
  }
  /** Projected only from authenticated /api/workflows state; the model can't create these kinds. */
  recordWorkflow(type: 'draft' | 'run' | 'list', ref: string, title: string, status: string, explicit = true) {
    const id = type === 'list' ? 'workflows' : `workflow-${type}:${ref}`
    if (this.explicitGuard(id, explicit)) return
    const kind = type === 'list' ? 'workflows' : type === 'draft' ? 'workflow_draft' : 'workflow_run'
    this.upsert({ id, kind, title: truncate(title, 120), body: '', items: [], checked: [], reminderIds: [], status, workflowRef: ref }, explicit)
  }
  /** Projected only from authenticated /api/tasks checkpoints; the model can't create this kind. */
  recordTask(task: Task, explicit = false) {
    const id = `task:${task.id}`
    if (this.explicitGuard(id, explicit)) return
    this.upsert({ id, kind: 'task', title: truncate(task.title, 120), body: '', items: [], checked: [], reminderIds: [], status: task.status, taskRef: task.id }, explicit)
  }
  /** Typed Google results (Maps, mail, chat). Projected only from authenticated backend responses; the model can't create these kinds. */
  recordGoogle(kind: 'places' | 'route' | 'weather' | 'mail_list' | 'mail_thread' | 'chat_messages', title: string, data: Record<string, unknown>) {
    this.upsert({ id: `google:${kind}:${++this.googleCards}`, kind, title: truncate(title, 120), body: '', items: [], checked: [], reminderIds: [], data }, true)
  }
  private googleCards = 0
  /** Memory cards (saved, suggestion, learned, forgotten, continue, offer). Projected only from authenticated memory responses. */
  /** An offline reminder read by this device's model (hybrid-inference slice 3). Saved only when the user taps Save. */
  recordReminderDraft(draft: Record<string, unknown>) {
    this.upsert({ id: `reminder-draft:${crypto.randomUUID()}`, kind: 'reminder_draft', title: 'Reminder draft', body: '', items: [], checked: [], reminderIds: [], status: 'draft', data: draft }, true)
  }
  settleReminderDraft(id: string, status: 'saved' | 'discarded', reminderId?: string) {
    const card = this.cards.find(item => item.id === id); if (!card) return
    this.upsert({ ...card, status, ...(reminderId ? { reminderIds: [reminderId] } : {}) }, false)
  }
  recordMemory(key: string, title: string, data: Record<string, unknown>) {
    this.upsert({ id: `memory:${key}`, kind: 'memory', title: truncate(title, 120), body: '', items: [], checked: [], reminderIds: [], data: { key, ...data } }, true)
  }
  /** A memory card's buttons were used: show the outcome on the card instead of closing it. */
  dropMemory(key: string, outcome = 'Done.') {
    const card = this.cards.find(row => row.id === `memory:${key}`)
    if (card) this.upsert({ ...card, data: { ...card.data, resolved: outcome } })
  }
  recordReminder(args: Record<string, unknown>, result: any, reminders: ReminderStore, explicit = true) {
    if (args.action === 'clock') return
    if (!result || typeof result !== "object") return
    const base = { items: [], checked: [], reminderIds: [] }
    if (result.status === 'error' || result.status === 'conflict') {
      this.upsert({ ...base, id: 'reminder-error', kind: 'result', title: 'Reminder needs attention', body: String(result.error || 'Review the saved reminder before retrying.'), status: result.status }, explicit); return
    }
    const owned = new Set(reminders.snapshot().items.map(item => item.id))
    if (args.action === 'list' && Array.isArray(result.items)) {
      const reminderIds = result.items.filter((item: any) => args.includeHistory === true || item?.status === 'pending').map((item: any) => item?.id).filter((id: unknown): id is string => typeof id === 'string' && owned.has(id))
      this.upsert({ ...base, id: 'reminder-list', kind: 'reminder_list', title: args.includeHistory === true ? 'Your reminders' : 'Upcoming reminders',
        body: reminderIds.length ? `${reminderIds.length} reminder(s) on this page` : result.complete ? 'No reminders on this page.' : 'No reminders in this cached page.',
        reminderIds, status: result.complete ? 'synced' : 'cache', includeHistory: args.includeHistory === true,
        nextOffset: Number.isSafeInteger(result.nextOffset) && result.nextOffset >= 0 ? result.nextOffset : undefined }, explicit)
    } else if (typeof result.reminder?.id === 'string' && owned.has(result.reminder.id)) {
      if (this.cards.some(card => card.id === 'reminder-error')) { this.deck.close('reminder-error', 'user'); this.deck.expireUndo() }
      this.upsert({ ...base, id: `reminder:${result.reminder.id}`, kind: 'reminder', title: 'Reminder', body: '', reminderIds: [result.reminder.id], status: result.status }, explicit)
    }
  }

  // ----- the assistant's manage_cards tool -----
  private handle(id: string) {
    let value = this.handles.get(id)
    if (!value) { value = 'c' + crypto.randomUUID().replace(/-/g, '').slice(0, 10); this.handles.set(id, value) }
    return value
  }
  private list() {
    return { cards: [...this.cards].reverse().map(card => ({ cardId: this.handle(card.id), kind: card.kind, title: card.title, view: this.view.maximized === card.id ? 'maximized' : card.minimized ? 'minimized' : 'normal', needsAttention: cardNeedsAttention(card) })),
      maximized: this.view.maximized ? this.handle(this.view.maximized) : null, shelfCount: this.cards.filter(card => card.minimized).length }
  }
  manage(args: Record<string, unknown>): object {
    const done = (value: object) => ({ ...value, localOnly: true, externalActionExecuted: false })
    if (Object.keys(args).some(key => !['action', 'cardId', 'item'].includes(key)) || typeof args.action !== 'string' || !tool.actions.includes(args.action)) return done({ status: 'error', error: 'Unsupported card action or field.' })
    const action = args.action
    if (action === 'list') return done({ status: 'ok', ...this.list() })
    if (action === 'unmaximize') { this.unmaximize(); return done({ status: 'ok' }) }
    if (action === 'minimize_all') { this.minimizeAll(); return done({ status: 'ok', ...this.list() }) }
    if (action === 'restore_all') { this.restoreAll(); return done({ status: 'ok', ...this.list() }) }
    if (action === 'close_all') { const result = this.closeAll('model'); return done({ status: 'ok', closed: result.closed, remaining: result.remaining, note: result.remaining ? 'Cards that need the user stay until they handle them.' : undefined }) }
    if (action === 'undo') return done({ status: this.undo('model').result === 'restored' ? 'ok' : 'nothing' })
    const id = [...this.handles].find(([, handle]) => handle === args.cardId)?.[0]
    const card = id ? this.cards.find(row => row.id === id) : undefined
    if (!card) return done({ status: 'not_found', error: 'That card isn’t on screen. Use the current list.', ...this.list() })
    if (action === 'check' || action === 'uncheck') {
      if (card.kind !== 'checklist') return done({ status: 'error', error: 'That card isn’t a checklist.' })
      const number = args.item
      if (typeof number !== 'number' || !Number.isInteger(number) || number < 1 || number > tool.maxItem || number > card.items.length) return done({ status: 'error', error: `Choose an item number from 1 to ${Math.min(tool.maxItem, card.items.length)}.` })
      const index = number - 1, checked = card.checked.includes(index)
      if (checked !== (action === 'check')) this.toggle(card.id, index)
      return done({ status: 'ok', cardId: args.cardId, item: number, checked: action === 'check' })
    }
    if (action === 'close') {
      const result = this.dismiss(card.id, 'model')
      if (result.result === 'needs_user') return done({ status: 'needs_user', error: `This card is waiting for the user (${reasons[card.kind] ?? 'an action'}). Ask them to handle it on the card; closing it wouldn't cancel or complete anything.` })
      return done({ status: 'ok', closed: card.title })
    }
    if (action === 'minimize') this.minimize(card.id)
    else if (action === 'restore') this.restore(card.id)
    else this.maximize(card.id)
    return done({ status: 'ok', cardId: args.cardId, view: action === 'maximize' ? 'maximized' : action === 'minimize' ? 'minimized' : 'normal', needsAttention: cardNeedsAttention(card),
      ...(action === 'minimize' && cardNeedsAttention(card) ? { note: 'It is still waiting for the user on the In background shelf.' } : {}) })
  }
}
