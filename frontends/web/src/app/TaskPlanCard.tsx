import { useState, useSyncExternalStore } from 'react'
import { deviceLabel, indicators, statusLabel, stepTime, type Task, type TaskStep, type TaskStore } from '../lib/tasks'
const stepWords: Record<string, string> = { planned: 'Planned', awaiting_approval: 'Waiting for approval', applying: 'Creating…', succeeded: 'Reminder created', failed: 'Not created', cancelled: 'Cancelled', done: 'Done', skipped: 'Skipped' }
function when(value: string | null) { return value ? new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : '' }
/** One task on every device: status, where it started, where it continues, who approved, and each step's real result. */
export default function TaskPlanCard({ store, taskId, onShowReminder }: { store: TaskStore; taskId: string; onShowReminder?: (reminderId: string) => void }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const [error, setError] = useState('')
  const task = state.tasks.find(row => row.id === taskId)
  if (!task) return <p className="task-card-meta">This task is no longer on this device.</p>
  const queued = state.outbox.filter(command => command.taskId === taskId)
  const failed = queued.find(command => command.error)
  const lines = indicators(task)
  const act = (run: () => unknown) => { try { run(); setError('') } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not do that.') } }
  const waiting = task.status === 'awaiting_approval' && task.approval?.decision === 'pending'
  const open = !['completed', 'cancelled', 'expired', 'executing'].includes(task.status)
  const reminders = task.steps.filter(step => step.kind === 'reminder.create' && step.status !== 'succeeded')
  const verb = (command: { type: string }) => command.type === 'approve' ? 'Approval' : command.type === 'reject' ? 'Rejection' : command.type === 'cancel' ? 'Cancel' : command.type === 'set_step' ? 'Your change' : command.type === 'focus' ? 'Continue here' : 'Your change'
  return <div className="task-plan" data-status={task.status}>
    <p className="task-plan-status"><b>{lines.label}</b>{task.summary ? ` · ${task.summary}` : ''}</p>
    <p className="task-card-meta task-plan-origin">{lines.origin}</p>
    {lines.focus && <p className="task-card-meta task-plan-focus">{task.focusDevice?.online && <i className="card-attention-dot" aria-hidden="true" />}{lines.focus}</p>}
    {lines.approval && task.approval?.decidedAt && <p className="task-card-meta task-plan-approval">{lines.approval} · {when(task.approval.decidedAt)}{task.approval.reason ? ` · “${task.approval.reason}”` : ''}</p>}
    {task.status === 'awaiting_approval' && task.approval?.decision === 'pending' && <p className="task-card-meta">Requested on {deviceLabel(task.approval.requestedByDevice)} · expires {when(task.approval.expiresAt)}</p>}
    <ol className="task-plan-steps">{task.steps.map((step: TaskStep) => <li key={step.id} data-status={step.status}>
      {step.kind === 'checklist'
        ? <label><input type="checkbox" checked={step.status === 'done'} disabled={!open || task.status === 'executing'} onChange={event => act(() => store.setStep(task.id, step.id, event.target.checked))} /><span className={step.status === 'done' ? 'checked' : ''}>{step.title}</span></label>
        : <div><strong>{step.title}</strong><span className="task-card-meta"> · {stepTime(step)}</span></div>}
      {step.kind === 'reminder.create' && <p className="task-card-meta task-plan-result">{stepWords[step.status] ?? step.status}{step.result?.error ? ` — ${step.result.error}` : ''}
        {step.status === 'succeeded' && step.result?.reminderId && onShowReminder && <> <button className="task-plan-link" onClick={() => onShowReminder(step.result!.reminderId!)}>Show reminder</button></>}</p>}
    </li>)}</ol>
    {waiting && reminders.length > 0 && <p className="task-plan-summary">Approving creates {reminders.length} reminder{reminders.length === 1 ? '' : 's'} on your account.</p>}
    {queued.length > 0 && !failed && <p className="task-card-meta" role="status">{state.online ? `${verb(queued[0])} is sending from this device…` : `${verb(queued[0])} is saved on this device and will send when Orbit is online.`}</p>}
    {failed?.error && <div role="alert"><p className="orbit-error">{failed.error.message}</p><button onClick={() => store.discard(task.id)}>Discard my change</button></div>}
    {!state.online && <p className="task-card-meta">Last confirmed {state.lastConfirmed ? when(state.lastConfirmed) : 'never'}.</p>}
    {error && <p className="orbit-error" role="alert">{error}</p>}
    <div className="task-card-actions">
      {waiting && <button className="task-plan-approve primary" disabled={queued.length > 0} onClick={() => act(() => store.approve(task.id))}>Approve</button>}
      {waiting && <button disabled={queued.length > 0} onClick={() => act(() => store.reject(task.id))}>Reject</button>}
      {open && !task.focusDevice?.current && <button disabled={queued.length > 0} onClick={() => act(() => store.continueHere(task.id))}>Continue here</button>}
      {open && <button disabled={queued.length > 0} onClick={() => act(() => store.cancel(task.id))}>Cancel task</button>}
    </div>
  </div>
}
export type { Task }
