import { lazy, Suspense, type ReactNode } from 'react'
const ChartCard = lazy(() => import('./ChartCard'))
import { GoogleAccountsCard, WorkspaceActionCard } from './WorkspaceCard'
import type { WorkspaceStore } from '../lib/workspace'
import { useState } from 'react'
import { deviceTimezone, reminderTime, type Reminder, type ReminderStore } from '../lib/reminders'
import type { TaskCard, TaskCardStore } from '../lib/task-cards'

export default function TaskCards({ cards, store, reminders, workspace, stopVoice, children }: { cards: TaskCard[]; store: TaskCardStore; reminders: ReminderStore; workspace?: WorkspaceStore; stopVoice: () => void; children?: ReactNode }) {
  const [error, setError] = useState('')
  function change(action: 'complete' | 'snooze' | 'cancel' | 'reopen', item: Reminder) {
    try {
      reminders.enqueue(action, { id: item.id, revision: item.revision, ...(action === 'snooze' ? { dueAt: new Date(Date.now() + 600_000).toISOString(), timezone: deviceTimezone() } : {}) }); setError('')
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not update the reminder.') }
  }
  function reminderRow(item: Reminder, compact = false) {
    const queue = reminders.snapshot().queue.filter(op => op.id === item.id), conflict = queue.find(op => op.error)
    return <div className="task-reminder-row" key={item.id}>
      <div className="task-reminder-heading"><strong>{item.title}</strong><span className="task-card-badge">{conflict ? 'Needs review' : queue.length ? 'Sync pending' : item.status === 'pending' ? Date.parse(item.dueAt) <= Date.now() ? 'Overdue' : 'Upcoming' : item.status}</span></div>
      <p>{reminderTime(item)}</p>
      <p className="task-card-meta">{conflict?.error || (queue.length ? 'Saved on this device · awaiting sync' : reminders.snapshot().online ? 'Saved to your account' : 'Device copy · offline')}</p>
      <div className="task-card-actions">
        {conflict ? <button onClick={() => { try { reminders.discard(item.id); setError('') } catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not discard the change.') } }}>Use latest saved version</button> : item.status === 'pending' ? <>
          <button aria-label={`Complete ${item.title}`} onClick={() => change('complete', item)}>Done</button>
          {!compact && <><button onClick={() => change('snooze', item)}>Snooze 10 min</button><button onClick={() => change('cancel', item)}>Cancel reminder</button></>}
        </> : <button onClick={() => change('reopen', item)}>Reopen</button>}
      </div>
    </div>
  }
  return <section className="task-card-deck" aria-label="Task cards">
    {children}
    {error && <p className="orbit-error" role="alert">{error}</p>}
    {[...cards].reverse().map(card => {
      const rows = card.reminderIds.map(id => reminders.snapshot().items.find(item => item.id === id)).filter((item): item is Reminder => !!item)
      const status = card.workspace?.status || card.status
      const tone = ['pending', 'confirmation_required'].includes(status || '') && card.kind === 'workspace' ? 'warm' : ['error', 'conflict', 'failed', 'unknown'].includes(status || '') ? 'alert' : ['succeeded', 'synced'].includes(status || '') ? 'ok' : 'accent'
      return <article className="task-card" data-tone={tone} key={card.id} aria-label={card.title}>
        <header><span className="task-card-source" aria-hidden="true">{card.kind === 'chart' ? '▥' : card.kind === 'checklist' ? '✓' : card.kind.startsWith('reminder') ? '◷' : card.kind === 'google_accounts' ? 'G' : card.kind === 'workspace' ? '↗' : '≡'}</span><div><p className="task-card-eyebrow">{card.kind === 'workspace' || card.kind === 'google_accounts' ? 'Google Workspace' : card.kind === 'chart' ? 'Graph · this session' : card.kind === 'checklist' ? 'Suggested checklist · this session' : card.kind === 'note' ? 'Note · this session' : card.kind === 'browser' ? 'Browser request · this device' : card.kind === 'result' ? 'Action result' : 'Reminders'}</p><h2>{card.title}</h2></div><button className="task-card-dismiss" aria-label={`Minimize ${card.title} card`} title="Send to background" onClick={() => store.minimize(card.id)}>−</button><button className="task-card-dismiss" aria-label={`Dismiss ${card.title} card`} title="Dismiss card" onClick={() => store.dismiss(card.id)}>×</button></header>
        <div className="task-card-body">
        {card.browser && <>
          <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{card.browser.body}</p>
          {card.browser.submitted ? <p role="status">Request handed off. Check Orbit or the new browser tab; page loading is not verified here.</p> : <div className="task-card-actions">
            {card.browser.href && <a className="browser-handoff" href={card.browser.href} onClick={() => { store.submittedBrowser(); stopVoice() }}>{card.browser.label}</a>}
            {card.browser.fallback && <a className="browser-handoff" href={card.browser.fallback} target="_blank" rel="noopener noreferrer" onClick={() => { store.submittedBrowser(); stopVoice() }}>Open in this browser</a>}
          </div>}
        </>}
        {workspace && card.kind === 'google_accounts' && <GoogleAccountsCard store={workspace} stopVoice={stopVoice} />}
        {workspace && card.kind === 'workspace' && card.workspace && <WorkspaceActionCard key={card.workspace.confirmation?.challengeId || card.id} row={card.workspace} store={workspace} stopVoice={stopVoice} />}
        {card.body && <p className={card.status === 'error' || card.status === 'conflict' ? 'orbit-error' : ''}>{card.body}</p>}
        {card.kind === 'chart' && card.chart && <Suspense fallback={<p role="status">Loading graph…</p>}><ChartCard chart={card.chart} /></Suspense>}
        {card.kind === 'checklist' && <ul className="task-checklist">{card.items.map((text, index) => <li key={index}><label><input type="checkbox" checked={card.checked.includes(index)} onChange={() => store.toggle(card.id, index)} /><span className={card.checked.includes(index) ? 'checked' : ''}>{text}</span></label></li>)}</ul>}
        {card.kind === 'checklist' && <p className="task-card-meta">{card.checked.length} of {card.items.length} checked · this session</p>}
        {(card.kind === 'reminder' || card.kind === 'reminder_list') && <>
          {card.kind === 'reminder_list' && <p className="task-card-meta">{card.status === 'synced' && reminders.snapshot().online && !reminders.snapshot().queue.length ? 'Account snapshot' : 'Device cache'}</p>}
          <div className="task-reminder-list">{rows.map(item => reminderRow(item, card.kind === 'reminder_list'))}</div>
          {!rows.length && card.kind === 'reminder' && <p className="task-card-meta">This reminder is no longer in this device’s current view.</p>}
          {<p className="task-card-meta">{'Notification' in window && Notification.permission === 'granted' ? 'Browser alerts on while Orbit stays open.' : 'Browser alerts off · enable notifications in the menu.'}</p>}
          {card.nextOffset !== undefined && <button className="task-card-next" disabled={reminders.snapshot().syncing} onClick={() => { void (async () => {
            const args = { action: 'list', includeHistory: card.includeHistory, offset: card.nextOffset }
            const result = await reminders.tool(args); store.recordReminder(args, result, reminders)
          })() }}>Next page</button>}
        </>}
        </div>
      </article>
    })}
  </section>
}

export function TaskCardShelf({ cards, store }: { cards: TaskCard[]; store: TaskCardStore }) {
  const background = cards.filter(card => card.minimized)
  return background.length ? <aside className="task-card-shelf" aria-label="Background task cards"><span>In background · {background.length}</span>{background.map(card => <button key={card.id} onClick={() => store.restore(card.id)} aria-label={`Restore ${card.title} card`}>{card.title}<span aria-hidden="true">↗</span></button>)}</aside> : null
}
