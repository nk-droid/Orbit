import { onAuthStateChanged, type User } from 'firebase/auth'
import { accountAuth } from './account'
import service from '../../../../shared/config/service.json'
import { isBlank, codePointLength, plainMessage } from './text'
import { deviceClock, deviceTimezone, localTimestamp, reminderSchedule, utcTimestamp } from './device-time'
export { deviceTimezone } from './device-time'

export interface Reminder {
  id: string; title: string; dueAt: string; timezone: string
  status: 'pending' | 'completed' | 'cancelled'; revision: number; dueVersion: number
  createdAt: string; updatedAt: string
}
export type ReminderAction = 'create' | 'edit' | 'complete' | 'cancel' | 'snooze' | 'reopen'
export interface ReminderOperation {
  operationId: string; id: string; action: ReminderAction; expectedRevision: number
  title?: string; dueAt?: string; timezone?: string; error?: string; current?: Reminder
}
interface Snapshot { items: Reminder[]; queue: ReminderOperation[]; syncing: boolean; online: boolean; lastSync: string | null; message: string; now: number }
const cacheKey = (uid: string) => `orbit:reminders:v1:${uid}`
const deliveredKey = (uid: string) => `orbit:reminders:delivered:${uid}`
const stores = new Set<ReminderStore>()

// App-scoped cleanup also covers signout in another browser tab, after the
// workspace's React effects have unmounted. Never leave another user's outbox.
onAuthStateChanged(accountAuth, user => {
  try {
    const previous = localStorage.getItem('orbit:reminders:owner')
    if (previous && previous !== user?.uid) {
      localStorage.removeItem(cacheKey(previous)); localStorage.removeItem(deliveredKey(previous))
      for (const store of stores) if (store.uid === previous) store.clear()
    }
    if (user) localStorage.setItem('orbit:reminders:owner', user.uid)
    else localStorage.removeItem('orbit:reminders:owner')
  } catch { /* Individual writes report unavailable storage to the user. */ }
})

export const reminderTime = (item: Reminder) => new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short', timeZone: deviceTimezone() }).format(new Date(item.dueAt)) + ` · ${deviceTimezone()}`
const canonicalReminder = (item: Reminder): Reminder => ({ ...item, dueAt: utcTimestamp(item.dueAt), createdAt: utcTimestamp(item.createdAt), updatedAt: utcTimestamp(item.updatedAt) })
const localReminder = (item: Reminder) => ({ ...item, localDueAt: localTimestamp(item.dueAt), displayTimezone: deviceTimezone(), dueLabel: reminderTime(item) })

