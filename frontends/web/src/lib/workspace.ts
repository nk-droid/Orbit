import type { User } from 'firebase/auth'
import { accountAuth } from './account'
import service from '../../../../shared/config/service.json'
import type { TaskCardStore } from './task-cards'
import type { ApprovalGroup, GroupMember, MemberActions } from './approval-group'
import type { Outcomes } from './outcomes'
import { reviewFields, reviewPrompt, type Via } from './confirmations'
import intents from '../../../../shared/config/workspace-intents.json'
import { isBlank, plainMessage, stripBidiAndZeroWidth, truncate } from './text'

export interface GoogleConnection { id: string; email: string; label: string; services: string[]; revision: number }
export interface WorkspaceAction {
  id: string; connectionId: string; account: string; label: string; service: string; tool: string
  arguments: Record<string, unknown>; preview?: Record<string, unknown>; digest: string; readOnly: boolean; status: string
  result?: unknown; confirmation?: { challengeId: string; mode?: string; message: string; url?: string; requestedSchema?: any }
  expiresAt: number; updatedAt: number
}
export interface GoogleDisclosure { version: string; title: string; text: string; accept: string; accepted: boolean }
export interface WorkspaceStatus { configured: boolean; message: string; connections: GoogleConnection[]; services: { id: string; label: string }[]; disclosure?: GoogleDisclosure }
export interface FilePreview { previewId: string; name: string; mimeType: string; kind: 'image' | 'pdf' | 'doc' | 'other'; size: number | null; source: 'drive' | 'gmail'; openUrl: string | null }
export type FileContent = { kind: 'image' | 'pdf'; blob: Blob } | { kind: 'doc'; doc: any; truncated: boolean }
/** Validates a preview record from the backend. A non-string id or an unknown source is refused; an unknown kind becomes "other". */
export function parseFilePreview(raw: any): FilePreview | null {
  if (!raw || typeof raw !== 'object' || typeof raw.previewId !== 'string' || !raw.previewId || typeof raw.name !== 'string') return null
  if (!['drive', 'gmail'].includes(raw.source)) return null
  const name = stripBidiAndZeroWidth(raw.name), size = typeof raw.size === 'number' && Number.isInteger(raw.size) && raw.size >= 0 && raw.size <= 1e15 ? raw.size : null
  return { previewId: raw.previewId, name: isBlank(name) ? 'File' : name, mimeType: typeof raw.mimeType === 'string' ? raw.mimeType : '', kind: ['image', 'pdf', 'doc', 'other'].includes(raw.kind) ? raw.kind : 'other', size, source: raw.source, openUrl: safeViewURL(raw.openUrl) }
}
/** The backend's own message for `{detail:{code,message}}`; a fixed one for anything else (for example a 422 list). */
export function previewErrorMessage(value: any): string {
  const message = value?.detail?.message
  return typeof message === 'string' && message ? message : 'Orbit could not show this preview. Open it in Google instead.'
}
export function fileDetail(preview: Pick<FilePreview, 'kind' | 'mimeType' | 'name' | 'size'>): string {
  const label = preview.kind === 'pdf' ? 'PDF' : preview.kind === 'image' ? 'Image' : preview.kind === 'doc' ? 'Document' : truncate((preview.name.split('.').pop() || 'File').toUpperCase(), 6)
  const size = preview.size == null ? '' : preview.size >= 1048576 ? `${(preview.size / 1048576).toFixed(1)} MB` : preview.size >= 1024 ? `${Math.round(preview.size / 1024)} KB` : `${preview.size} B`
  return size ? `${label} · ${size}` : label
}
const active = new Set(['executing', 'confirmation_required', 'sending_scheduled', 'sending'])
export const intentNames = Object.keys(intents.intents)
/** Whether a Google confirmation (elicitation) asks for values. One that needs a field is filled in on its card. */
const needsFields = (row: WorkspaceAction) => !!row.confirmation && ((row.confirmation.requestedSchema?.required?.length ?? 0) > 0 || row.confirmation.mode === 'url')
/**
 * A Google review as an approval-group member: a spoken or typed yes or no decides it. A Gmail send asks its own question
 * (only decided by a yes when it is alone in its group; the 10 s Undo still applies); a confirmation that needs a value stays on its card.
 */
