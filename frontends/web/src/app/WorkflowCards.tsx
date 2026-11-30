import { useState, useSyncExternalStore } from 'react'
import { describeAction } from '../lib/browser-session'
import { describeStep, effectLabels, flatSteps, statusLabels, type WorkflowRun, type WorkflowStore } from '../lib/workflows'
import { WorkflowNameSuggestion } from './HybridActions'

/** Review a draft: every capability, site and approval mark is listed before Save. Only this card can save. */
export function WorkflowDraftCard({ store, draftId }: { store: WorkflowStore; draftId: string }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const draft = state.drafts[draftId]
  const [values, setValues] = useState<Record<string, string>>({})
  if (!draft && state.saved[draftId]) return <div className="workflow-card"><p className="task-card-meta">Saved. Say “run {state.saved[draftId]}” to use it.</p></div>
  if (!draft) return <div className="workflow-card"><p className="task-card-meta">This draft is no longer open.</p><button onClick={() => { void store.openDraft(draftId) }}>Reload draft</button></div>
  const definition = draft.definition
  const effects = Object.fromEntries(draft.effects.map(row => [row.id, row.effect]))
  return <div className="workflow-card">
    <WorkflowNameSuggestion busy={state.busy} steps={flatSteps(definition.steps).map(step => describeStep(step))}
      onApply={(name, description) => { void store.editDraft(draftId, [{ op: 'set_meta', name, description }]) }} />
    <p className="task-card-meta">Uses {definition.scope.capabilities.join(', ') || 'nothing yet'}{definition.scope.sites.length ? `, sites: ${definition.scope.sites.join(', ')}` : ''}{definition.scope.connections.length ? `, Google accounts: ${definition.scope.connections.length}` : ''}</p>
    <ol className="workflow-steps">{flatSteps(definition.steps).map(step => <li key={step.id}>
      <span>{describeStep(step)}</span>{effects[step.id] && <b className={`workflow-effect effect-${effects[step.id]}`}>, {effectLabels[effects[step.id]] || effects[step.id]}</b>}
      {effects[step.id] === 'consequential' && step.kind === 'step' && <button disabled={state.busy} onClick={() => { void store.editDraft(draftId, [{ op: 'unmark_consequential', stepId: step.id }]) }}>Don’t ask each time</button>}
    </li>)}</ol>
    {definition.parameters.length > 0 && <section aria-label="Workflow inputs"><p className="task-card-meta">Inputs</p>{definition.parameters.map(param => <p key={param.name} className="task-card-meta">
      {param.label}, {param.kind === 'private' ? (draft.private.find(row => row.name === param.name)?.set ? 'private, saved encrypted' : 'private, asked each run') : param.type === 'document' ? (param.default ? 'stored file chosen' : 'choose a file') : param.default ? `default “${param.default}”` : 'asked each run'}
      {param.kind === 'private' && <>{' '}<input type="password" autoComplete="off" aria-label={`Private value for ${param.label}`} value={values[param.name] || ''} onChange={event => setValues({ ...values, [param.name]: event.target.value })} />
        <button data-voice="off" disabled={state.busy || !values[param.name]} onClick={() => { void store.editDraft(draftId, [{ op: 'set_private_value', param: param.name, value: values[param.name] }]); setValues({ ...values, [param.name]: '' }) }}>Keep</button></>}
      {param.type === 'document' && <select aria-label={`File for ${param.label}`} value={param.default || ''} onChange={event => { void store.editDraft(draftId, [{ op: 'set_document', param: param.name, documentId: event.target.value }]) }}>
        <option value="">Choose a stored file</option>{state.documents.map(doc => <option key={doc.id} value={doc.id}>{doc.name}</option>)}</select>}
    </p>)}</section>}
    {!draft.privateStorage && draft.private.length > 0 && <p className="task-card-meta">This Orbit server has no data key, so private values are asked for on every run and never stored.</p>}
    {draft.errors.length > 0 && <ul className="orbit-error" role="alert">{draft.errors.map((error, index) => <li key={index}>{error}</li>)}</ul>}
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
    <div className="task-card-actions">
      <button className="primary" disabled={state.busy || draft.errors.length > 0} onClick={() => { void store.saveDraft(draftId) }}>Save workflow</button>
      <button disabled={state.busy} onClick={() => { void store.discardDraft(draftId) }}>Discard</button>
    </div>
    {draft.errors.length === 0 && <p className="task-card-meta">You can also say or type yes to save, or no to discard. Private values are only ever typed here.</p>}
  </div>
}

