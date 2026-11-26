import type { User } from 'firebase/auth'
import { accountAuth } from './account'
import service from '../../../../shared/config/service.json'
import settings from '../../../../shared/config/browser-automation.json'
import type { TaskCardStore } from './task-cards'
import { webUrl } from './url'
import { LocalChrome } from './local-chrome'
import { plainMessage } from './text'
import type { ApprovalGroup, GroupMember, MemberActions } from './approval-group'
import { reviewFields, reviewPrompt, type Via } from './confirmations'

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
export function safeWebURL(raw: string | null | undefined) { return webUrl(raw) }

export function describeAction(action: BrowserAction) {
  const target = action.element || action.requestedElement || 'the page'
  if (action.tool === 'type') return `Type “${action.text ?? ''}” into ${target}${action.submit ? ' and submit' : ''}`
  if (action.tool === 'select') return `Select ${action.values.map(value => `“${value}”`).join(', ')} in ${target}`
  if (action.tool === 'press') return `Press ${action.key}`
  if (action.tool === 'attach') return `Attach your file “${action.fileName ?? action.text ?? ''}” with ${target}`
  if (action.tool === 'dialog') return `The page asks: ${(action.element ?? '').replace(/^\w+ dialog: /, '')}${action.text ? ` · answer “${action.text}”` : ''}`
  return `Click ${target}`
}

/** A browser action waiting for the user (click, type, select, press, accepting a dialog) as an approval-group member: a spoken or typed yes or no works. */
export function browserMember(action: BrowserAction): GroupMember {
  return { source: 'browser', id: action.id, summary: describeAction(action), targets: action.origin ? [action.origin] : [], voice: true, tap: true, expiresAt: action.expiresAt }
}
/** The permission to show the model screenshots of this session, as a group member. Not the 10-minute same-site grant, which is card-only. */
export const screenshotMemberId = (sessionId: string) => `screenshots:${sessionId}`
export function screenshotMember(session: Pick<BrowserSession, 'id'>): GroupMember {
  return { source: 'browser', id: screenshotMemberId(session.id), summary: 'Let Orbit see the Orbit browser for this session.', targets: [], voice: true, tap: true }
}
export class BrowserSessionStore {
  /** The shared approval group, set by the app. */
  group?: ApprovalGroup
  readonly groupActions: MemberActions = {
    approve: async (member, via) => {
      if (member.id.startsWith('screenshots:')) { await this.request(`/sessions/${member.id.slice('screenshots:'.length)}/screenshots`, { allow: true, via }); await this.refresh(true); return }
      const action = this.state.actions.find(row => row.id === member.id)
      if (!action) throw Error('This browser action is no longer on this device.')
      await this.request(`/actions/${action.id}/approve`, { digest: action.digest, via }); await this.refresh(true)
    },
    reject: async (member, via = 'card') => {
      if (member.id.startsWith('screenshots:')) { await this.request(`/sessions/${member.id.slice('screenshots:'.length)}/screenshots`, { allow: false, via }); await this.refresh(true); return }
      await this.request(`/actions/${member.id}/reject`, { via }); await this.refresh(true)
    },
  }
  private state: BrowserState = { session: null, actions: [], notice: settings.cloudNotice, busy: false, error: '' }
  private listeners = new Set<() => void>()
  private timer?: ReturnType<typeof setInterval>
  private ticks = 0
  private generation = 0
  private refreshing = false
  /** Chrome on this computer through Orbit's server (open_chrome on web); signed in as this store's user. */
  readonly localChrome: LocalChrome
  constructor(private user: User, private cards: TaskCardStore) { this.localChrome = new LocalChrome(user) }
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
      for (const action of this.state.actions) if (action.status !== 'pending_approval') this.group?.settle('browser', action.id, action.status)
      const session = this.state.session
      if (session && (session.modelScreenshots || !session.screenshotRequested)) this.group?.settle('browser', screenshotMemberId(session.id), session.modelScreenshots ? 'done' : 'rejected')
    } catch (error) { if (show && generation === this.generation) this.emit({ error: plainMessage(error, 'Could not load the Orbit browser.') }) }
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
      return this.withReview(result)
    } catch (error) { return { status: 'error', error: plainMessage(error, 'The browser request failed.') } }
  }
  /** A result that waits for the user joins the approval group and tells the model what to ask. */
  private withReview(result: any) {
    const action: BrowserAction | undefined = result?.action
    if (result?.status === 'approval_required' && action && action.status === 'pending_approval') {
      const member = browserMember(action); this.group?.add(member)
      return { ...result, ...reviewFields(reviewPrompt(result.approvalPrompt ?? (action as any).approvalPrompt, 'single', { summary: member.summary })) }
    }
    if (result?.status === 'permission_required' && this.state.session) {
      this.group?.add(screenshotMember(this.state.session))
      return { ...result, ...reviewFields(reviewPrompt(result.approvalPrompt, 'browserScreenshots', {})) }
    }
    return result
  }
  private async perform(task: () => Promise<unknown>) {
    if (this.state.busy) return
    const generation = this.generation; this.emit({ busy: true, error: '' })
    try { await task(); await this.refresh(true) }
    catch (error) { if (generation === this.generation) this.emit({ error: plainMessage(error, 'The browser request failed. Check the card before retrying.') }) }
    finally { if (generation === this.generation) this.emit({ busy: false }) }
  }
  approve(action: BrowserAction, via: Via = 'card') { return this.perform(() => this.request(`/actions/${action.id}/approve`, { digest: action.digest, via })) }
  reject(action: BrowserAction, via: Via = 'card') { return this.perform(() => this.request(`/actions/${action.id}/reject`, { via })) }
  grant(origin: string) { const id = this.state.session?.id; return id ? this.perform(() => this.request(`/sessions/${id}/grants`, { origin })) : Promise.resolve() }
  /** Card only: let the assistant see screenshots of this browser session, or stop. */
  allowScreenshots(allow: boolean, via: Via = 'card') { const id = this.state.session?.id; return id ? this.perform(() => this.request(`/sessions/${id}/screenshots`, { allow, via })) : Promise.resolve() }
  close() { const id = this.state.session?.id; return id ? this.perform(() => this.request(`/sessions/${id}/close`, {})) : Promise.resolve() }
}