export class ReminderStore {
  readonly uid: string
  private user: User
  private listeners = new Set<() => void>()
  private timer: ReturnType<typeof setInterval> | null = null
  private clock: ReturnType<typeof setInterval> | null = null
  private generation = 0
  private syncAgain = false
  private notifications = new Map<string, Notification>()
  private state: Snapshot = { items: [], queue: [], syncing: false, online: false, lastSync: null, message: '', now: Date.now() }
  constructor(user: User) {
    this.user = user; this.uid = user.uid
    try {
      const saved = JSON.parse(localStorage.getItem(cacheKey(this.uid)) || 'null')
      if (saved?.uid === this.uid && Array.isArray(saved.items) && Array.isArray(saved.queue)) this.state = { ...this.state, items: saved.items.map(canonicalReminder), queue: saved.queue }
    } catch { this.state.message = 'Could not read the local reminder cache.' }
  }
  snapshot = () => this.state
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  private emit(patch: Partial<Snapshot>) { this.state = { ...this.state, ...patch }; this.listeners.forEach(listener => listener()) }
  private save(items: Reminder[], queue: ReminderOperation[]) {
    items = items.map(canonicalReminder)
    // Existing operation bodies stay byte-for-byte compatible with committed retry receipts.
    try { localStorage.setItem(cacheKey(this.uid), JSON.stringify({ uid: this.uid, items, queue })) }
    catch { throw new Error('Device storage is unavailable. The change was not saved; free some space and retry.') }
    this.emit({ items, queue })
  }
  start() {
    stores.add(this)
    if (this.timer) return
    void this.sync()
    this.timer = setInterval(() => { void this.sync() }, 20_000)
    this.clock = setInterval(() => { this.emit({ now: Date.now() }); void this.dueAlerts() }, 1000)
    window.addEventListener('online', this.resume)
    window.addEventListener('focus', this.resume)
  }
  stop() {
    this.generation++
    this.syncAgain = false
    if (this.timer) clearInterval(this.timer)
    if (this.clock) clearInterval(this.clock)
    this.timer = this.clock = null
    this.emit({ syncing: false })
    window.removeEventListener('online', this.resume); window.removeEventListener('focus', this.resume)
  }
  private resume = () => { void this.sync() }
  clear() {
    this.stop()
    localStorage.removeItem(cacheKey(this.uid)); localStorage.removeItem(deliveredKey(this.uid))
    this.notifications.forEach(notification => notification.close()); this.notifications.clear()
    this.emit({ items: [], queue: [], online: false, lastSync: null, message: '' })
    stores.delete(this)
  }
  private current() { if (accountAuth.currentUser?.uid !== this.uid) throw new Error('The account changed. Sign in again.') }
  private async request(path: string, body?: object, retry = true): Promise<any> {
    this.current()
    const token = await this.user.getIdToken(!retry)
    const abort = new AbortController(), timeout = setTimeout(() => abort.abort(), 10_000)
    try {
      const response = await fetch(service.web + '/reminders' + path, { method: body ? 'POST' : 'GET',
        headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
        body: body ? JSON.stringify(body) : undefined, signal: abort.signal, cache: 'no-store' })
      if (response.status === 401 && retry) return this.request(path, body, false)
      const result = await response.json()
      if (!response.ok) throw Object.assign(new Error(typeof result.detail === 'string' ? result.detail : result.detail?.message || 'The reminder change was rejected. Review its title and due time.'), { status: response.status, current: result.detail?.current })
      this.current(); return result
    } finally { clearTimeout(timeout) }
  }
  enqueue(action: ReminderAction, fields: { id?: string; revision?: number; title?: string; dueAt?: string; timezone?: string }) {
    this.current()
    const previous = this.state.items.find(item => item.id === fields.id)
    if (action !== 'create' && (!previous || previous.revision !== fields.revision)) throw new Error('This reminder changed. Review its latest version before editing.')
    if (previous && this.state.queue.some(op => op.id === previous.id && op.error)) throw new Error('Resolve this reminder’s sync conflict first.')
    if (fields.title !== undefined && (isBlank(fields.title) || codePointLength(fields.title.trim()) > 200)) throw new Error('Use a title between 1 and 200 characters.')
    if (fields.dueAt !== undefined && (!/T.*(?:Z|[+-]\d\d:\d\d)$/.test(fields.dueAt) || !Number.isFinite(Date.parse(fields.dueAt)))) throw new Error('Choose a complete due date and time, including a timezone offset.')
    if (fields.timezone !== undefined) { try { new Intl.DateTimeFormat(undefined, { timeZone: fields.timezone }) } catch { throw new Error('Use a valid IANA timezone.') } }
    if (action === 'create' && (!fields.title || !fields.dueAt || !fields.timezone)) throw new Error('A reminder needs a title, date, time, and timezone.')
    if (action === 'snooze' && !fields.dueAt) throw new Error('Choose a new due time.')
    const id = action === 'create' ? crypto.randomUUID() : previous!.id
    const op: ReminderOperation = { operationId: crypto.randomUUID(), id, action, expectedRevision: previous?.revision || 0,
      ...(fields.title !== undefined ? { title: fields.title.trim() } : {}), ...(fields.dueAt ? { dueAt: utcTimestamp(fields.dueAt) } : {}), ...(fields.timezone ? { timezone: fields.timezone } : {}) }
    const statuses: Partial<Record<ReminderAction, Reminder['status']>> = { complete: 'completed', cancel: 'cancelled', reopen: 'pending' }
    const now = new Date().toISOString(), status = statuses[action] || previous?.status || 'pending'
    const item: Reminder = { id, title: op.title ?? previous!.title, dueAt: op.dueAt ?? previous!.dueAt, timezone: op.timezone ?? previous!.timezone,
      status, revision: (previous?.revision || 0) + 1,
      dueVersion: (previous?.dueVersion || 1) + (previous && ((op.dueAt && Date.parse(op.dueAt) !== Date.parse(previous.dueAt)) || (status === 'pending' && previous.status !== 'pending')) ? 1 : 0),
      createdAt: previous?.createdAt || now, updatedAt: now }
    this.save([...this.state.items.filter(row => row.id !== id), item], [...this.state.queue, op])
    this.emit({ message: `Saved on this device: ${item.title} — ${reminderTime(item)}. Sync pending.` })
    void this.sync()
    return { item, operationId: op.operationId }
  }
  async sync() {
    if (accountAuth.currentUser?.uid !== this.uid) return
    if (this.state.syncing) { this.syncAgain = true; return }
    this.syncAgain = false
    const generation = this.generation
    this.emit({ syncing: true })
    try {
      for (const operation of [...this.state.queue]) {
        if (operation.error || this.state.queue.some(op => op.id === operation.id && op.error)) continue
        const { error: _error, current: _current, ...body } = operation
        try {
          const result = await this.request('/operations', body)
          if (generation !== this.generation) return
          const queue = this.state.queue.filter(op => op.operationId !== operation.operationId)
          const rows = this.state.items.filter(item => item.id !== result.reminder.id)
          const optimistic = this.state.items.find(item => item.id === result.reminder.id)
          rows.push(queue.some(op => op.id === result.reminder.id) && optimistic ? optimistic : result.reminder)
          this.save(rows, queue)
          this.emit({ message: `Synced: ${result.reminder.title} — ${reminderTime(result.reminder)}` })
        } catch (error: any) {
          if (generation !== this.generation) return
          if (![400, 404, 409, 422].includes(error.status)) throw error
          this.save(this.state.items, this.state.queue.map(op => op.operationId === operation.operationId ? { ...op, error: error.message, current: error.current } : op))
        }
      }
      const remote: Reminder[] = []; let cursor: string | null = ''
      do {
        const result = await this.request(cursor ? `?after=${encodeURIComponent(cursor)}` : '')
        if (generation !== this.generation) return
        remote.push(...result.items); cursor = result.nextCursor
      } while (cursor)
      const pending = new Set(this.state.queue.map(op => op.id))
      this.save([...remote.filter(item => !pending.has(item.id)), ...this.state.items.filter(item => pending.has(item.id))], this.state.queue)
      this.emit({ online: true, lastSync: new Date().toISOString() })
    } catch { if (generation === this.generation) this.emit({ online: false }) }
    finally {
      if (generation === this.generation) {
        this.emit({ syncing: false })
        if (this.syncAgain) void this.sync()
      }
    }
  }
  discard(id: string) {
    const current = this.state.queue.find(op => op.id === id && op.current)?.current
    this.save([...this.state.items.filter(item => item.id !== id), ...(current ? [current] : [])], this.state.queue.filter(op => op.id !== id))
    void this.sync()
  }
  async tool(args: Record<string, unknown>): Promise<object> {
    try {
      this.current()
      if (args.action === 'clock') {
        const clock = deviceClock(), schedule = reminderSchedule(args)
        return { ...clock, ...(schedule.dueAt ? { resolvedTime: { dueAt: schedule.dueAt, localDueAt: localTimestamp(schedule.dueAt), timezone: schedule.timezone } } : {}) }
      }
      if (args.action === 'list') {
        await this.sync()
        const items = this.state.items.filter(item => args.includeHistory === true || item.status === 'pending').sort((a, b) => Date.parse(a.dueAt) - Date.parse(b.dueAt))
        const offset = typeof args.offset === 'number' ? args.offset : 0
        if (!Number.isInteger(offset) || offset < 0) throw new Error('Use a nonnegative integer offset.')
        const complete = this.state.online && !this.state.syncing && !this.state.queue.length
        return { items: items.slice(offset, offset + 50).map(localReminder), hasMore: items.length > offset + 50, nextOffset: items.length > offset + 50 ? offset + 50 : null, source: complete ? 'synced' : 'device cache', complete, pendingChanges: this.state.queue.length, ...deviceClock() }
      }
      if (!['create', 'edit', 'complete', 'cancel', 'snooze', 'reopen'].includes(String(args.action))) throw new Error('Unknown reminder action.')
      const schedule = reminderSchedule(args)
      // Only a new request is checked against the clock; queued operations replay as they were saved.
      if (['create', 'edit', 'snooze'].includes(String(args.action)) && schedule.dueAt && Date.parse(schedule.dueAt) < Date.now() - 60_000) throw new Error('That time has already passed. Ask the user for a time in the future.')
      const { item, operationId } = this.enqueue(args.action as ReminderAction, {
        id: typeof args.id === 'string' ? args.id : undefined, revision: typeof args.revision === 'number' ? args.revision : undefined,
        title: typeof args.title === 'string' ? args.title : undefined, ...schedule,
      })
      // enqueue already starts syncing; wait briefly for that attempt to finish.
      for (let i = 0; i < 100 && this.state.syncing; i++) await new Promise(resolve => setTimeout(resolve, 100))
      const pending = this.state.queue.find(op => op.operationId === operationId)
      return { status: pending?.error ? 'conflict' : pending ? 'queued' : 'synced', reminder: localReminder(this.state.items.find(row => row.id === item.id) || item), deviceTime: deviceClock(),
        alerts: 'Notification' in window ? Notification.permission : 'in-app only', error: pending?.error }
    } catch (error) { return { status: 'error', error: plainMessage(error, 'Reminder action failed.'), deviceTime: deviceClock() } }
  }
  async enableAlerts() {
    if (!('Notification' in window)) throw new Error('This browser supports in-app reminder alerts only.')
    const result = await Notification.requestPermission()
    this.emit({ message: result === 'granted' ? 'Browser alerts enabled while Orbit is open.' : 'Notifications are off. Reminders still appear in the overdue list.' })
  }
  private async dueAlerts() {
    if (!('Notification' in window) || Notification.permission !== 'granted' || accountAuth.currentUser?.uid !== this.uid) return
    const announce = () => {
      if (accountAuth.currentUser?.uid !== this.uid) return
      let delivered: Record<string, number> = {}
      try { delivered = JSON.parse(localStorage.getItem(deliveredKey(this.uid)) || '{}') } catch { return }
      delivered = Object.fromEntries(Object.entries(delivered).filter(([id]) => this.state.items.some(item => item.id === id && item.status === 'pending')))
      for (const item of this.state.items) {
        const key = `${item.id}:${item.dueVersion}`
        if (item.status !== 'pending' || Date.parse(item.dueAt) > Date.now() || delivered[item.id] === item.dueVersion) continue
        try {
          delivered[item.id] = item.dueVersion; localStorage.setItem(deliveredKey(this.uid), JSON.stringify(delivered))
          this.notifications.set(key, new Notification('Orbit reminder', { body: item.title, tag: `orbit:${this.uid}:${key}` }))
        } catch { break }
      }
    }
    if (navigator.locks) await navigator.locks.request(`orbit-reminder-alerts:${this.uid}`, announce)
    else announce()
  }
}
