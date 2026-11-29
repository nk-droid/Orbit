import type { User } from 'firebase/auth'
import { accountAuth } from './account'
import service from '../../../../shared/config/service.json'
import notionTool from '../../../../shared/config/notion-tool.json'
import notionIntents from '../../../../shared/config/notion-intents.json'
import notionPolicy from '../../../../shared/config/notion-tools.json'
import type { TaskCardStore } from './task-cards'
import { ApprovalGroup, type GroupMember, type HearResult, type MemberActions } from './approval-group'
import type { Outcomes } from './outcomes'
import { reviewFields, reviewPrompt } from './confirmations'
import { plainMessage } from './text'

/** Notion through Orbit's backend (spec: .kiro/specs/notion-integration). The model can only prepare; approval is a card control. */
export interface NotionConnection { id: string; workspaceId: string; workspaceName: string; userName: string; userType: string; label: string; readOnly: boolean; status: string; revision: number }
export interface NotionTarget { id: string; title: string | null; path?: string[] | string | null; location?: string; url?: string | null; lastEdited?: string | null }
export interface NotionPreview { summary?: string; approvalPrompt?: string; targets?: NotionTarget[]; count?: number; tier?: string; warnings?: string[]; body?: string; properties?: Record<string, unknown>; attendees?: string[] }
export interface NotionAction {
  id: string; connectionId: string; workspace: string; label: string; tool: string; intent: string | null; tier: 'read' | 'write' | 'high'
  arguments: Record<string, unknown>; preview: NotionPreview; digest: string; readOnly: boolean; approvalPrompt?: string | null; approvedVia?: 'card' | 'voice' | 'typed' | null
  status: string; result?: any; createdAt: number; updatedAt: number; expiresAt: number
}
export interface NotionDisclosure { version: string; title: string; text: string; accept: string; accepted: boolean }
export interface NotionStatus { configured: boolean; message: string; connections: NotionConnection[]; disclosure?: NotionDisclosure }

export const MODEL_FIELDS: readonly string[] = notionTool.modelFields
export const OPERATIONS: readonly string[] = notionTool.operations
export const intentNames = Object.keys(notionIntents.intents)
/** Only https links on Notion's own hosts that the backend returned; anything else isn't opened. */
export function safeNotionURL(raw: unknown): string | null {
  if (typeof raw !== 'string' || raw.length > 2000) return null
  try {
    const url = new URL(raw)
    return url.protocol === 'https:' && notionPolicy.allowedHosts.includes(url.hostname) && !url.username && !url.password && (!url.port || url.port === '443') ? url.href : null
  } catch { return null }
}
/** The authorization page lives on the issuer Notion's metadata names; Orbit only opens https links on notion.com hosts. */
export function safeAuthorizationURL(raw: unknown): string | null {
  if (typeof raw !== 'string') return null
  try { const url = new URL(raw); return url.protocol === 'https:' && (url.hostname === 'mcp.notion.com' || url.hostname.endsWith('.notion.com')) && !url.username && !url.password ? url.href : null } catch { return null }
}
/** Refuses anything outside the shared allowlist before a request is made (spec Requirement 7.1). */
export function checkModelArgs(args: Record<string, unknown>): { operation: string; connectionId?: string; intent?: string; params: Record<string, unknown>; toolName?: string; arguments: Record<string, unknown>; taskId?: string } {
  const extra = Object.keys(args).filter(key => !MODEL_FIELDS.includes(key))
  if (extra.length) throw Error(`Unsupported Notion fields: ${extra.join(', ')}. Approval is available only on the review card.`)
  const operation = String(args.operation)
  if (!OPERATIONS.includes(operation)) throw Error('Unsupported Notion operation. Approval is available only on the review card.')
  if (operation === 'intent' && !intentNames.includes(String(args.intent))) throw Error('Unknown Notion intent. Use one of: ' + intentNames.join(', '))
  const json = (value: unknown, name: string, limit: number) => {
    if (value === undefined) return {}
    if (typeof value !== 'string' || value.length > limit) throw Error(`${name} must be a JSON object string.`)
    const parsed = JSON.parse(value)
    if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') throw Error(`${name} must be a JSON object.`)
    return parsed as Record<string, unknown>
  }
  for (const key of ['connectionId', 'toolName', 'taskId', 'intent'] as const) if (args[key] !== undefined && typeof args[key] !== 'string') throw Error(`${key} must be text.`)
  return { operation, connectionId: args.connectionId as string | undefined, intent: args.intent as string | undefined, params: json(args.paramsJson, 'paramsJson', 160000), toolName: args.toolName as string | undefined, arguments: json(args.argumentsJson, 'argumentsJson', 64000), taskId: args.taskId as string | undefined }
}
const active = new Set(['executing'])
/** A Notion review as an approval-group member: a spoken yes or no and a tap both work for every tier. */
export function notionMember(row: NotionAction): GroupMember {
  const targets = (row.preview?.targets ?? []).map(target => target.title).filter((title): title is string => !!title)
  return { source: 'notion', id: row.id, summary: row.preview?.summary || 'Change in Notion.', targets, voice: true, tap: true, expiresAt: row.expiresAt }
}

