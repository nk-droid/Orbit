import type { User } from 'firebase/auth'
import { accountAuth } from './account'
import service from '../../../../shared/config/service.json'
import settings from '../../../../shared/config/workflows.json'
import type { TaskCardStore } from './task-cards'
import type { Outcomes } from './outcomes'
import type { BrowserAction } from './browser-session'
import { codePointLength, isBlank, plainMessage, truncate } from './text'
import type { ApprovalGroup, GroupMember, MemberActions } from './approval-group'
import { confirmPrompt, reviewFields, type Via } from './confirmations'

export interface WorkflowParameter { name: string; label: string; type: string; kind: 'public' | 'private'; default?: string; required?: boolean }
export interface WorkflowStep { id: string; kind: string; capability?: string; op?: string; args?: Record<string, unknown>; consequential?: boolean; steps?: WorkflowStep[]; [key: string]: unknown }
export interface WorkflowDefinition { name: string; slug: string; description?: string; scope: { capabilities: string[]; sites: string[]; connections: string[] }; parameters: WorkflowParameter[]; policy: { runGrant: boolean; batchFormReview: boolean }; steps: WorkflowStep[] }
export interface WorkflowDraft {
  id: string; workflowId: string | null; revision: number; definition: WorkflowDefinition; private: { name: string; label: string; set: boolean }[]
  suggestions: Record<string, unknown>[]; errors: string[]; effects: { id: string; capability: string; op: string; effect: string }[]; userSites: string[]; digest?: string; privateStorage: boolean
}
export interface Workflow { id: string; name: string; slug: string; version: number; description: string; scope: WorkflowDefinition['scope']; parameters: WorkflowParameter[]; lastRun: { status: string; created_at: number } | null }
export interface RunStep { path: string; kind: string; status: string; error: string | null; [key: string]: unknown }
export interface Waiting { path: string; status: string; reason?: string; type?: string; instruction?: string; items?: Record<string, unknown>[]; handled?: Record<string, string>; min?: number; max?: number
  missing?: { name: string; label: string; kind: string; type: string }[]; param?: string; label?: string; paramKind?: string; paramType?: string; actions?: string[]; batch?: string | null; role?: string; name?: string; candidates?: number; title?: string; code?: string }
export interface WorkflowRun {
  id: string; workflowId: string; workflow: string; version: number; status: string; reason: string | null; params: Record<string, string>; private: { name: string; label: string; set: boolean }[]
  outputs: Record<string, unknown>; cards: { path: string; kind: string; title: string; body: string; items?: string[]; chart?: unknown }[]; steps: RunStep[]; waiting: Waiting | null; createdAt: number; updatedAt: number
}
export interface WorkflowDocument { id: string; name: string; mime: string; size: number }
export interface Review { batch?: { id: string; digest: string; actions: BrowserAction[] }; actions: BrowserAction[] }
export interface WorkflowState { workflows: Workflow[]; drafts: Record<string, WorkflowDraft>; runs: Record<string, WorkflowRun>; reviews: Record<string, Review>; documents: WorkflowDocument[]; /** Names of drafts saved in this tab, for their cards. */ saved: Record<string, string>; busy: boolean; error: string }

/** Operations the assistant may call. Saving, approving, choosing and private values exist only on the cards. */
export const workflowOperations = ['list', 'describe', 'draft_from_session', 'update_draft', 'run', 'status', 'step_done', 'answer', 'guide', 'cancel_run'] as const
const MODEL_FIELDS = ['operation', 'workflow', 'name', 'draftId', 'changesJson', 'paramsJson', 'runId', 'path', 'outputJson', 'param', 'value', 'ref'] as const
export const statusLabels = settings.statusLabels as Record<string, string>
export const effectLabels = settings.effectLabels as Record<string, string>
const ACTIVE = new Set(['running', 'waiting_assistant', 'waiting_device', 'waiting_user', 'waiting_approval'])
type DeviceRunner = (args: Record<string, unknown>) => object | Promise<object>