export function googleMember(row: WorkspaceAction): GroupMember {
  const preview = (row.preview ?? {}) as Record<string, any>
  const target = preview.emailPreview?.subject ?? preview.chatPreview?.space ?? preview.title
  const send = row.tool === 'gmail.send'
  return { source: 'google', id: row.id, summary: typeof preview.summary === 'string' && preview.summary ? preview.summary : `${(googleServices as Record<string, string>)[row.service] ?? 'Google'} change (${row.tool.replaceAll('_', ' ')})`, targets: typeof target === 'string' ? [target] : [],
    voice: !needsFields(row), tap: !send && !row.confirmation, ...(send ? { ownQuestion: true } : {}), expiresAt: row.expiresAt }
}
/** The question the assistant asks for a Google review. */
export function googlePrompt(row: WorkspaceAction): string {
  const preview = (row.preview ?? {}) as Record<string, any>
  if (row.tool === 'gmail.send') {
    const to = Array.isArray(row.arguments?.to) ? row.arguments.to as unknown[] : preview.emailPreview?.to
    const recipients = (Array.isArray(to) ? to : []).map(item => String(item)).filter(Boolean).join(', ')
    return reviewPrompt(preview.approvalPrompt, 'gmailSend', { recipients: recipients || 'the recipients' })
  }
  return reviewPrompt(preview.approvalPrompt, 'single', { summary: googleMember(row).summary })
}
export const safeMailURL = (raw: unknown) => { try { const url = new URL(String(raw)); return url.protocol === 'https:' && url.hostname === 'mail.google.com' && !url.username && !url.password && (!url.port || url.port === '443') ? url.href : null } catch { return null } }
/** Which intent rebuilds a pending draft with new text, and the draft's current text. Email and Chat drafts only. */
export function rewriteTarget(row: WorkspaceAction): { intent: string; text: string; params: (text: string) => Record<string, unknown> } | null {
  const args = row.arguments as Record<string, any>, preview = row.preview as Record<string, any> | undefined
  if (row.service === 'gmail' && preview?.emailPreview && (row.tool === 'gmail.send' || row.tool === 'create_draft') && typeof args.subject === 'string' && typeof args.body === 'string')
    return { intent: row.tool === 'gmail.send' ? 'mail.send' : 'mail.draft', text: args.body,
      params: body => ({ to: args.to ?? [], ...(args.cc?.length ? { cc: args.cc } : {}), subject: args.subject, body, ...(args.replyToMessageId ? { replyToMessageId: args.replyToMessageId } : {}) }) }
  if (row.service === 'chat' && preview?.chatPreview && row.tool === 'send_message' && typeof args.messageText === 'string' && typeof args.conversationId === 'string')
    return { intent: 'chat.send', text: args.messageText, params: text => ({ conversationId: args.conversationId, text, ...(args.threadId ? { threadId: args.threadId } : {}) }) }
  return null
}
export const googleServices = { gmail: 'Gmail', chat: 'Google Chat', calendar: 'Google Calendar', docs: 'Google Docs', sheets: 'Google Sheets', drive: 'Google Drive' }
export function safeGoogleURL(raw: string, authorization = false) {
  try { const url = new URL(raw); return url.protocol === 'https:' && (!url.port || url.port === '443') && !url.username && !url.password && (authorization ? url.hostname === 'accounts.google.com' : ['accounts.google.com', 'myaccount.google.com', 'workspace.google.com', 'console.cloud.google.com'].includes(url.hostname)) ? url.href : null } catch { return null }
}
const viewHosts = ['calendar.google.com', 'www.google.com', 'docs.google.com', 'drive.google.com', 'mail.google.com', 'meet.google.com']
/** Links in a Google result view open only on these hosts, over https, with no user info and the default port. */
export function safeViewURL(raw: unknown): string | null {
  try { const url = new URL(String(raw)); return url.protocol === 'https:' && viewHosts.includes(url.hostname) && !url.username && !url.password && (!url.port || url.port === '443') ? url.href : null } catch { return null }
}
/** The card shows `result.view`; the model must not receive it a second time. */
export function withoutView<T>(value: T): T {
  const result = (value as any)?.action?.result
  if (!result || typeof result !== 'object' || !('view' in result)) return value
  const { view: _view, ...rest } = result
  return { ...(value as any), action: { ...(value as any).action, result: rest } }
}
export class WorkspaceStore {
  private state = { busy: false, error: '', selected: '', authorizationUrl: '', authorizationServices: [] as string[], status: null as WorkspaceStatus | null }
  private listeners = new Set<() => void>()
  private timer?: ReturnType<typeof setInterval>
  private generation = 0
  private refreshing = false
  private watched = new Set<string>()
  private reviews = new Map<string, WorkspaceAction>()
  /** The shared approval group (spec: parallel-tools §4.5), set by the app. */
  group?: ApprovalGroup
  readonly groupActions: MemberActions = {
    approve: async (member, via) => {
      const row = this.reviews.get(member.id); if (!row) throw Error('This review is no longer on this device.')
      if (needsFields(row)) throw Error('Finish this on its own card.')
      if (row.confirmation) this.receive(await this.request('/workspace/actions/' + row.id + '/confirm', { challengeId: row.confirmation.challengeId, choice: 'accept', via }))
      else this.receive(await this.request('/workspace/actions/' + row.id + '/approve', { digest: row.digest, via }))
    },
    reject: async (member, via = 'card') => { this.receive(await this.request('/workspace/actions/' + member.id + '/cancel', { via })) },
  }
  snapshot = () => this.state
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  constructor(private user: User, private cards: TaskCardStore) {}
  private emit(value: Partial<typeof this.state>) { this.state = { ...this.state, ...value }; this.listeners.forEach(listener => listener()) }
  private current(generation = this.generation) { if (generation !== this.generation || accountAuth.currentUser?.uid !== this.user.uid) throw Error('The Orbit account changed. Open the task again after signing in.') }
  private async request(path: string, body?: object, retry = true): Promise<any> {
    const generation = this.generation; this.current(generation)
    const token = await this.user.getIdToken(!retry); this.current(generation)
    const abort = new AbortController(), timeout = setTimeout(() => abort.abort(), 25_000)
    try {
      const response = await fetch(service.web + path, { method: body ? 'POST' : 'GET', headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) }, body: body ? JSON.stringify(body) : undefined, signal: abort.signal, cache: 'no-store', redirect: 'error' })
      this.current(generation)
      const value = await response.json()
      // Only Firebase authentication errors may refresh/retry. Google reconnect errors are surfaced.
      if (response.status === 401 && retry && !value.detail?.code) return this.request(path, body, false)
      if (!response.ok) throw Error(value.detail?.message || (typeof value.detail === 'string' ? value.detail : 'This Google task could not be completed. Refresh its status before trying again.'))
      this.current(generation); return value
    } finally { clearTimeout(timeout) }
  }
  /** Asks the backend to prepare a file preview (user tap only; there is no model tool for this). */
  async previewFile(body: { source: 'drive' | 'gmail'; connectionId: string; fileId?: string; messageId?: string; attachmentId?: string }): Promise<FilePreview> {
    const result = await this.request('/files/preview', body)
    const preview = parseFilePreview(result?.preview)
    if (!preview) throw Error('Orbit could not read this preview.')
    return preview
  }
  /** Fetches the preview's content with the same Firebase ID token. Images and PDFs come back as a Blob, documents as a tree. Nothing is stored or logged. */
  async previewContent(previewId: string, retry = true): Promise<FileContent> {
    if (!/^[A-Za-z0-9_-]+$/.test(previewId)) throw Error('Orbit could not read this preview.')
    const generation = this.generation; this.current(generation)
    const token = await this.user.getIdToken(!retry); this.current(generation)
    const abort = new AbortController(), timeout = setTimeout(() => abort.abort(), 60_000)
    try {
      const response = await fetch(service.web + '/files/preview/' + encodeURIComponent(previewId), { headers: { Authorization: `Bearer ${token}` }, signal: abort.signal, cache: 'no-store', redirect: 'error' })
      this.current(generation)
      const type = (response.headers.get('content-type') || '').split(';')[0].trim().toLowerCase()
      if (!response.ok) {
        const value = await response.json().catch(() => null)
        if (response.status === 401 && retry && !value?.detail?.code) return this.previewContent(previewId, false)
        throw Error(previewErrorMessage(value))
      }
      if (type === 'application/json') {
        const value = await response.json(); this.current(generation)
        if (value?.kind !== 'doc' || !value.doc || !Array.isArray(value.doc.blocks)) throw Error('Orbit could not read this preview.')
        return { kind: 'doc', doc: value.doc, truncated: value.truncated === true }
      }
      const blob = await response.blob(); this.current(generation)
      if (type === 'application/pdf') return { kind: 'pdf', blob: new Blob([blob], { type: 'application/pdf' }) }
      if (['image/png', 'image/jpeg', 'image/gif', 'image/webp'].includes(type)) return { kind: 'image', blob: new Blob([blob], { type }) }
      throw Error('Orbit can’t preview this type of file. Open it in Google instead.')
    } finally { clearTimeout(timeout) }
  }
  start() { void this.refresh(); this.timer = setInterval(() => { void this.refresh() }, 4000) }
  /** Outcomes are told to the model (outcomes.ts), set by the app. */
  outcomes?: Outcomes
  stop() { ++this.generation; clearInterval(this.timer); this.watched.clear(); this.reviews.clear(); this.emit({ authorizationUrl: '' }) }
  select(id: string) { if (this.state.status?.connections.some(row => row.id === id)) this.emit({ selected: id }) }
  async refresh(show = false, reportErrors = show) {
    if (show) this.cards.recordWorkspace(this.state.status || { connections: [] }, true)
    if (this.refreshing) { if (show && this.state.status) this.cards.recordWorkspace(this.state.status, true); return }
    this.refreshing = true; const generation = this.generation
    try {
      const status: WorkspaceStatus = await this.request('/workspace/status'); this.current(generation)
      const selected = status.connections.some(row => row.id === this.state.selected) ? this.state.selected : status.connections.length === 1 ? status.connections[0].id : ''
      this.emit({ status, selected, error: '' })
      if (show) this.cards.recordWorkspace(status, true)
      if (!status.configured) return
      const pending = await this.request('/workspace/actions'); this.current(generation)
      const rows = new Map<string, WorkspaceAction>(pending.actions.map((row: WorkspaceAction) => [row.id, row]))
      for (const id of this.watched) if (!rows.has(id)) {
        try { const result = await this.request('/workspace/actions/' + id); rows.set(id, result.action) } catch { this.watched.delete(id) }
      }
      for (const row of rows.values()) { this.receive({ action: row }, false); if (show) this.cards.recordWorkspace({ action: row }, true) }
    } catch (error) { if (reportErrors && generation === this.generation) this.emit({ error: plainMessage(error, 'Could not load Google accounts.') }) }
    finally { this.refreshing = false }
  }
  private receive(result: any, explicit = true) {
    const row: WorkspaceAction | undefined = result.action
    if (row && !row.readOnly && row.status === 'pending' && !this.reviews.has(row.id) && this.outcomes?.asked('google', row.id)) { this.reviews.set(row.id, row); this.group?.add(googleMember(row)) } // asked in this tab before a reload
    if (row) { if (active.has(row.status) || (row.status === 'pending' && this.reviews.has(row.id))) this.watched.add(row.id); else this.watched.delete(row.id) }
    if (row && !row.readOnly) { if (this.reviews.has(row.id)) this.reviews.set(row.id, row); this.group?.settle('google', row.id, row.status); this.outcomes?.update('google', row.id, row.status, googleMember(row).summary, (row.result as any)?.message) }
    this.cards.recordWorkspace(result, explicit)
    const card = result.card
    if (card && explicit && typeof card.kind === 'string') {
      if (card.kind === 'mail_list') this.cards.recordGoogle('mail_list', `Mail · ${result.account || 'Gmail'}`, card)
      else if (card.kind === 'mail_thread') this.cards.recordGoogle('mail_thread', String(card.messages?.[0]?.subject || 'Email'), card)
      else if (card.kind === 'chat_messages') this.cards.recordGoogle('chat_messages', 'Chat messages', card)
    }
    return result
  }
  async tool(args: Record<string, unknown>): Promise<object> {
    try {
      const allowed = ['operation', 'service', 'connectionId', 'toolName', 'argumentsJson', 'taskId', 'intent', 'paramsJson']
      if (Object.keys(args).some(key => !allowed.includes(key)) || typeof args.operation !== 'string' || !['status', 'connections', 'tools', 'call', 'task', 'intent'].includes(args.operation)) throw Error('Unsupported Google operation. Approval is available only on a review card.')
      for (const [key, max] of [['connectionId', 128], ['toolName', 200], ['service', 40], ['taskId', 64]] as const) {
        const value = args[key]
        if (value !== undefined && (typeof value !== 'string' || value.length > max)) throw Error(`Use a short text value for ${({ connectionId: 'the account', toolName: 'the tool name', service: 'the service', taskId: 'the task' } as Record<string, string>)[key]}.`)
      }
      if (args.operation === 'intent' && !intentNames.includes(String(args.intent))) throw Error('Unknown intent. Use one of: ' + intentNames.join(', '))
      let params: Record<string, unknown> = {}
      if (args.paramsJson !== undefined) {
        if (typeof args.paramsJson !== 'string' || args.paramsJson.length > 160000) throw Error('The request details must be a JSON object.')
        try { params = JSON.parse(args.paramsJson) } catch { throw Error('The request details must be a JSON object.') }
        if (!params || Array.isArray(params) || typeof params !== 'object') throw Error('The request details must be a JSON object.')
      }
      let argumentsValue = {}
      if (args.argumentsJson !== undefined) {
        if (typeof args.argumentsJson !== 'string' || args.argumentsJson.length > 64000) throw Error('Use a JSON object matching the discovered tool schema.')
        try { argumentsValue = JSON.parse(args.argumentsJson) } catch { throw Error('Use a JSON object matching the discovered tool schema.') }
        if (!argumentsValue || Array.isArray(argumentsValue) || typeof argumentsValue !== 'object') throw Error('Google tool arguments must be a JSON object.')
      }
      // Selection is explicit UI state, never silently switch between accounts on failure.
      const connectionId = args.connectionId || this.state.selected || undefined
      const value = await this.request('/workspace/tool', { operation: args.operation, service: args.service, connectionId, toolName: args.toolName, taskId: args.taskId, arguments: argumentsValue, operationId: crypto.randomUUID(), ...(args.operation === 'intent' ? { intent: args.intent, params: { ...(connectionId ? { connectionId } : {}), ...params } } : {}) })
      if (value.connections) { this.emit({ status: value }); value.selectedConnectionId = this.state.selected }
      const action: WorkspaceAction | undefined = value.action
      const review = !!action && !action.readOnly && (action.status === 'pending' || (action.status === 'confirmation_required' && !!action.confirmation))
      if (action && review) { this.reviews.set(action.id, action); this.watched.add(action.id); this.outcomes?.track('google', action.id); this.group?.add(googleMember(action)) }
      const result = withoutView(this.receive(value))
      return action && review && googleMember(action).voice ? { ...result, ...reviewFields(googlePrompt(action)) } : result
    } catch (error) { return { status: 'error', error: plainMessage(error, 'Google task failed. Check its status before retrying.') } }
  }
  async perform(task: () => Promise<any>) {
    if (this.state.busy) return
    const generation = this.generation; this.emit({ busy: true, error: '' })
    try { await task() } catch (error) { if (generation === this.generation) this.emit({ error: plainMessage(error, 'Google task failed. Refresh status before retrying.') }) }
    finally { if (generation === this.generation) this.emit({ busy: false }) }
  }
  connect(services: string[], connectionId?: string) { return this.perform(async () => {
    this.emit({ authorizationUrl: '', authorizationServices: [...services] })
    const result = await this.request('/google/connect', { services, connectionId })
    const url = safeGoogleURL(result.authorizationUrl, true); if (!url) throw Error('Google returned an unsupported authorization link.')
    this.emit({ authorizationUrl: url })
  }) }
  async connectForSetup(services: string[]) {
    if (this.state.busy) return { status: 'busy', message: 'A Google account operation is already running. Wait for its result.' }
    await this.connect(services)
    if (this.state.error || !this.state.authorizationUrl) return { status: 'error', error: this.state.error || 'Google did not return an authorization link.' }
    return { status: 'awaiting_google_consent', consentGranted: false, message: 'The Google connection is ready. Open Continue with Google, choose your account, and grant access. Then return here; Orbit checks the actual connection status.' }
  }
  acceptDisclosure() { return this.perform(async () => { const status = await this.request('/google/disclosure', { version: this.state.status?.disclosure?.version }); this.emit({ status }) }) }
  checkSend(row: WorkspaceAction) { return this.perform(async () => { this.receive(await this.request('/workspace/actions/' + row.id + '/check', {})) }) }
  disconnect(id: string) { return this.perform(async () => { await this.request('/google/connections/' + id + '/disconnect', {}); await this.refresh(true) }) }
  rename(id: string, label: string) { return this.perform(async () => { await this.request('/google/connections/' + id + '/label', { label }); await this.refresh(true) }) }
  /**
   * A card action, never a model tool: replace a pending draft's text with a rewrite. It prepares a new review with a new
   * operation ID (its own digest, still needing Send or Post) and then cancels the old review.
   */
  rewrite(row: WorkspaceAction, text: string) { return this.perform(async () => {
    const target = rewriteTarget(row)
    if (!target || row.status !== 'pending') throw Error('Only a draft that is still waiting for review can be rewritten.')
    const result = this.receive(await this.request('/workspace/tool', { operation: 'intent', intent: target.intent, operationId: crypto.randomUUID(), params: { ...target.params(text), connectionId: row.connectionId } }))
    if (result.action?.id && result.action.id !== row.id) this.receive(await this.request('/workspace/actions/' + row.id + '/cancel', {}))
  }) }
  action(row: WorkspaceAction, operation: 'approve' | 'cancel', via: Via = 'card') { return this.perform(async () => { this.receive(await this.request('/workspace/actions/' + row.id + '/' + operation, operation === 'approve' ? { digest: row.digest, via } : { via })) }) }
  confirm(row: WorkspaceAction, choice: 'accept' | 'decline', content?: object, via: Via = 'card') { return this.perform(async () => { this.receive(await this.request('/workspace/actions/' + row.id + '/confirm', { challengeId: row.confirmation?.challengeId, choice, content, via })) }) }
}
