import type { User } from 'firebase/auth'
import { accountAuth } from './account'
import service from '../../../../shared/config/service.json'
import githubTool from '../../../../shared/config/github-tool.json'
import githubIntents from '../../../../shared/config/github-intents.json'
import githubPolicy from '../../../../shared/config/github-tools.json'
import type { TaskCardStore } from './task-cards'
import type { ApprovalGroup, GroupMember, MemberActions } from './approval-group'
import type { Outcomes } from './outcomes'
import { reviewFields, reviewPrompt, type Via } from './confirmations'
import { plainMessage } from './text'

/** GitHub through Orbit's backend (spec: .kiro/specs/github-integration). The model can only prepare; approval is a card control. */
export interface GitHubInstallation { account: string; type: string; repositorySelection: string }
export interface GitHubConnection { id: string; login: string; label: string; readOnly: boolean; status: string; revision: number; installations?: GitHubInstallation[] | null }
export interface GitHubTarget { number: number; title: string; state?: string; updatedAt?: string; url?: string | null; isPullRequest?: boolean }
export interface GitHubPull { number: number; title: string; state?: string; merged?: boolean; draft?: boolean; headSha?: string; headRef?: string; baseRef?: string; mergeable?: boolean | null; mergeableState?: string; url?: string | null; checks: { passing: number; failing: number; pending: number } }
export interface GitHubPreview { summary?: string; account?: string; repo?: string | null; visibility?: string; repoUrl?: string | null; tier?: string; warnings?: string[]; confirmationText?: string | null; target?: GitHubTarget; pull?: GitHubPull; diff?: string; body?: string; method?: string }
export interface GitHubAction {
  id: string; connectionId: string; account: string; label: string; tool: string; intent: string | null; repo: string | null; tier: 'read' | 'write' | 'high'
  arguments: Record<string, unknown>; preview: GitHubPreview; digest: string; readOnly: boolean; requiresTypedConfirmation: boolean; confirmationText: string | null
  status: string; result?: any; createdAt: number; updatedAt: number; expiresAt: number
}
export interface GitHubDisclosure { version: string; title: string; text: string; accept: string; accepted: boolean }
export interface GitHubStatus { configured: boolean; message: string; installUrl?: string | null; connections: GitHubConnection[]; disclosure?: GitHubDisclosure }