export class NotionStore {
  private state = { busy: false, error: '', selected: '', authorizationUrl: '', status: null as NotionStatus | null, actions: [] as NotionAction[] }
  private listeners = new Set<() => void>()
  private timer?: ReturnType<typeof setInterval>
  private generation = 0
  private refreshing = false
  private watched = new Set<string>()
  /** Reviews this store returned to the model, by ID, so a group decision sends the digest the card shows. */
  private reviews = new Map<string, NotionAction>()
  /** Card-free decisions for an approval group (spec: parallel-tools §4.5). Errors are thrown so one member fails alone. */
  readonly groupActions: MemberActions = {
    approve: async (member, via) => { const row = this.reviews.get(member.id); if (!row) throw Error('This review is no longer on this device.'); this.receive(await this.request('/actions/' + row.id + '/approve', { digest: row.digest, via })) },
    reject: async (member, via = 'card') => { this.receive(await this.request('/actions/' + member.id + '/cancel', { via })) },
  }
  /** The reviews the assistant prepared in one turn. App shares one group across integrations; alone, Notion keeps its own. */
  group = new ApprovalGroup({ notion: this.groupActions })
  snapshot = () => this.state
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  constructor(private user: User, private cards: TaskCardStore, private fetcher: typeof fetch = (...args) => fetch(...args)) {}
  private emit(value: Partial<typeof this.state>) { this.state = { ...this.state, ...value }; this.listeners.forEach(listener => listener()) }
  /** Late responses after sign-out or an account switch are dropped (generation and owner checks). */
  private current(generation = this.generation) { if (generation !== this.generation || accountAuth.currentUser?.uid !== this.user.uid) throw Error('The Orbit account changed. Open the task again after signing in.') }
  private async request(path: string, body?: object, retry = true): Promise<any> {
    const generation = this.generation; this.current(generation)
    const token = await this.user.getIdToken(!retry); this.current(generation)
    const abort = new AbortController(), timeout = setTimeout(() => abort.abort(), 25_000)
    try {
      const response = await this.fetcher(service.web + '/notion' + path, { method: body ? 'POST' : 'GET', headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) }, body: body ? JSON.stringify(body) : undefined, signal: abort.signal, cache: 'no-store', redirect: 'error' })
      this.current(generation)
      const value = await response.json()
      if (response.status === 401 && retry && !value.detail?.code) return this.request(path, body, false)
      if (!response.ok) { const error = Error(value.detail?.message || 'This Notion task could not be completed. Refresh its status before trying again.'); (error as any).code = value.detail?.code; throw error }
      this.current(generation); return value
    } finally { clearTimeout(timeout) }
  }
  start() { void this.refresh(); this.timer = setInterval(() => { void this.refresh() }, 4000) }
  /** Outcomes are told to the model (outcomes.ts), set by the app. */
  outcomes?: Outcomes
  stop() { ++this.generation; clearInterval(this.timer); this.watched.clear(); this.reviews.clear(); this.group.clear(); this.emit({ authorizationUrl: '' }) }
  select(id: string) { if (this.state.status?.connections.some(row => row.id === id)) this.emit({ selected: id }) }
  /** Status and the pending reviews; `show` puts the accounts card on screen. Reviews are visible on every signed-in device. */
  async refresh(show = false) {
    if (show) this.cards.recordNotion({ connections: this.state.status?.connections ?? [] }, true)
    if (this.refreshing) return
    this.refreshing = true; const generation = this.generation
    try {
      const status: NotionStatus = await this.request('/status'); this.current(generation)
      const live = status.connections.filter(row => row.status === 'connected')
      const selected = live.some(row => row.id === this.state.selected) ? this.state.selected : live.length === 1 ? live[0].id : ''
      this.emit({ status, selected, error: '' })
      if (!status.configured) return
      const pending = await this.request('/actions'); this.current(generation)
      const rows = new Map<string, NotionAction>(pending.actions.map((row: NotionAction) => [row.id, row]))
      for (const id of this.watched) if (!rows.has(id)) { try { rows.set(id, (await this.request('/actions/' + id)).action) } catch { this.watched.delete(id) } }
      this.emit({ actions: [...rows.values()] })
      for (const row of rows.values()) this.receive({ action: row }, false)
    } catch (error) { if (show && generation === this.generation) this.emit({ error: plainMessage(error, 'Could not load Notion workspaces.') }) }
    finally { this.refreshing = false }
  }
  private receive(result: any, explicit = true) {
    const row: NotionAction | undefined = result?.action
    if (row && !row.readOnly && row.status === 'pending' && !this.reviews.has(row.id) && this.outcomes?.asked('notion', row.id)) { this.reviews.set(row.id, row); this.group.add(notionMember(row)) } // asked in this tab before a reload
    if (row) { if (active.has(row.status) || (row.status === 'pending' && this.reviews.has(row.id))) this.watched.add(row.id); else this.watched.delete(row.id) }
    if (row && !row.readOnly) { if (this.reviews.has(row.id)) this.reviews.set(row.id, row); this.group.settle('notion', row.id, row.status); this.outcomes?.update('notion', row.id, row.status, notionMember(row).summary, row.result?.message) } // decided elsewhere (card, another device, expiry)
    this.cards.recordNotion(result, explicit)
    return result
  }
  /** The model's `notion` tool. Unknown fields or operations never reach the network. */
  async tool(args: Record<string, unknown>): Promise<object> {
    try {
      const request = checkModelArgs(args)
      const connectionId = request.connectionId || this.state.selected || undefined
      const value = await this.request('/tool', { operation: request.operation, ...(connectionId ? { connectionId } : {}), ...(request.intent ? { intent: request.intent } : {}),
        params: request.params, ...(request.toolName ? { toolName: request.toolName } : {}), arguments: request.arguments, ...(request.taskId ? { taskId: request.taskId } : {}), operationId: crypto.randomUUID() })
      if (value.connections) { this.emit({ status: value }); value.selectedConnectionId = this.state.selected }
      this.receive(value)
      // The model gets what it needs to talk about the result; tokens and secrets never exist on the client.
      const action: NotionAction | undefined = value.action
      if (action && !action.readOnly) {
        if (action.status === 'pending') { this.reviews.set(action.id, action); this.watched.add(action.id); this.outcomes?.track('notion', action.id); this.group.add(notionMember(action)) }
        return { status: action.status === 'pending' ? 'review_required' : action.status, taskId: action.id, tier: action.tier, summary: action.preview?.summary,
          ...(action.status === 'pending' ? reviewFields(reviewPrompt(action.approvalPrompt ?? action.preview?.approvalPrompt, 'single', { summary: notionMember(action).summary })) : {}) }
      }
      return value
    } catch (error) { return { status: 'error', ...(typeof (error as any)?.code === 'string' ? { code: (error as any).code } : {}), error: plainMessage(error, 'Notion task failed. Check its status before retrying.') } }
  }
  async perform(task: () => Promise<any>) {
    if (this.state.busy) return
    const generation = this.generation; this.emit({ busy: true, error: '' })
    try { await task() } catch (error) { if (generation === this.generation) this.emit({ error: plainMessage(error, 'Notion task failed. Refresh status before retrying.') }) }
    finally { if (generation === this.generation) this.emit({ busy: false }) }
  }
  acceptDisclosure() { return this.perform(async () => { this.emit({ status: await this.request('/disclosure', { version: this.state.status?.disclosure?.version }) }) }) }
  connect(options: { connectionId?: string; label?: string; readOnly?: boolean } = {}) { return this.perform(async () => {
    this.emit({ authorizationUrl: '' })
    const result = await this.request('/connect', options)
    const url = safeAuthorizationURL(result.authorizationUrl); if (!url) throw Error('Notion returned an unsupported authorization link.')
    this.emit({ authorizationUrl: url })
  }) }
  disconnect(id: string) { return this.perform(async () => { await this.request('/connections/' + id + '/disconnect', {}); await this.refresh(true) }) }
  rename(id: string, label: string) { return this.perform(async () => { this.emit({ status: await this.request('/connections/' + id + '/label', { label }) }) }) }
  setReadOnly(id: string, readOnly: boolean) { return this.perform(async () => { this.emit({ status: await this.request('/connections/' + id + '/read-only', { readOnly }) }) }) }
  checkConnection(id: string) { return this.perform(async () => { await this.request('/connections/' + id + '/check', {}); await this.refresh() }) }
  /** Card controls only. Approve sends the digest the card displayed and, for high-tier actions, what the user typed. */
  approve(row: NotionAction, via: 'card' | 'voice' | 'typed' = 'card') { return this.perform(async () => { this.receive(await this.request('/actions/' + row.id + '/approve', { digest: row.digest, via })) }) }
  cancel(row: NotionAction) { return this.perform(async () => { this.receive(await this.request('/actions/' + row.id + '/cancel', {})) }) }
  /**
   * The user's own words after the assistant asked: their speech transcript or typed message, never model output. A short
   * yes approves and a short no rejects the pending Notion reviews of the current group; anything else decides nothing.
   */
  hearUser(text: string, via: 'voice' | 'typed'): Promise<HearResult> { return this.group.hear(text, via) }
  check(row: NotionAction) { return this.perform(async () => { this.receive(await this.request('/actions/' + row.id + '/check', {})) }) }
}