function json(text: unknown, fallback: unknown) {
  if (text === undefined || text === null || text === '') return fallback
  if (typeof text !== 'string' || text.length > 20_000) throw Error('Pass JSON text of at most 20,000 characters.')
  try { return JSON.parse(text) } catch { throw Error('That JSON could not be read.') }
}
function timezone() { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' } catch { return 'UTC' } }

/** What the assistant sees of a draft: never the review digest. */
export function modelDraft(draft: WorkflowDraft) { const { digest: _digest, ...rest } = draft; return rest }

export function describeStep(step: WorkflowStep): string {
  const args = step.args || {}
  const target = (value: unknown) => (value && typeof value === 'object' && 'name' in value ? `“${String((value as { name: unknown }).name)}”` : 'an element')
  if (step.kind === 'collect') return `Orbit collects ${String(step.into)} (up to ${String(step.max)})`
  if (step.kind === 'assist') return `Orbit writes ${String(step.into)}`
  if (step.kind === 'choose') return `You choose: ${String(step.title)}`
  if (step.kind === 'ask') return `You provide ${String(step.param)}`
  if (step.kind === 'foreach') return `For each ${String(step.as)}: ${(step.steps || []).map(describeStep).join('; ')}`
  if (step.kind === 'if') return `If ${String((step.when as { output?: string })?.output)}: ${(step.steps || []).map(describeStep).join('; ')}`
  if (step.capability === 'browser') {
    if (step.op === 'open') return `Open ${String(args.url)}`
    if (step.op === 'find') return `Find “${String(args.text)}”`
    if (step.op === 'fill') return `Fill ${(args.fields as { target: unknown }[] || []).map(field => target(field.target)).join(', ')}`
    if (step.op === 'attach') return `Attach ${String(args.document)} with ${target(args.target)}`
    return `${String(args.action || 'Use')} ${args.action === 'press' ? String(args.key) : target(args.target)}`
  }
  if (step.capability === 'reminders') return `${step.op === 'complete' ? 'Complete' : step.op === 'list' ? 'List' : 'Create'} reminder ${args.title ? `“${String(args.title)}”` : ''}`.trim()
  if (step.capability === 'cards') return `Show a ${String(step.op)} card “${String(args.title)}”`
  if (step.capability === 'device') return `On your device: open Chrome ${String(args.url || args.query || '')}`.trim()
  if (step.capability === 'google') return `Google ${String(args.service)}: ${String(args.toolName)}`
  return `${String(step.capability)} ${String(step.op)}`
}

export function flatSteps(steps: WorkflowStep[]): WorkflowStep[] { return steps.flatMap(step => [step, ...flatSteps(step.steps || [])]) }

/** What Orbit is told once a draft is saved (outcomes.ts). Same words on every client. */
export const savedSummary = (name: string) => `Save the workflow “${name}”. They can say “run ${name}” to use it.`
export const savedResult = (name: string) => ({ status: 'saved', workflow: name, message: `Orbit saved “${name}” when the user said yes. Tell them in a few words and call nothing else.` })
/** Saving a workflow draft as an approval-group member: a spoken or typed yes saves it, a no discards it. */
export function draftMember(draft: Pick<WorkflowDraft, 'id' | 'definition'>): GroupMember {
  return { source: 'workflow', id: draft.id, summary: 'Save a workflow.', targets: [draft.definition.name], voice: true, tap: true }
}
/** A workflow run waiting for the user to approve its browser steps (one batch or its individual actions). */
export const runReviewId = (runId: string) => `run:${runId}`
export function runReviewMember(runId: string, review: Review): GroupMember {
  const count = review.batch ? review.batch.actions.length : review.actions.length
  return { source: 'browser', id: runReviewId(runId), summary: `Approve ${count} browser step${count === 1 ? '' : 's'} of a workflow.`, targets: [], voice: true, tap: true }
}
export class WorkflowStore {
  /** The shared approval group, set by the app. */
  group?: ApprovalGroup
  /** Outcomes are told to the model (outcomes.ts), set by the app. */
  outcomes?: Outcomes
  readonly groupActions: MemberActions = {
    approve: async (member, via) => { if (member.source === 'workflow') await this.doSave(member.id, via); else await this.doApprove(member.id.replace(/^run:/, ''), via) },
    reject: async (member, via = 'card') => { if (member.source === 'workflow') await this.doDiscard(member.id, via); else await this.doReject(member.id.replace(/^run:/, ''), via) },
  }
  /** A draft the user can save joins the approval group and the model gets the question to ask. */
  private draftReview(draftId: string): object {
    const view = this.state.drafts[draftId]
    if (!view || view.errors.length) return {}
    this.group?.add(draftMember(view)); this.outcomes?.track('workflow', draftId)
    return reviewFields(confirmPrompt('workflowSave', { name: view.definition.name }))
  }
  /** A run waiting for approval of its browser steps. */
  private runReview(run: WorkflowRun): object {
    const review = this.state.reviews[run.id]
    if (run.waiting?.status !== 'waiting_approval' || !review) return {}
    const member = runReviewMember(run.id, review); this.group?.add(member)
    return reviewFields(confirmPrompt('single', { summary: member.summary }))
  }
  private state: WorkflowState = { workflows: [], drafts: {}, runs: {}, reviews: {}, documents: [], saved: {}, busy: false, error: '' }
  private listeners = new Set<() => void>()
  private timer?: ReturnType<typeof setInterval>
  private generation = 0
  private polling = false
  private devicePaths = new Set<string>()
  private shownCards = new Set<string>()
  constructor(private user: User, private cards: TaskCardStore, private device?: DeviceRunner) {}
  snapshot = () => this.state
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  private emit(patch: Partial<WorkflowState>) { this.state = { ...this.state, ...patch }; this.listeners.forEach(listener => listener()) }
  private current(generation = this.generation) { if (generation !== this.generation || accountAuth.currentUser?.uid !== this.user.uid) throw Error('The Orbit account changed. Sign in again to use workflows.') }
  private async request(path: string, body?: object, retry = true, prefix = '/workflows'): Promise<any> {
    const generation = this.generation; this.current(generation)
    const token = await this.user.getIdToken(!retry); this.current(generation)
    const abort = new AbortController(), timeout = setTimeout(() => abort.abort(), 60_000)
    try {
      const response = await fetch(service.web + prefix + path, { method: body ? 'POST' : 'GET', headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
        body: body ? JSON.stringify(body) : undefined, signal: abort.signal, cache: 'no-store', redirect: 'error' })
      this.current(generation)
      const value = await response.json()
      if (response.status === 401 && retry) return this.request(path, body, false, prefix)
      if (!response.ok) { const error = Error(value.detail?.message || 'The workflow request failed. Check the card before retrying.') as Error & { detail?: unknown }; error.detail = value.detail; throw error }
      return value
    } finally { clearTimeout(timeout) }
  }
  start() {
    clearInterval(this.timer)
    this.timer = setInterval(() => { if (typeof document === 'undefined' || !document.hidden) void this.poll() }, 2000)
  }
  stop() { ++this.generation; clearInterval(this.timer); this.devicePaths.clear(); this.shownCards.clear(); this.emit({ workflows: [], drafts: {}, runs: {}, reviews: {}, documents: [], saved: {}, busy: false, error: '' }) }

  // ----- projection onto trusted cards (the assistant can't create these kinds) -----
  /** The card always shows the owner-only view, whose digest is what Save binds to. Model views carry no digest, so it's fetched. */
  private async keepDraft(draft: WorkflowDraft, show = true) {
    const view: WorkflowDraft = draft.digest ? draft : await this.request(`/drafts/${draft.id}`)
    this.emit({ drafts: { ...this.state.drafts, [view.id]: view } })
    if (show) this.cards.recordWorkflow('draft', view.id, `Save workflow: ${view.definition.name}`, view.errors.length ? 'needs_review' : 'ready')
  }
  private async keepRun(run: WorkflowRun, show = true) {
    this.emit({ runs: { ...this.state.runs, [run.id]: run } })
    this.cards.recordWorkflow('run', run.id, run.workflow, run.status, show)
    for (const card of run.cards || []) {
      const key = `${run.id}:${card.path}`
      if (this.shownCards.has(key)) continue
      this.shownCards.add(key)
      this.cards.present({ kind: card.kind, title: card.title, body: card.body, ...(card.kind === 'checklist' ? { items: card.items } : {}), ...(card.kind === 'chart' ? { chart: card.chart } : {}) })
    }
    if (run.waiting?.status === 'waiting_approval') await this.loadReview(run)
  }
  private async loadReview(run: WorkflowRun) {
    const waiting = run.waiting!
    try {
      if (waiting.batch) {
        const batch = await this.request(`/batches/${waiting.batch}`, undefined, true, '/browser')
        this.emit({ reviews: { ...this.state.reviews, [run.id]: { batch, actions: batch.actions } } }); return
      }
      const actions = await Promise.all((waiting.actions || []).map(id => this.request(`/actions/${id}`, undefined, true, '/browser').then(value => value.action as BrowserAction)))
      this.emit({ reviews: { ...this.state.reviews, [run.id]: { actions } } })
    } catch { /* the next poll retries */ }
  }

  async poll() {
    if (this.polling) return
    const active = Object.values(this.state.runs).some(run => ACTIVE.has(run.status))
    if (!active) return
    this.polling = true; const generation = this.generation
    try {
      const value = await this.request('/runs'); this.current(generation)
      for (const run of value.runs as WorkflowRun[]) await this.keepRun(run, false)
      for (const run of Object.values(this.state.runs)) if (ACTIVE.has(run.status) && !value.runs.some((row: WorkflowRun) => row.id === run.id)) await this.keepRun(await this.request(`/runs/${run.id}`), false)
      await this.runDeviceSteps()
    } catch { /* keep the last known state; the card shows it */ }
    finally { this.polling = false }
  }
  /** Device steps run here with the same executor the assistant uses, and are never reported as new activity. */
  private async runDeviceSteps() {
    if (!this.device) return
    const value = await this.request('/device-steps')
    for (const step of value.steps as { runId: string; path: string; request: { tool: string; args: Record<string, unknown> } }[]) {
      const key = `${step.runId}:${step.path}`
      if (this.devicePaths.has(key) || step.request?.tool !== 'open_chrome') continue
      this.devicePaths.add(key)
      const result = await this.device(step.request.args) as { status?: string; error?: string }
      const status = ['requires_tap', 'opening', 'opened', 'ok'].includes(String(result.status)) ? String(result.status) : 'failed'
      await this.keepRun(await this.request(`/runs/${step.runId}/device-result`, { path: step.path, status, detail: truncate(String(result.error || ''), 300) }))
    }
  }

  /** Successful local actions the assistant performed, so a session can be saved as a workflow. Metadata only. */
  report(name: string, args: Record<string, unknown>, response: unknown) {
    const status = (response as { status?: string } | null)?.status
    let event: object | null = null
    if (name === 'show_task_card' && status === 'displayed' && ['note', 'checklist'].includes(String(args.kind))) event = { capability: 'cards', op: String(args.kind), args: { kind: args.kind, title: args.title, body: args.body, ...(Array.isArray(args.items) ? { items: args.items } : {}) } }
    if (name === 'open_chrome' && ['requires_tap', 'opening', 'opened', 'ok'].includes(String(status)) && ['open', 'search', 'new_tab', 'new_window', 'navigate'].includes(String(args.action))) event = { capability: 'device', op: 'open_chrome', args }
    if (event) void this.request('/trace', event).catch(() => {})
  }

  // ----- the assistant's tool -----
  async tool(args: Record<string, unknown>): Promise<object> {
    try {
      if (Object.keys(args).some(key => !(MODEL_FIELDS as readonly string[]).includes(key))) throw Error('Unsupported workflow field. Saving, approving and choosing happen only on Orbit’s cards.')
      // A yes saves the draft before the model's next call reaches here. Asking about that draft answers with the fact, not "not available".
      const done = [args.draftId, args.runId].find(value => typeof value === 'string' && Object.hasOwn(this.state.saved, value)) as string | undefined
      if (done) return savedResult(this.state.saved[done])
      const operation = String(args.operation)
      if (!(workflowOperations as readonly string[]).includes(operation)) throw Error('Unsupported workflow operation. Saving, approving and choosing happen only on Orbit’s cards.')
      const text = (key: string, max = 200) => { const value = args[key]; if (typeof value !== 'string' || isBlank(value) || codePointLength(value.trim()) > max) throw Error(`Give ${({ name: 'a name', param: 'the value to fill in', path: 'the step', ref: 'the reference', workflow: 'the workflow' } as Record<string, string>)[key] ?? 'a value'} (up to ${max} characters).`); return value.trim() }
      const id = (key: string) => { const value = text(key, 64); if (!/^[0-9a-f-]{36}$/i.test(value)) throw Error(`${key} must be an Orbit ID.`); return value }
      if (operation === 'list') {
        const value = await this.request(''); this.emit({ workflows: value.workflows })
        return { status: 'ok', workflows: (value.workflows as Workflow[]).map(row => ({ name: row.name, description: row.description, parameters: row.parameters.filter(p => p.kind === 'public').map(p => p.name), lastRun: row.lastRun?.status ?? null })) }
      }
      if (operation === 'describe') return { status: 'ok', workflow: await this.request('/' + encodeURIComponent(text('workflow', 120))) }
      if (operation === 'draft_from_session') {
        const draft = await this.request('/drafts', { name: text('name', 80) }); await this.keepDraft(draft)
        return { status: 'draft', draft: modelDraft(draft), note: 'Improve the draft with update_draft before asking. It is not saved yet.', ...this.draftReview(draft.id) }
      }
      if (operation === 'update_draft') {
        const draftId = id('draftId'), changes = json(args.changesJson, null)
        if (!Array.isArray(changes) || !changes.length) throw Error('changesJson must be a JSON list of changes.')
        const known = this.state.drafts[draftId] ?? await this.request(`/drafts/${draftId}`)
        try {
          const draft = await this.request(`/drafts/${draftId}/changes`, { expectedRevision: known.revision, changes }); await this.keepDraft(draft)
          return { status: 'draft', draft: modelDraft(draft), ...this.draftReview(draft.id) }
        } catch (error) {
          const detail = (error as { detail?: { code?: string; current?: WorkflowDraft } }).detail
          if (detail?.code === 'revision_conflict' && detail.current) { await this.keepDraft(detail.current); return { status: 'conflict', draft: modelDraft(detail.current), error: (error as Error).message } }
          throw error
        }
      }
      if (operation === 'run') {
        const params = json(args.paramsJson, {})
        if (!params || typeof params !== 'object' || Array.isArray(params)) throw Error('The workflow values must be a JSON object of public values.')
        const value = await this.request('/runs/start', { workflow: text('workflow', 120), params: Object.fromEntries(Object.entries(params).map(([k, v]) => [k, String(v)])), timezone: timezone(), operationId: crypto.randomUUID() })
        await this.keepRun(value.run); this.start()
        return { status: value.status, run: value.run }
      }
      const runId = id('runId')
      let run: WorkflowRun
      if (operation === 'status') run = await this.request(`/runs/${runId}`)
      else if (operation === 'step_done') run = await this.request(`/runs/${runId}/step-done`, { path: text('path'), output: json(args.outputJson, null), operationId: crypto.randomUUID() })
      else if (operation === 'answer') run = await this.request(`/runs/${runId}/answer`, { param: text('param', 32), value: typeof args.value === 'string' ? truncate(args.value, 2000) : '' })
      else if (operation === 'guide') run = await this.request(`/runs/${runId}/guide`, { path: text('path'), ref: text('ref', 16) })
      else run = await this.request(`/runs/${runId}/cancel`, {})
      await this.keepRun(run)
      return { status: 'ok', run, ...this.runReview(run) }
    } catch (error) {
      const detail = (error as { detail?: { code?: string; candidates?: unknown } }).detail
      return { status: 'error', error: plainMessage(error, 'The workflow request failed.'), ...(detail?.code ? { code: detail.code } : {}), ...(detail?.candidates ? { candidates: detail.candidates } : {}) }
    }
  }

  // ----- card controls (never reachable from the assistant) -----
  private async perform(task: () => Promise<unknown>) {
    if (this.state.busy) return
    const generation = this.generation; this.emit({ busy: true, error: '' })
    try { await task() }
    catch (error) { if (generation === this.generation) this.emit({ error: plainMessage(error, 'The workflow request failed. Check the card before retrying.') }) }
    finally { if (generation === this.generation) this.emit({ busy: false }) }
  }
  async refresh() {
    await this.perform(async () => {
      const [workflows, documents] = await Promise.all([this.request(''), this.request('/documents')])
      this.emit({ workflows: workflows.workflows, documents: documents.documents })
      this.cards.recordWorkflow('list', 'all', 'Saved workflows', 'ready', true)
    })
  }
  openDraft(draftId: string) { return this.perform(async () => this.keepDraft(await this.request(`/drafts/${draftId}`))) }
  editDraft(draftId: string, changes: object[]) {
    return this.perform(async () => {
      const draft = this.state.drafts[draftId] ?? await this.request(`/drafts/${draftId}`)
      await this.keepDraft(await this.request(`/drafts/${draftId}/edit`, { expectedRevision: draft.revision, changes }))
    })
  }
  /** Save binds to the digest of the version shown on the card, fetched fresh from the owner-only view. */
  saveDraft(draftId: string, via: Via = 'card') { return this.perform(() => this.doSave(draftId, via)) }
  private async doSave(draftId: string, via: Via) {
    const shown = this.state.drafts[draftId]
    if (!shown?.digest) throw Error('Open the draft card first.')
    if (shown.errors.length) throw Error('Fix the listed problems before saving.')
    try { await this.request(`/drafts/${draftId}/save`, { digest: shown.digest, via }) }
    catch (error) { await this.keepDraft(await this.request(`/drafts/${draftId}`)); throw error }
    const drafts = { ...this.state.drafts }; delete drafts[draftId]
    const name = shown.definition.name
    this.emit({ drafts, saved: { ...this.state.saved, [draftId]: name } }); this.cards.recordWorkflow('draft', draftId, 'Workflow saved', 'saved')
    this.group?.settle('workflow', draftId, 'done'); this.outcomes?.update('workflow', draftId, 'succeeded', savedSummary(name))
    this.emit({ workflows: (await this.request('')).workflows })
  }
  discardDraft(draftId: string, via: Via = 'card') { return this.perform(() => this.doDiscard(draftId, via)) }
  private async doDiscard(draftId: string, via: Via) { await this.request(`/drafts/${draftId}/discard`, { via }); const name = this.state.drafts[draftId]?.definition.name ?? ''; const drafts = { ...this.state.drafts }; delete drafts[draftId]; this.emit({ drafts }); this.group?.settle('workflow', draftId, 'rejected'); this.outcomes?.update('workflow', draftId, 'rejected', `Save the workflow “${name}”.`); this.cards.dismiss(`workflow-draft:${draftId}`) }
  runWorkflow(workflowId: string) {
    return this.perform(async () => { const value = await this.request('/runs/start', { workflow: workflowId, params: {}, timezone: timezone(), operationId: crypto.randomUUID() }); await this.keepRun(value.run); this.start() })
  }
  private runAction(runId: string, path: string, body: object = {}) { return this.perform(async () => { await this.keepRun(await this.request(`/runs/${runId}/${path}`, body)); this.start() }) }
  values(runId: string, values: Record<string, string>) { return this.runAction(runId, 'values', { values }) }
  choose(runId: string, path: string, indices: number[]) { return this.runAction(runId, 'choose', { path, indices }) }
  resume(runId: string) { return this.runAction(runId, 'continue') }
  skipItem(runId: string) { return this.runAction(runId, 'skip-item') }
  cancel(runId: string) { return this.runAction(runId, 'cancel') }
  /** Approves exactly what the card shows: the batch digest, or each action's own digest. */
  approve(runId: string, via: Via = 'card') { return this.perform(() => this.doApprove(runId, via)) }
  private async doApprove(runId: string, via: Via) {
    const review = this.state.reviews[runId]
    if (!review) throw Error('Load the review first.')
    if (review.batch) await this.request(`/batches/${review.batch.id}/approve`, { digest: review.batch.digest, via }, true, '/browser')
    else for (const action of review.actions) await this.request(`/actions/${action.id}/approve`, { digest: action.digest, via }, true, '/browser')
    const reviews = { ...this.state.reviews }; delete reviews[runId]; this.emit({ reviews })
    this.group?.settle('browser', runReviewId(runId), 'done')
    await this.keepRun(await this.request(`/runs/${runId}`))
  }
  reject(runId: string, via: Via = 'card') { return this.perform(() => this.doReject(runId, via)) }
  private async doReject(runId: string, via: Via) {
    const review = this.state.reviews[runId]
    if (review?.batch) await this.request(`/batches/${review.batch.id}/reject`, { via }, true, '/browser')
    else for (const action of review?.actions || []) await this.request(`/actions/${action.id}/reject`, { via }, true, '/browser')
    const reviews = { ...this.state.reviews }; delete reviews[runId]; this.emit({ reviews })
    this.group?.settle('browser', runReviewId(runId), 'rejected')
    await this.keepRun(await this.request(`/runs/${runId}`))
  }
  /** Stores a file for attach steps. Files stay on the Orbit server for this account. */
  addDocument(file: { name: string; type: string; size: number; arrayBuffer(): Promise<ArrayBuffer> }) {
    return this.perform(async () => {
      if (!Object.hasOwn(settings.documentTypes, file.type)) throw Error('Store a PDF, DOCX, PNG or JPEG file.')
      if (file.size > settings.limits.documentBytes) throw Error('Files can be at most 5 MB.')
      const bytes = new Uint8Array(await file.arrayBuffer()); let binary = ''
      for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
      await this.request('/documents', { name: file.name, mime: file.type, data: btoa(binary) })
      this.emit({ documents: (await this.request('/documents')).documents })
    })
  }
}
