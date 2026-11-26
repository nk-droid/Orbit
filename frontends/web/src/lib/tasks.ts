import { onAuthStateChanged, type User } from 'firebase/auth'
import { accountAuth } from './account'
import service from '../../../../shared/config/service.json'
import settings from '../../../../shared/config/task-tool.json'
import { DeviceIdentity, forgetDevice, type Fetcher } from './device'
import { deviceTimezone, reminderSchedule } from './device-time'
import type { TaskCardStore } from './task-cards'
import type { ReminderStore } from './reminders'
import { plainMessage } from './text'
import type { ApprovalGroup, GroupMember, MemberActions } from './approval-group'
import { confirmPrompt, reviewFields, type Via } from './confirmations'
/** Cross-device tasks: checkpoint cache, durable command outbox and poller (spec: cross-device-task-continuation §7). */
export interface DeviceRef { id: string; platform: 'web' | 'android' | 'macos' | 'ios'; displayName: string; online: boolean; current: boolean; removed: boolean }
export interface TaskStep { id: string; position: number; kind: 'checklist' | 'reminder.create'; title: string; consequential: boolean; status: string
  detail?: { dueAt: string; timezone: string; reminderId: string }; result?: { reminderId?: string; reminderRevision?: number; error?: string; code?: string } }
export interface TaskApproval { digest: string; requestedRevision: number; requestedAt: string; expiresAt: string; requestedByDevice: DeviceRef; decision: 'pending' | 'granted' | 'rejected' | 'expired'; decidedAt?: string; decidedByDevice?: DeviceRef; reason?: string }
export interface Task { id: string; kind: 'reminder_plan'; title: string; summary: string; status: string; revision: number; lastEventSeq: number; createdAt: string; updatedAt: string; expiresAt: string | null
  originDevice: DeviceRef; lastActorDevice: DeviceRef; focusDevice: DeviceRef | null; steps: TaskStep[]; approval: TaskApproval | null }