export const MODEL_FIELDS: readonly string[] = githubTool.modelFields
export const OPERATIONS: readonly string[] = githubTool.operations
export const intentNames = Object.keys(githubIntents.intents)
/** Only https links on GitHub's own hosts that the backend returned; anything else isn't opened. */
export function safeGitHubURL(raw: unknown): string | null {
  if (typeof raw !== 'string' || raw.length > 2000) return null
  try {
    const url = new URL(raw)
    return url.protocol === 'https:' && githubPolicy.allowedHosts.includes(url.hostname) && !url.username && !url.password && (!url.port || url.port === '443') ? url.href : null
  } catch { return null }
}
/** GitHub's authorization page; only https://github.com/login/oauth/authorize is opened. */
export function safeAuthorizationURL(raw: unknown): string | null {
  if (typeof raw !== 'string') return null
  try { const url = new URL(raw); return url.protocol === 'https:' && url.hostname === 'github.com' && url.pathname === '/login/oauth/authorize' && !url.username && !url.password && (!url.port || url.port === '443') ? url.href : null } catch { return null }
}
/** Refuses anything outside the shared allowlist before a request is made (spec Requirement 7.1). */
export function checkModelArgs(args: Record<string, unknown>): { operation: string; connectionId?: string; intent?: string; params: Record<string, unknown>; toolName?: string; arguments: Record<string, unknown>; taskId?: string } {
  const extra = Object.keys(args).filter(key => !MODEL_FIELDS.includes(key))
  if (extra.length) throw Error(`Unsupported GitHub fields: ${extra.join(', ')}. Approval is available only on the review card.`)
  const operation = String(args.operation)
  if (!OPERATIONS.includes(operation)) throw Error('Unsupported GitHub operation. Approval is available only on the review card.')
  if (operation === 'intent' && !intentNames.includes(String(args.intent))) throw Error('Unknown GitHub intent. Use one of: ' + intentNames.join(', '))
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
/** Polling asks for status without installations; keep the last installation list per connection so the card doesn't lose it. */
export function carryInstallations(previous: GitHubStatus | null, fresh: GitHubStatus): GitHubStatus {
  const old = new Map((previous?.connections ?? []).map(row => [row.id, row.installations]))
  return { ...fresh, connections: fresh.connections.map(row => row.installations === undefined && old.get(row.id) !== undefined ? { ...row, installations: old.get(row.id) } : row) }
}
const active = new Set(['executing'])
/** A GitHub review as an approval-group member: a spoken yes or no decides it; one that needs the repository name only accepts that name typed in the message box. */
export function githubMember(row: GitHubAction): GroupMember {
  const target = row.preview?.target, targets = [target ? `${row.repo ?? ''}#${target.number} ${target.title}`.trim() : row.repo].filter((value): value is string => !!value)
  return { source: 'github', id: row.id, summary: row.preview?.summary || 'Change on GitHub.', targets, voice: true, tap: !row.requiresTypedConfirmation, expiresAt: row.expiresAt,
    ...(row.requiresTypedConfirmation ? { confirmText: row.confirmationText || row.preview?.confirmationText || row.repo || '' } : {}) }
}

export class GitHubStore {
  private state = { busy: false, error: '', selected: '', authorizationUrl: '', status: null as GitHubStatus | null, actions: [] as GitHubAction[] }
  private listeners = new Set<() => void>()
  private timer?: ReturnType<typeof setInterval>
  private generation = 0
  private refreshing = false
  private watched = new Set<string>()
  private reviews = new Map<string, GitHubAction>()
  /** The shared approval group (spec: parallel-tools §4.5), set by the app. */
  group?: ApprovalGroup
  readonly groupActions: MemberActions = {
    approve: async (member, via) => {
      const row = this.reviews.get(member.id); if (!row) throw Error('This review is no longer on this device.')
      if (row.requiresTypedConfirmation && (via !== 'typed' || !member.confirmText)) throw Error('Type the repository name in the message box, or approve this change on its own card.')
      this.receive(await this.request('/actions/' + row.id + '/approve', { digest: row.digest, via, ...(row.requiresTypedConfirmation ? { typedConfirmation: member.confirmText } : {}) }))
    },
    reject: async (member, via = 'card') => { this.receive(await this.request('/actions/' + member.id + '/cancel', { via })) },
  }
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
      const response = await this.fetcher(service.web + '/github' + path, { method: body ? 'POST' : 'GET', headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) }, body: body ? JSON.stringify(body) : undefined, signal: abort.signal, cache: 'no-store', redirect: 'error' })
      this.current(generation)
      const value = await response.json()
      if (response.status === 401 && retry && !value.detail?.code) return this.request(path, body, false)
      if (!response.ok) { const error = Error(value.detail?.message || 'This GitHub task could not be completed. Refresh its status before trying again.'); (error as any).code = value.detail?.code; throw error }
      this.current(generation); return value
    } finally { clearTimeout(timeout) }
  }
  start() { void this.refresh(); this.timer = setInterval(() => { void this.refresh() }, 4000) }
  /** Outcomes are told to the model (outcomes.ts), set by the app. */
  outcomes?: Outcomes
  stop() { ++this.generation; clearInterval(this.timer); this.watched.clear(); this.reviews.clear(); this.emit({ authorizationUrl: '' }) }
  select(id: string) { if (this.state.status?.connections.some(row => row.id === id)) this.emit({ selected: id }) }
  /** Status and the pending reviews; `show` puts the accounts card on screen. Reviews are visible on every signed-in device. */
  async refresh(show = false) {
    if (show) this.cards.recordGitHub({ connections: this.state.status?.connections ?? [] }, true)
    if (this.refreshing) return
    this.refreshing = true; const generation = this.generation
    try {
      const status: GitHubStatus = await this.request(show ? '/status?installations=true' : '/status'); this.current(generation)
      if (!show) status.connections = carryInstallations(this.state.status, status).connections
      const live = status.connections.filter(row => row.status === 'connected')
      const selected = live.some(row => row.id === this.state.selected) ? this.state.selected : live.length === 1 ? live[0].id : ''
      this.emit({ status, selected, error: '' })
      if (!status.configured) return
      const pending = await this.request('/actions'); this.current(generation)
      const rows = new Map<string, GitHubAction>(pending.actions.map((row: GitHubAction) => [row.id, row]))
      for (const id of this.watched) if (!rows.has(id)) { try { rows.set(id, (await this.request('/actions/' + id)).action) } catch { this.watched.delete(id) } }
      this.emit({ actions: [...rows.values()] })
      for (const row of rows.values()) this.receive({ action: row }, false)
    } catch (error) { if (show && generation === this.generation) this.emit({ error: plainMessage(error, 'Could not load GitHub accounts.') }) }
    finally { this.refreshing = false }
  }
  private receive(result: any, explicit = true) {
    const row: GitHubAction | undefined = result?.action
    if (row && !row.readOnly && row.status === 'pending' && !this.reviews.has(row.id) && this.outcomes?.asked('github', row.id)) { this.reviews.set(row.id, row); this.group?.add(githubMember(row)) } // asked in this tab before a reload
    if (row) { if (active.has(row.status) || (row.status === 'pending' && this.reviews.has(row.id))) this.watched.add(row.id); else this.watched.delete(row.id) }
    if (row && !row.readOnly) { if (this.reviews.has(row.id)) this.reviews.set(row.id, row); this.group?.settle('github', row.id, row.status); this.outcomes?.update('github', row.id, row.status, githubMember(row).summary, row.result?.message) }
    this.cards.recordGitHub(result, explicit)
    return result
  }
  /** The model's `github` tool. Unknown fields or operations never reach the network. */
  async tool(args: Record<string, unknown>): Promise<object> {
    try {
      const request = checkModelArgs(args)
      const connectionId = request.connectionId || this.state.selected || undefined
      const value = await this.request('/tool', { operation: request.operation, ...(connectionId ? { connectionId } : {}), ...(request.intent ? { intent: request.intent } : {}),
        params: request.params, ...(request.toolName ? { toolName: request.toolName } : {}), arguments: request.arguments, ...(request.taskId ? { taskId: request.taskId } : {}), operationId: crypto.randomUUID() })
      if (value.connections) { this.emit({ status: value }); value.selectedConnectionId = this.state.selected }
      this.receive(value)
      // The model gets what it needs to talk about the result; tokens and secrets never exist on the client.
      const action: GitHubAction | undefined = value.action
      if (action && !action.readOnly && action.status === 'pending') { this.reviews.set(action.id, action); this.watched.add(action.id); this.outcomes?.track('github', action.id); this.group?.add(githubMember(action)) }
      if (action && !action.readOnly) {
        const pending = action.status === 'pending', member = githubMember(action)
        const question = pending ? reviewPrompt((action as any).approvalPrompt ?? (action.preview as any)?.approvalPrompt, member.confirmText ? 'typed' : 'single', { summary: member.summary, text: member.confirmText ?? '' }) : ''
        return { status: pending ? 'review_required' : action.status, taskId: action.id, tier: action.tier, summary: action.preview?.summary, ...(pending ? reviewFields(question) : {}) }
      }
      return value
    } catch (error) { return { status: 'error', ...(typeof (error as any)?.code === 'string' ? { code: (error as any).code } : {}), error: plainMessage(error, 'GitHub task failed. Check its status before retrying.') } }
  }
  async perform(task: () => Promise<any>) {
    if (this.state.busy) return
    const generation = this.generation; this.emit({ busy: true, error: '' })
    try { await task() } catch (error) { if (generation === this.generation) this.emit({ error: plainMessage(error, 'GitHub task failed. Refresh status before retrying.') }) }
    finally { if (generation === this.generation) this.emit({ busy: false }) }
  }
  acceptDisclosure() { return this.perform(async () => { this.emit({ status: await this.request('/disclosure', { version: this.state.status?.disclosure?.version }) }) }) }
  connect(options: { connectionId?: string; label?: string; readOnly?: boolean } = {}) { return this.perform(async () => {
    this.emit({ authorizationUrl: '' })
    const result = await this.request('/connect', options)
    const url = safeAuthorizationURL(result.authorizationUrl); if (!url) throw Error('GitHub returned an unsupported authorization link.')
    this.emit({ authorizationUrl: url })
  }) }
  disconnect(id: string) { return this.perform(async () => { await this.request('/connections/' + id + '/disconnect', {}); await this.refresh(true) }) }
  rename(id: string, label: string) { return this.perform(async () => { this.emit({ status: await this.request('/connections/' + id + '/label', { label }) }) }) }
  setReadOnly(id: string, readOnly: boolean) { return this.perform(async () => { this.emit({ status: await this.request('/connections/' + id + '/read-only', { readOnly }) }) }) }
  /** Card controls only. Approve sends the digest the card displayed and, for high-tier actions, what the user typed. */
  approve(row: GitHubAction, typed?: string, via: Via = 'card') { return this.perform(async () => { this.receive(await this.request('/actions/' + row.id + '/approve', { digest: row.digest, via, ...(row.requiresTypedConfirmation ? { typedConfirmation: typed ?? '' } : {}) })) }) }
  cancel(row: GitHubAction, via: Via = 'card') { return this.perform(async () => { this.receive(await this.request('/actions/' + row.id + '/cancel', { via })) }) }
  check(row: GitHubAction) { return this.perform(async () => { this.receive(await this.request('/actions/' + row.id + '/check', {})) }) }
}