function RunWaiting({ store, run }: { store: WorkflowStore; run: WorkflowRun }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const [values, setValues] = useState<Record<string, string>>({})
  const [picked, setPicked] = useState<number[]>([])
  const waiting = run.waiting
  if (run.status === 'paused') return <div className="task-card-actions"><button className="primary" disabled={state.busy} onClick={() => { void store.resume(run.id) }}>Continue</button></div>
  if (!waiting) return null
  if (waiting.status === 'waiting_assistant') return <p className="task-card-meta">Orbit is working on: {waiting.instruction}</p>
  if (waiting.status === 'waiting_device') return <p className="task-card-meta">Waiting for this device to open Chrome. Tap the Chrome card if it asks.</p>
  if (waiting.status === 'waiting_approval') {
    const review = state.reviews[run.id]
    if (!review) return <p className="task-card-meta">Loading what needs your approval…</p>
    return <section className="browser-session-review" aria-label="Workflow step awaiting approval">
      {review.actions.map(action => <p key={action.id}><strong>{describeAction(action)}</strong> <span className="task-card-meta">on {action.origin || action.url}</span></p>)}
      <div className="task-card-actions">
        <button className="primary" disabled={state.busy} onClick={() => { void store.approve(run.id) }}>{review.batch ? 'Approve all' : 'Approve'}</button>
        <button disabled={state.busy} onClick={() => { void store.reject(run.id) }}>Reject</button>
      </div>
      <p className="task-card-meta">You can also say or type yes or no.</p>
    </section>
  }
  if (waiting.reason === 'values' || waiting.reason === 'ask') {
    const fields = waiting.reason === 'values' ? waiting.missing || [] : [{ name: waiting.param!, label: waiting.label!, kind: waiting.paramKind!, type: waiting.paramType! }]
    return <form className="workflow-values" onSubmit={event => { event.preventDefault(); void store.values(run.id, values); setValues({}) }}>
      {fields.map(field => <label key={field.name}>{field.label}{field.kind === 'private' ? ' (private)' : ''}
        {field.type === 'document' ? <select value={values[field.name] || ''} onChange={event => setValues({ ...values, [field.name]: event.target.value })}><option value="">Choose a stored file</option>{state.documents.map(doc => <option key={doc.id} value={doc.id}>{doc.name}</option>)}</select>
          : <input type={field.kind === 'private' ? 'password' : 'text'} autoComplete="off" value={values[field.name] || ''} onChange={event => setValues({ ...values, [field.name]: event.target.value })} />}</label>)}
      <button data-voice="off" className="primary" type="submit" disabled={state.busy || fields.some(field => !values[field.name])}>Continue</button>
    </form>
  }
  if (waiting.reason === 'choose') {
    const items = waiting.items || []
    const describe = (item: Record<string, unknown>) => String(item.title ?? item.name ?? item.url ?? Object.values(item)[0] ?? '')
    return <form onSubmit={event => { event.preventDefault(); void store.choose(run.id, waiting.path, picked); setPicked([]) }}>
      <p>{waiting.title}</p>
      <ul className="task-checklist">{items.map((item, index) => <li key={index}><label>
        <input type="checkbox" disabled={!!waiting.handled?.[String(index)]} checked={picked.includes(index)} onChange={() => setPicked(picked.includes(index) ? picked.filter(i => i !== index) : [...picked, index])} />
        <span>{describe(item)}{waiting.handled?.[String(index)] ? ', already handled' : ''}</span></label></li>)}</ul>
      <button type="submit" disabled={state.busy || picked.length < (waiting.min ?? 0) || picked.length > (waiting.max ?? items.length)}>Continue with {picked.length}</button>
    </form>
  }
  if (waiting.reason === 'needs_guidance') return <p className="task-card-meta">Orbit couldn’t find exactly one {waiting.role} named “{waiting.name}” ({waiting.candidates} found). Tell Orbit which one to use, or skip.</p>
  return null
}

export function WorkflowRunCard({ store, runId }: { store: WorkflowStore; runId: string }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const run = state.runs[runId]
  if (!run) return <p className="task-card-meta">This run isn’t loaded.</p>
  const active = !['completed', 'failed', 'cancelled'].includes(run.status)
  const inLoop = run.waiting?.path.includes('[')
  return <div className="workflow-card">
    <p className="task-card-meta">{statusLabels[run.status] || run.status}, version {run.version}{run.reason ? `, ${run.reason}` : ''}</p>
    {run.private.length > 0 && <p className="task-card-meta">Private values: {run.private.map(row => `${row.label} ${row.set ? '✓' : '—'}`).join(', ')}</p>}
    <RunWaiting store={store} run={run} />
    {run.steps.length > 0 && <details className="browser-session-log"><summary>Steps</summary><ol>{run.steps.map(step => <li key={step.path}>{step.path}, {String(step.status)}{step.error ? `, ${step.error}` : ''}</li>)}</ol></details>}
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
    {active && <div className="task-card-actions">
      {inLoop && <button disabled={state.busy} onClick={() => { void store.skipItem(run.id) }}>Skip this item</button>}
      <button disabled={state.busy} onClick={() => { void store.cancel(run.id) }}>Cancel run</button>
    </div>}
  </div>
}

export function WorkflowListCard({ store }: { store: WorkflowStore }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  return <div className="workflow-card">
    {state.workflows.length === 0 ? <p className="task-card-meta">No saved workflows yet. Do a task once, then ask Orbit to save it as a workflow.</p>
      : <ul className="workflow-list">{state.workflows.map(row => <li key={row.id}><strong>{row.name}</strong> <span className="task-card-meta">v{row.version}{row.lastRun ? `, last run ${statusLabels[row.lastRun.status] || row.lastRun.status}` : ''}</span>
        <button className="primary" disabled={state.busy} onClick={() => { void store.runWorkflow(row.id) }}>Run</button></li>)}</ul>}
    <label className="task-card-meta">Store a file for workflows (PDF, DOCX, PNG or JPEG, up to 5 MB) <input type="file" accept=".pdf,.docx,.png,.jpg,.jpeg" onChange={event => { const file = event.target.files?.[0]; if (file) void store.addDocument(file); event.target.value = '' }} /></label>
    {state.documents.length > 0 && <p className="task-card-meta">Stored files: {state.documents.map(doc => doc.name).join(', ')}</p>}
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
  </div>
}