export type CommandType = 'create' | 'revise' | 'submit' | 'approve' | 'reject' | 'set_step' | 'focus' | 'cancel'
export interface TaskCommand { commandId: string; taskId: string; type: CommandType; expectedRevision: number | null; payload: Record<string, unknown>; source: 'assistant' | 'user'; createdAt: string; error?: { code: string; message: string } }
export type Transport = (method: 'GET' | 'POST', path: string, body?: unknown) => Promise<{ status: number; json: any }>
interface Snapshot { tasks: Task[]; outbox: TaskCommand[]; online: boolean; lastConfirmed: string | null; message: string; revoked: boolean; sending: boolean }
interface Saved { uid: string; tasks: Task[]; outbox: TaskCommand[]; lastConfirmed: string | null; notified: string[] }
const cacheKey = (uid: string) => `orbit:tasks:v1:${uid}`
export const statusLabel = (status: string) => (settings.statusLabels as Record<string, string>)[status] ?? status
const FINAL = new Set([400, 403, 404, 409, 422])
const MESSAGES: Record<string, string> = {
  revision_conflict: 'Changed on another device. Review the latest version.', approval_stale: 'The plan changed on another device. Review the latest version, then approve again.',
  invalid_transition: 'That is no longer possible for this task. Review the latest version.', command_reused: 'This change was already used for something else.',
  user_action_required: 'This needs you. Use the buttons on the task card.', step_locked: 'A step that is already done or applied can’t be changed.', not_found: 'This task is no longer available.',
}
const stores = new Set<TaskStore>()
// A different account on this browser must never see the previous account's tasks or outbox (E11).
onAuthStateChanged(accountAuth, user => {
  try {
    const previous = localStorage.getItem('orbit:tasks:owner')
    if (previous && previous !== user?.uid) {
      localStorage.removeItem(cacheKey(previous)); forgetDevice(previous)
      for (const store of stores) if (store.uid === previous) store.clear()
    }
    if (user) localStorage.setItem('orbit:tasks:owner', user.uid); else localStorage.removeItem('orbit:tasks:owner')
  } catch { /* Individual writes report unavailable storage to the user. */ }
})
/** Reads a checkpoint's time in this device's zone, and names the stored zone when it differs. */
export function stepTime(step: TaskStep, zone = deviceTimezone()): string {
  if (!step.detail) return ''
  const text = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short', timeZone: zone }).format(new Date(step.detail.dueAt))
  return `${text} · ${zone}` + (step.detail.timezone !== zone ? ` (set in ${step.detail.timezone})` : '')
}
export const deviceLabel = (ref: DeviceRef) => ref.displayName + (ref.removed ? ' (removed)' : '')
/** The indicator lines every client shows (design §8). The same rules are in shared/fixtures/task-contract.json. */
export function indicators(task: Task) {
  const decided = task.approval && (task.approval.decision === 'granted' || task.approval.decision === 'rejected')
  return {
    label: statusLabel(task.status),
    origin: 'Started on ' + deviceLabel(task.originDevice) + (task.originDevice.current ? ' (this device)' : ''),
    focus: task.focusDevice ? 'Continuing on ' + deviceLabel(task.focusDevice) + (task.focusDevice.online ? ' · online' : '') : null,
    approval: decided ? (task.approval!.decision === 'granted' ? 'Approved on ' : 'Rejected on ') + deviceLabel(task.approval!.decidedByDevice!) : null,
  }
}
const withLock = async (name: string, fn: () => Promise<void>) => {
  if (typeof navigator !== 'undefined' && navigator.locks) await navigator.locks.request(name, { ifAvailable: true }, async lock => { if (lock) await fn() })
  else await fn()
}
export interface TaskOptions { transport?: Transport; fetcher?: Fetcher; storage?: Storage; notify?: (title: string, body: string) => void; poll?: boolean; random?: () => string; backoff?: (attempt: number) => number; deviceName?: string }
/** A plan waiting for approval as an approval-group member: a spoken or typed yes or no works on any device's plan. */
export function taskMember(task: Task): GroupMember {
  const expires = task.approval?.expiresAt ? Date.parse(task.approval.expiresAt) : NaN
  return { source: 'tasks', id: task.id, summary: 'Approve the reminder plan.', targets: [task.title], voice: true, tap: true, ...(Number.isFinite(expires) ? { expiresAt: Math.floor(expires / 1000) } : {}) }
}
export class TaskStore {
  /** The shared approval group, set by the app. */
  group?: ApprovalGroup
  readonly groupActions: MemberActions = {
    approve: async (member, via) => { this.approve(member.id, via) },
    reject: async (member, via = 'card') => { this.reject(member.id, undefined, via) },
  }
  readonly uid: string
  private user: Pick<User, 'uid' | 'getIdToken'>
  private identity: DeviceIdentity
  private transport: Transport
  private storage: Storage
  private listeners = new Set<() => void>()
  private state: Snapshot = { tasks: [], outbox: [], online: false, lastConfirmed: null, message: '', revoked: false, sending: false }
  private notified: string[] = []
  private generation = 0
  private timer: ReturnType<typeof setInterval> | null = null
  private retry: ReturnType<typeof setTimeout> | null = null
  private attempts = 0
  private pumping = false
  private pumpAgain = false
  private started = false
  private refreshing: Promise<void> | null = null
  private surfaced = new Set<string>()
  constructor(user: Pick<User, 'uid' | 'getIdToken'>, private cards?: TaskCardStore, private reminders?: Pick<ReminderStore, 'sync'>, private options: TaskOptions = {}) {
    this.user = user; this.uid = user.uid
    this.storage = options.storage ?? localStorage
    this.identity = new DeviceIdentity(user, options.fetcher, this.storage, options.deviceName)
    this.transport = options.transport ?? this.httpTransport
    this.load()
  }
  snapshot = () => this.state
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  private emit(patch: Partial<Snapshot> = {}) { this.state = { ...this.state, ...patch }; this.listeners.forEach(listener => listener()) }
  task(id: string) { return this.state.tasks.find(task => task.id === id) }
  pending(id: string) { return this.state.outbox.filter(command => command.taskId === id) }
  // ----- storage: every change reloads first, so two tabs share one outbox -----
  private read(): Saved | null {
    try { const saved = JSON.parse(this.storage.getItem(cacheKey(this.uid)) || 'null'); return saved?.uid === this.uid && Array.isArray(saved.tasks) && Array.isArray(saved.outbox) ? saved : null } catch { return null }
  }
  private load() {
    const saved = this.read()
    if (saved) { this.notified = saved.notified ?? []; this.state = { ...this.state, tasks: saved.tasks, outbox: saved.outbox, lastConfirmed: saved.lastConfirmed } }
  }
  private mutate(change: (draft: { tasks: Task[]; outbox: TaskCommand[]; lastConfirmed: string | null }) => void, patch: Partial<Snapshot> = {}) {
    const saved = this.read()
    const draft = { tasks: saved?.tasks ?? this.state.tasks, outbox: saved?.outbox ?? this.state.outbox, lastConfirmed: saved?.lastConfirmed ?? this.state.lastConfirmed }
    change(draft)
    try { this.storage.setItem(cacheKey(this.uid), JSON.stringify({ uid: this.uid, ...draft, notified: this.notified.slice(-100) })) }
    catch { throw new Error('Device storage is unavailable. The change was not saved; free some space and retry.') }
    this.emit({ ...draft, ...patch })
  }
  private onStorage = (event: StorageEvent) => { if (event.key === cacheKey(this.uid)) { this.load(); this.emit() } }
  // ----- lifecycle -----
  start() {
    stores.add(this)
    if (this.started) return
    this.started = true
    if (typeof window !== 'undefined') {
      window.addEventListener('online', this.wake); window.addEventListener('focus', this.wake)
      window.addEventListener('storage', this.onStorage); document.addEventListener('visibilitychange', this.visibility)
    }
    if (this.options.poll !== false) this.timer = setInterval(() => { if (!this.hidden()) void this.refresh() }, settings.pollSeconds.foreground * 1000)
    if (!this.hidden()) void this.refresh()
    void this.pump()
  }
  stop() {
    this.generation++
    this.started = false
    if (this.timer) clearInterval(this.timer)
    if (this.retry) clearTimeout(this.retry)
    this.timer = this.retry = null
    if (typeof window !== 'undefined') {
      window.removeEventListener('online', this.wake); window.removeEventListener('focus', this.wake)
      window.removeEventListener('storage', this.onStorage); document.removeEventListener('visibilitychange', this.visibility)
    }
  }
  private hidden() { return typeof document !== 'undefined' && document.hidden }
  private visibility = () => { if (!this.hidden()) this.wake() }
  private wake = () => { this.attempts = 0; void this.refresh(); void this.pump() }
  /** Account change or sign-out: forget this account's tasks and outbox. */
  clear() {
    this.stop()
    this.storage.removeItem(cacheKey(this.uid)); this.identity.forget()
    this.notified = []
    this.emit({ tasks: [], outbox: [], online: false, lastConfirmed: null, message: '' })
    stores.delete(this)
  }
  /** Revoke this device on the server, then delete the local copy. */
  async signOut() { await this.identity.revokeCurrent(); this.clear() }
  private revoked() {
    this.stop()
    this.storage.removeItem(cacheKey(this.uid)); this.identity.forget()
    this.emit({ tasks: [], outbox: [], online: false, revoked: true, message: 'This device was removed from your account. Sign in again to use tasks here.' })
  }
  /** The same authenticated device transport, for the device-command store. */
  request: Transport = (method, path, body) => this.state.revoked ? Promise.resolve({ status: 403, json: { detail: { code: 'device_revoked', message: 'This device was removed from your account.' } } }) : this.transport(method, path, body)
  // ----- transport -----
  private httpTransport: Transport = async (method, path, body) => {
    for (let pass = 0; pass < 3; pass++) {
      const token = await this.user.getIdToken(pass > 0)
      const credential = await this.identity.ensure()
      const abort = new AbortController(), timeout = setTimeout(() => abort.abort(), 10_000)
      try {
        const response = await (this.options.fetcher ?? fetch)(service.web + path, { method, cache: 'no-store', signal: abort.signal,
          headers: { Authorization: `Bearer ${token}`, 'X-Orbit-Device': credential, ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) }, body: body === undefined ? undefined : JSON.stringify(body) })
        const json = await response.json().catch(() => ({}))
        if (response.status === 401) {
          if (json?.detail?.code === 'device_unregistered') { await this.identity.register(); continue }
          if (pass === 0) continue // one forced Firebase token refresh
        }
        return { status: response.status, json }
      } finally { clearTimeout(timeout) }
    }
    return { status: 401, json: {} }
  }
  // ----- merging checkpoints -----
  /** Keeps the checkpoint with the highest revision, so out-of-order responses can't move a task backwards (E13). */
  merge(tasks: Task[], fromPoll = false) {
    const known = new Map(this.state.tasks.map(task => [task.id, task]))
    const changed: Task[] = []
    for (const task of tasks) {
      const existing = known.get(task.id)
      if (existing && existing.revision > task.revision) continue
      known.set(task.id, task); changed.push(task)
    }
    if (!changed.length) return
    for (const task of changed) if (task.status !== 'awaiting_approval') this.group?.settle('tasks', task.id, task.approval?.decision === 'rejected' || task.status === 'cancelled' ? 'rejected' : 'done')
    const previous = new Map(this.state.tasks.map(task => [task.id, task]))
    this.mutate(draft => { draft.tasks = [...known.values()].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt)) })
    this.show(changed, fromPoll)
    if (changed.some(task => task.steps.some(step => step.status === 'succeeded' && previous.get(task.id)?.steps.find(row => row.id === step.id)?.status !== 'succeeded'))) void this.reminders?.sync()
  }
  /** Projects checkpoints onto cards. A card appears when a task needs the user, and otherwise only updates a card that is already there. */
  private show(tasks: Task[], fromPoll: boolean) {
    for (const task of tasks) {
      const needsMe = task.status === 'awaiting_approval' || task.status === 'needs_attention'
      // A card opens once per task and status in this session. Closing it keeps it closed until the status changes again.
      const key = `${task.id}:${task.status}`
      const entering = needsMe && !this.surfaced.has(key)
      if (entering) this.surfaced.add(key)
      this.cards?.recordTask(task, !fromPoll || entering)
      if (fromPoll && task.status === 'awaiting_approval' && task.approval?.decision === 'pending' && !task.approval.requestedByDevice.current) {
        const key = `${task.id}:${task.approval.requestedAt}`
        if (!this.notified.includes(key)) {
          this.notified.push(key)
          this.mutate(() => {})
          this.notify('Approval needed', task.title)
        }
      }
    }
  }
  private notify(title: string, body: string) {
    if (this.options.notify) { this.options.notify(title, body); return }
    if (typeof Notification !== 'undefined' && Notification.permission === 'granted') { try { new Notification(`Orbit: ${title}`, { body, tag: `orbit:task:${body}` }) } catch { /* Notifications are optional. */ } }
  }
  // ----- polling: every poll returns whole checkpoints, so a missed event can never leave a half-updated copy (requirement 3.4) -----
  async refresh() {
    if (this.state.revoked || this.refreshing) return this.refreshing ?? undefined
    const generation = this.generation
    this.refreshing = (async () => {
      try {
        const reply = await this.transport('GET', '/tasks?state=active')
        if (generation !== this.generation) return
        if (reply.status === 403 && reply.json?.detail?.code === 'device_revoked') { this.revoked(); return }
        if (reply.status !== 200 || !Array.isArray(reply.json?.items)) { this.emit({ online: false }); return }
        const items = reply.json.items as Task[]
        const seen = new Set(items.map(task => task.id))
        const pendingCreate = new Set(this.state.outbox.filter(command => command.type === 'create').map(command => command.taskId))
        this.merge(items, true)
        if (this.state.tasks.some(task => !seen.has(task.id) && !pendingCreate.has(task.id))) this.mutate(draft => { draft.tasks = draft.tasks.filter(task => seen.has(task.id) || pendingCreate.has(task.id)) })
        this.mutate(draft => { draft.lastConfirmed = new Date().toISOString() }, { online: true })
      } catch { if (generation === this.generation) this.emit({ online: false }) }
      finally { this.refreshing = null }
    })()
    await this.refreshing
    if (this.state.outbox.length) void this.pump()
  }
  // ----- commands -----
  enqueue(type: CommandType, taskId: string, payload: Record<string, unknown> = {}, source: 'assistant' | 'user' = 'user', expectedRevision: number | null = null) {
    if (this.state.revoked) throw new Error('This device was removed from your account. Sign in again.')
    if (accountAuth.currentUser && accountAuth.currentUser.uid !== this.uid) throw new Error('The account changed. Sign in again.')
    if (this.pending(taskId).some(command => command.error)) throw new Error('Resolve this task’s unsent change first.')
    const command: TaskCommand = { commandId: (this.options.random ?? (() => crypto.randomUUID()))(), taskId, type, expectedRevision: type === 'create' ? 0 : expectedRevision, payload, source, createdAt: new Date().toISOString() }
    this.mutate(draft => { draft.outbox = [...draft.outbox, command] })
    void this.pump()
    return command
  }
  /** Every command goes through the outbox first, then is sent in order per task. */
  async pump() {
    if (this.pumping) { this.pumpAgain = true; return }
    this.pumping = true
    const generation = this.generation
    try {
      await withLock(`orbit-tasks-send:${this.uid}`, async () => {
        this.emit({ sending: true })
        do {
          this.pumpAgain = false
          this.load()
          const heads = new Map<string, TaskCommand>()
          for (const command of this.state.outbox) if (!heads.has(command.taskId)) heads.set(command.taskId, command)
          for (const command of heads.values()) {
            if (command.error || generation !== this.generation) continue
            const result = await this.sendOne(command)
            if (result === 'retry') { this.scheduleRetry(); return }
            if (result === 'stop') return
            this.pumpAgain = true
          }
        } while (this.pumpAgain && generation === this.generation)
        this.attempts = 0
      })
    } finally { this.pumping = false; this.emit({ sending: false }) }
  }
  private scheduleRetry() {
    if (this.retry) clearTimeout(this.retry)
    const { min, max } = settings.backoffSeconds
    const seconds = this.options.backoff ? this.options.backoff(this.attempts++) : Math.min(max, min * 2 ** this.attempts++)
    this.retry = setTimeout(() => { this.retry = null; void this.pump() }, seconds * 1000)
  }
  private async sendOne(command: TaskCommand): Promise<'sent' | 'final' | 'retry' | 'stop'> {
    let revision = command.expectedRevision
    if (revision === null) {
      const task = this.task(command.taskId)
      if (!task) { this.fail(command, 'not_found', MESSAGES.not_found); return 'final' }
      revision = task.revision
      this.mutate(draft => { draft.outbox = draft.outbox.map(row => row.commandId === command.commandId ? { ...row, expectedRevision: revision } : row) })
    }
    const body = { commandId: command.commandId, taskId: command.taskId, type: command.type, expectedRevision: revision, payload: command.payload, source: command.source }
    let reply
    try { reply = await this.transport('POST', '/tasks/commands', body) } catch { this.emit({ online: false }); return 'retry' }
    const detail = reply.json?.detail, code: string | undefined = typeof detail === 'object' ? detail?.code : undefined
    if (reply.status === 200 && reply.json?.task) {
      this.mutate(draft => { draft.outbox = draft.outbox.filter(row => row.commandId !== command.commandId); draft.lastConfirmed = new Date().toISOString() }, { online: true })
      this.merge([reply.json.task])
      return 'sent'
    }
    if (code === 'device_revoked') { this.revoked(); return 'stop' }
    if (reply.status >= 500 || reply.status === 429 || reply.status === 401 || code === 'task_busy') { this.emit({ online: reply.status < 500 }); return 'retry' }
    if (FINAL.has(reply.status)) {
      if (detail?.current) this.merge([detail.current])
      this.fail(command, code ?? 'invalid_command', (code && MESSAGES[code]) || (typeof detail === 'string' ? detail : detail?.message) || 'The change was rejected. Review the latest version.')
      return 'final'
    }
    return 'retry'
  }
  private fail(command: TaskCommand, code: string, message: string) {
    this.mutate(draft => { draft.outbox = draft.outbox.map(row => row.commandId === command.commandId ? { ...row, error: { code, message } } : row) })
  }
  /** Drops this task's unsent or rejected changes and shows the latest server version. */
  discard(taskId: string) {
    this.mutate(draft => { draft.outbox = draft.outbox.filter(command => command.taskId !== taskId) })
    void this.refresh()
  }
  // ----- the buttons on the task card (source: user) -----
  approve(taskId: string, via: Via = 'card') {
    const task = this.task(taskId)
    if (!task || task.status !== 'awaiting_approval' || !task.approval) throw new Error('This plan is not waiting for approval.')
    // The digest and revision come from the card that is on screen, never from the model.
    return this.enqueue('approve', taskId, { digest: task.approval.digest, via }, 'user', task.revision)
  }
  reject(taskId: string, reason?: string, via: Via = 'card') {
    const task = this.task(taskId)
    if (!task || task.status !== 'awaiting_approval') throw new Error('This plan is not waiting for approval.')
    return this.enqueue('reject', taskId, { ...(reason ? { reason } : {}), via }, 'user', task.revision)
  }
  cancel(taskId: string) { return this.enqueue('cancel', taskId, {}, 'user') }
  continueHere(taskId: string) { return this.enqueue('focus', taskId, {}, 'user') }
  setStep(taskId: string, stepId: string, done: boolean) { return this.enqueue('set_step', taskId, { stepId, done }, 'user') }
  // ----- the assistant's manage_tasks tool -----
  private view(task: Task) {
    return { taskId: task.id, title: task.title, summary: task.summary, status: task.status, statusLabel: statusLabel(task.status), revision: task.revision,
      steps: task.steps.map(step => ({ stepId: step.id, kind: step.kind, title: step.title, status: step.status, ...(step.detail ? { due: stepTime(step) } : {}), ...(step.result?.error ? { error: step.result.error } : {}) })),
      waitingForUser: task.status === 'awaiting_approval' || task.status === 'needs_attention', reminders: task.steps.filter(step => step.status === 'succeeded').length }
  }
  private resolveSteps(value: unknown) {
    if (!Array.isArray(value)) throw new Error('Pass the steps as a list.')
    return value.map(raw => {
      if (!raw || typeof raw !== 'object') throw new Error('Each step must be an object.')
      const item = raw as Record<string, unknown>
      if (Object.keys(item).some(key => !['id', 'kind', 'title', 'dueLocal', 'delayMinutes', 'utcOffset'].includes(key))) throw new Error('Unsupported step field.')
      if (item.kind !== 'checklist' && item.kind !== 'reminder.create') throw new Error('Use kind checklist or reminder.create.')
      const step: Record<string, unknown> = { kind: item.kind, title: item.title, ...(typeof item.id === 'string' ? { id: item.id } : {}) }
      if (item.kind === 'reminder.create') {
        const schedule = reminderSchedule({ dueLocal: item.dueLocal, delayMinutes: item.delayMinutes, utcOffset: item.utcOffset })
        if (!schedule.dueAt) throw new Error('A reminder step needs a date and time or a number of minutes.')
        Object.assign(step, schedule)
      } else if (item.dueLocal !== undefined || item.delayMinutes !== undefined) throw new Error('A checklist step has no due time.')
      return step
    })
  }
  private async settle(command: TaskCommand) {
    for (let i = 0; i < 60 && this.state.outbox.some(row => row.commandId === command.commandId && !row.error); i++) await new Promise(resolve => setTimeout(resolve, 100))
    const row = this.state.outbox.find(item => item.commandId === command.commandId)
    return row
  }
  async tool(args: Record<string, unknown>): Promise<object> {
    try {
      if (Object.keys(args).some(key => !['operation', 'taskId', 'title', 'summary', 'steps'].includes(key)) || !(settings.operations as string[]).includes(String(args.operation))) throw new Error('Unsupported task operation or field.')
      const operation = String(args.operation)
      if (operation === 'list') {
        await this.refresh()
        const active = this.state.tasks.filter(task => !(settings.terminalStatuses as string[]).includes(task.status)).slice(0, settings.limits.listMax)
        return { status: 'ok', untrustedData: true, tasks: active.map(task => this.view(task)), source: this.state.online ? 'synced' : 'device cache' }
      }
      if (operation === 'create') {
        const taskId = crypto.randomUUID()
        const command = this.enqueue('create', taskId, { title: args.title, summary: typeof args.summary === 'string' ? args.summary : '', steps: this.resolveSteps(args.steps) }, 'assistant')
        const left = await this.settle(command)
        const task = this.task(taskId)
        if (left?.error) return { status: 'error', error: left.error.message, untrustedData: true }
        if (task) { this.cards?.recordTask(task, true); return { status: 'created', untrustedData: true, task: this.view(task), next: 'Call submit when the plan is ready, then ask the user to approve it.' } }
        return { status: 'queued', taskId, note: 'Saved on this device and will be created when Orbit is online.' }
      }
      const taskId = typeof args.taskId === 'string' ? args.taskId : ''
      const task = this.task(taskId)
      if (!task) return { status: 'error', error: 'That task is not on this device. Use list for current task IDs.' }
      if (operation === 'get') return { status: 'ok', untrustedData: true, task: this.view(task) }
      const send = operation === 'revise' ? this.enqueue('revise', taskId, { title: args.title ?? task.title, summary: typeof args.summary === 'string' ? args.summary : task.summary, steps: this.resolveSteps(args.steps) }, 'assistant')
        : operation === 'submit' ? this.enqueue('submit', taskId, {}, 'assistant') : this.enqueue('cancel', taskId, {}, 'assistant')
      const left = await this.settle(send)
      if (left?.error) return { status: 'error', error: left.error.message, untrustedData: true, task: this.task(taskId) ? this.view(this.task(taskId)!) : undefined }
      const current = this.task(taskId)
      if (current) this.cards?.recordTask(current, true)
      const waiting = current?.status === 'awaiting_approval' && current.approval?.decision === 'pending'
      if (current && waiting) this.group?.add(taskMember(current))
      return { status: left ? 'queued' : 'ok', untrustedData: true, task: current ? this.view(current) : undefined,
        ...(current && waiting ? reviewFields(confirmPrompt('single', { summary: `Approve the reminder plan “${current.title}”.` })) : {}),
        ...(current?.status === 'awaiting_approval' ? { next: 'Nothing is created until the user says or types yes, or they approve it on the task card on any of their devices.' } : {}), ...(left ? { note: 'Saved on this device and will be sent when Orbit is online.' } : {}) }
    } catch (error) { return { status: 'error', error: plainMessage(error, 'The task action failed.') } }
  }
}
