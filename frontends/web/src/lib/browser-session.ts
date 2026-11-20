import type { User } from 'firebase/auth'
import { accountAuth } from './account'
import service from '../../../../shared/config/service.json'
import settings from '../../../../shared/config/browser-automation.json'
import type { TaskCardStore } from './task-cards'

export interface BrowserAction {
  id: string; sessionId: string; tool: 'click' | 'type' | 'select' | 'press' | 'attach' | 'dialog'; ref: string | null; element: string | null; requestedElement: string; fileName?: string | null
  text: string | null; submit: boolean; values: string[]; key: string | null; url: string; origin: string | null; digest: string; status: string
  decidedBy: string | null; message: string | null; requestedByDevice: string | null; decidedByDevice: string | null; createdAt: number; updatedAt: number; expiresAt: number
}
export interface BrowserSession {
  id: string; status: string; url: string; title: string; origin: string | null; startedAt: number; expiresAt: number; idleExpiresAt: number
  grants: { origin: string; expiresAt: number }[]; log: { at: number; operation: string; summary: string; status: string }[]; error: string | null; screenshot?: string
  /** An open confirm/prompt/leave-page dialog waiting for the user. */
  dialog?: { kind: string; message: string } | null
  /** The user let the assistant see screenshots of this session (card only). */
  modelScreenshots?: boolean; screenshotRequested?: boolean
}
export interface BrowserState { session: BrowserSession | null; actions: BrowserAction[]; notice: string; busy: boolean; error: string }

const MODEL_FIELDS = ['operation', 'url', 'ref', 'element', 'text', 'submit', 'values', 'key', 'tabAction', 'index', 'seconds', 'direction', 'accept'] as const
export const browserOperations = Object.keys(settings.operations)
export const browserLabels = settings.labels as Record<string, string>
const ACTIVE = new Set(['starting', 'ready', 'busy'])

/** Only http(s) pages can be handed to the user's own browser. */
export function safeWebURL(raw: string | null | undefined) {
  try { const url = new URL(raw || ''); return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password ? url.href : null } catch { return null }
}

export function describeAction(action: BrowserAction) {
  const target = action.element || action.requestedElement || 'the page'
  if (action.tool === 'type') return `Type “${action.text ?? ''}” into ${target}${action.submit ? ' and submit' : ''}`
  if (action.tool === 'select') return `Select ${action.values.map(value => `“${value}”`).join(', ')} in ${target}`
  if (action.tool === 'press') return `Press ${action.key}`
  if (action.tool === 'attach') return `Attach your file “${action.fileName ?? action.text ?? ''}” with ${target}`
  if (action.tool === 'dialog') return `The page asks: ${(action.element ?? '').replace(/^\w+ dialog: /, '')}${action.text ? ` · answer “${action.text}”` : ''}`
  return `Click ${target}`
}

export class BrowserSessionStore {
  private state: BrowserState = { session: null, actions: [], notice: settings.cloudNotice, busy: false, error: '' }
  private listeners = new Set<() => void>()
  private timer?: ReturnType<typeof setInterval>
  private ticks = 0
  private generation = 0
  private refreshing = false
  constructor(private user: User, private cards: TaskCardStore) {}
  snapshot = () => this.state
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  private emit(patch: Partial<BrowserState>) { this.state = { ...this.state, ...patch }; this.listeners.forEach(listener => listener()) }
  private current(generation = this.generation) { if (generation !== this.generation || accountAuth.currentUser?.uid !== this.user.uid) throw Error('The Orbit account changed. Start the browser again after signing in.') }
  private async request(path: string, body?: object, retry = true): Promise<any> {
    const generation = this.generation; this.current(generation)
    const token = await this.user.getIdToken(!retry); this.current(generation)
    const abort = new AbortController(), timeout = setTimeout(() => abort.abort(), 60_000)
    try {
      const response = await fetch(service.web + '/browser' + path, { method: body ? 'POST' : 'GET', headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
        body: body ? JSON.stringify(body) : undefined, signal: abort.signal, cache: 'no-store', redirect: 'error' })
      this.current(generation)
      const value = await response.json()
      if (response.status === 401 && retry) return this.request(path, body, false)
      if (!response.ok) throw Error(value.detail?.message || (typeof value.detail === 'string' ? value.detail : 'The Orbit browser request failed. Check the card before retrying.'))
      return value
    } finally { clearTimeout(timeout) }
  }
  start() {
    clearInterval(this.timer)
    this.timer = setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) return
      const session = this.state.session
      if (!session || !ACTIVE.has(session.status)) return
      const active = session.status === 'busy' || this.state.actions.some(row => ['pending_approval', 'executing'].includes(row.status))
      this.ticks += 1
      if (active || this.ticks % Math.max(1, Math.round(settings.pollMs.idle / settings.pollMs.active)) === 0) void this.refresh()
    }, settings.pollMs.active)
  }
  stop() { ++this.generation; clearInterval(this.timer); this.emit({ session: null, actions: [], busy: false, error: '' }) }
  async refresh(show = false) {
    if (this.refreshing) return
    this.refreshing = true; const generation = this.generation
    try {
      const value = await this.request('/sessions/current'); this.current(generation)
      this.emit({ session: value.session?.status === 'none' ? null : value.session, actions: value.actions ?? [], notice: value.notice || settings.cloudNotice, error: '' })
      this.cards.recordBrowserSession(this.state, show)
    } catch (error) { if (show && generation === this.generation) this.emit({ error: error instanceof Error ? error.message : 'Could not load the Orbit browser.' }) }
    finally { this.refreshing = false }
  }
  /** Model-facing tool: prepares and reads only. Approval exists only on the card. */
  async tool(args: Record<string, unknown>): Promise<object> {
    try {
      if (Object.keys(args).some(key => !(MODEL_FIELDS as readonly string[]).includes(key))) throw Error('Unsupported browser field. Approval is only available on the Orbit browser card.')
      if (!browserOperations.includes(String(args.operation))) throw Error('Unsupported browser operation.')
      const body: Record<string, unknown> = { operationId: crypto.randomUUID() }
      for (const key of MODEL_FIELDS) if (args[key] !== undefined && args[key] !== null && args[key] !== '') body[key] = args[key]
      const result = await this.request('/tool', body)
      await this.refresh(true)
      return result
    } catch (error) { return { status: 'error', error: error instanceof Error ? error.message : 'The browser request failed.' } }
  }
  private async perform(task: () => Promise<unknown>) {
    if (this.state.busy) return
    const generation = this.generation; this.emit({ busy: true, error: '' })
    try { await task(); await this.refresh(true) }
    catch (error) { if (generation === this.generation) this.emit({ error: error instanceof Error ? error.message : 'The browser request failed. Check the card before retrying.' }) }
    finally { if (generation === this.generation) this.emit({ busy: false }) }
  }
  approve(action: BrowserAction) { return this.perform(() => this.request(`/actions/${action.id}/approve`, { digest: action.digest })) }
  reject(action: BrowserAction) { return this.perform(() => this.request(`/actions/${action.id}/reject`, {})) }
  grant(origin: string) { const id = this.state.session?.id; return id ? this.perform(() => this.request(`/sessions/${id}/grants`, { origin })) : Promise.resolve() }
  /** Card only: let the assistant see screenshots of this browser session, or stop. */
  allowScreenshots(allow: boolean) { const id = this.state.session?.id; return id ? this.perform(() => this.request(`/sessions/${id}/screenshots`, { allow })) : Promise.resolve() }
  close() { const id = this.state.session?.id; return id ? this.perform(() => this.request(`/sessions/${id}/close`, {})) : Promise.resolve() }
}
