import { chartData, type OrbitChart } from './chart-data'
import definition from '../../../../shared/config/card-tool.json'
import type { WorkspaceAction } from './workspace'
import type { ReminderStore } from './reminders'
import type { BrowserRequest } from './browser-actions'

export interface BrowserCard { request: BrowserRequest; href?: string; fallback?: string; label: string; body: string; submitted?: boolean }

export interface TaskCard {
  id: string; kind: 'chart' | 'note' | 'checklist' | 'reminder' | 'reminder_list' | 'result' | 'google_accounts' | 'workspace' | 'browser'
  title: string; body: string; items: string[]; checked: number[]; reminderIds: string[]
  minimized?: boolean; workspace?: WorkspaceAction; status?: string; nextOffset?: number; includeHistory?: boolean
  chart?: OrbitChart
  browser?: BrowserCard
}
export class TaskCardStore {
  private cards: TaskCard[] = []
  private dismissed = new Set<string>()
  private listeners = new Set<() => void>()
  snapshot = () => this.cards
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  private publish(cards: TaskCard[]) { this.cards = cards.slice(-definition.maxCards); this.listeners.forEach(listener => listener()) }
  private upsert(card: TaskCard) { const old = this.cards.find(row => row.id === card.id); this.publish([...this.cards.filter(row => row.id !== card.id), { ...card, minimized: card.minimized ?? old?.minimized ?? false }]) }
  minimize(id: string) { this.publish(this.cards.map(card => card.id === id ? { ...card, minimized: true } : card)) }
  restore(id: string) { const card = this.cards.find(row => row.id === id); if (card) this.upsert({ ...card, minimized: false }) }
  dismiss(id: string) { this.dismissed.add(id); this.publish(this.cards.filter(card => card.id !== id)) }
  clear() { this.cards.forEach(card => this.dismissed.add(card.id)); this.publish([]) }
  recordBrowser(browser: BrowserCard) { this.upsert({ id: 'browser-request', kind: 'browser', title: 'Chrome', body: '', items: [], checked: [], reminderIds: [], minimized: false, browser }) }
  submittedBrowser() { this.publish(this.cards.map(card => card.browser ? { ...card, browser: { ...card.browser, submitted: true } } : card)) }
  cancelBrowser() { this.publish(this.cards.filter(card => card.kind !== 'browser' || card.browser?.submitted)) }
  toggle(id: string, index: number) {
    this.publish(this.cards.map(card => card.id !== id || card.kind !== 'checklist' || !Number.isInteger(index) || index < 0 || index >= card.items.length ? card : { ...card, checked: card.checked.includes(index) ? card.checked.filter(row => row !== index) : [...card.checked, index] }))
  }
  present(args: Record<string, unknown>): object {
    try {
      if (Object.keys(args).some(key => !['kind', 'title', 'body', 'items', 'chart'].includes(key))) throw Error('Unsupported card field.')
      if (!['note', 'checklist', 'chart'].includes(args.kind as string)) throw Error('Choose a note, checklist, or chart card.')
      function text(value: unknown, max: number) { if (typeof value !== 'string' || !value.trim() || Array.from(value.trim()).length > max) throw Error('Card text is missing or too long.'); return value.trim() }
      const title = text(args.title, 120), body = text(args.body, 1200)
      if (args.items !== undefined && !Array.isArray(args.items)) throw Error('Card items must be a list of text.')
      const items = (args.items as unknown[] | undefined || []).map(item => text(item, 200))
      if (items.length > 12 || (args.kind === 'checklist' && !items.length) || (args.kind !== 'checklist' && items.length)) throw Error('A checklist needs 1-12 items; a note has no checklist items.')
      if (args.kind !== 'chart' && args.chart !== undefined) throw Error('Only chart cards can include chart data.')
      const chart = args.kind === 'chart' ? chartData(args.chart) : undefined
      const id = crypto.randomUUID()
      this.upsert({ id, kind: args.kind as TaskCard['kind'], title, body, items, checked: [], reminderIds: [], chart })
      return { status: 'displayed', cardId: id, localOnly: true, externalActionExecuted: false }
    } catch (error) { return { status: 'error', error: error instanceof Error ? error.message : 'Invalid card.' } }
  }
  recordWorkspace(result: any, explicit = true) {
    if (result?.connections) {
      const id = 'google-accounts'
      if (!explicit && (this.dismissed.has(id) || !this.cards.some(card => card.id === id))) return
      this.dismissed.delete(id)
      if (explicit) this.restore(id)
      this.upsert({ id, kind: 'google_accounts', title: 'Google accounts', body: '', items: [], checked: [], reminderIds: [] }); return
    }
    const row: WorkspaceAction | undefined = result?.action
    if (!row || typeof row.id !== 'string' || typeof row.digest !== 'string') return
    const id = `workspace:${row.id}`
    if (!explicit && this.dismissed.has(id)) return
    this.dismissed.delete(id)
    if (explicit) this.restore(id)
    this.upsert({ id, kind: 'workspace', title: row.readOnly ? 'Google result' : 'Google task', body: '', items: [], checked: [], reminderIds: [], workspace: row })
  }
  recordReminder(args: Record<string, unknown>, result: any, reminders: ReminderStore, explicit = true) {
    if (args.action === 'clock') return
    if (!result || typeof result !== "object") return
    if (explicit) this.restore(result.status === 'error' || result.status === 'conflict' ? 'reminder-error' : args.action === 'list' ? 'reminder-list' : `reminder:${result.reminder?.id}`)
    const base = { items: [], checked: [], reminderIds: [] }
    if (result.status === 'error' || result.status === 'conflict') {
      this.upsert({ ...base, id: 'reminder-error', kind: 'result', title: 'Reminder needs attention', body: String(result.error || 'Review the saved reminder before retrying.'), status: result.status }); return
    }
    const owned = new Set(reminders.snapshot().items.map(item => item.id))
    if (args.action === 'list' && Array.isArray(result.items)) {
      const reminderIds = result.items.map((item: any) => item?.id).filter((id: unknown): id is string => typeof id === 'string' && owned.has(id))
      this.upsert({ ...base, id: 'reminder-list', kind: 'reminder_list', title: args.includeHistory === true ? 'Your reminders' : 'Upcoming reminders',
        body: reminderIds.length ? `${reminderIds.length} reminder(s) on this page` : result.complete ? 'No reminders on this page.' : 'No reminders in this cached page.',
        reminderIds, status: result.complete ? 'synced' : 'cache', includeHistory: args.includeHistory === true,
        nextOffset: Number.isSafeInteger(result.nextOffset) && result.nextOffset >= 0 ? result.nextOffset : undefined })
    } else if (typeof result.reminder?.id === 'string' && owned.has(result.reminder.id)) {
      this.dismiss('reminder-error')
      this.upsert({ ...base, id: `reminder:${result.reminder.id}`, kind: 'reminder', title: 'Reminder', body: '', reminderIds: [result.reminder.id], status: result.status })
    }
  }
}
