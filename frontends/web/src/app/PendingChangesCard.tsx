import { useState, useSyncExternalStore } from 'react'
import { GROUP, type ApprovalGroup, type GroupEntry } from '../lib/approval-group'
/**
 * Pending changes (spec: parallel-tools §4.5): the reviews the assistant prepared together. Approve all covers the changes
 * a tap can approve; the others keep their own confirmation. Each change's own card keeps its buttons. Same labels and
 * order on web, Android and macOS (shared/config/parallel.json `group`).
 */
const stateLabel: Record<GroupEntry['state'], string> = { pending: 'Waiting for you', approved: 'Approved', rejected: 'Rejected', failed: 'Failed', done: 'Decided' }
export function PendingChangesCard({ group }: { group: ApprovalGroup }) {
  const view = useSyncExternalStore(group.subscribe, group.view)
  const [busy, setBusy] = useState(false)
  const pending = view.entries.filter(entry => entry.state === 'pending')
  const run = (work: () => Promise<void>) => { setBusy(true); void work().finally(() => setBusy(false)) }
  return <div className="workspace-content pending-changes">
    <p className="task-card-meta">{GROUP.intro}</p>
    <ol>{view.entries.map(entry => <li key={`${entry.source}:${entry.id}`}>
      <span className="task-card-badge">{(GROUP.sources as Record<string, string>)[entry.source]}</span> <strong>{entry.summary}</strong>
      {entry.targets.length > 0 && <span className="task-card-meta"> · {entry.targets.slice(0, 3).join(', ')}</span>}
      <span className="task-card-meta"> · {stateLabel[entry.state]}</span>
      {entry.state === 'pending' && !entry.tap && <span className="task-card-meta"> · {GROUP.ownConfirmation}</span>}
      {entry.error && <p className="orbit-error">{entry.error}</p>}
    </li>)}</ol>
    {pending.length > 0 && <div className="task-card-actions">
      <button className="primary" disabled={busy || !pending.some(entry => entry.tap)} onClick={() => run(() => group.approveAll())}>{GROUP.approveAll}</button>
      <button disabled={busy} onClick={() => run(() => group.rejectAll())}>{GROUP.rejectAll}</button>
    </div>}
  </div>
}
