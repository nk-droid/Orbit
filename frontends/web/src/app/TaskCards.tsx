import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useSyncExternalStore, type CSSProperties, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react'
const ChartCard = lazy(() => import('./ChartCard'))
import { GoogleAccountsCard, WorkspaceActionCard } from './WorkspaceCard'
import { NotionAccountsCard, NotionListCard, NotionPageCard, NotionPagesCard, NotionReviewCard } from './NotionCards'
import { PendingChangesCard } from './PendingChangesCard'
import type { ApprovalGroup } from '../lib/approval-group'
import type { NotionStore } from '../lib/notion'
import { GitHubAccountsCard, GitHubCodeCard, GitHubItemCard, GitHubListCard, GitHubReviewCard } from './GitHubCards'
import type { GitHubStore } from '../lib/github'
import BrowserSessionCard from './BrowserSessionCard'
import { WorkflowDraftCard, WorkflowListCard, WorkflowRunCard } from './WorkflowCards'
import type { WorkflowStore } from '../lib/workflows'
import type { WorkspaceStore } from '../lib/workspace'
import type { BrowserSessionStore } from '../lib/browser-session'
import TaskPlanCard from './TaskPlanCard'
import { MemoryCard, type MemoryActions } from './MemoryCards'
import type { MemoryStore } from '../lib/memory'
import { ChatMessagesCard, MailListCard, MailThreadCard, MapsResultCard, MapsSourcesFooter } from './GoogleCards'
import { SourceBadge } from './HybridActions'
import type { TaskStore } from '../lib/tasks'
import { useState } from 'react'
import { deviceTimezone, reminderTime, type Reminder, type ReminderStore } from '../lib/reminders'
import { cardNeedsAttention, type TaskCard, type TaskCardStore } from '../lib/task-cards'
import type { Box, Orb } from '../lib/card-layout'
import animation from '../../../../shared/config/card-layout.json'
import { LightText } from './RichText'

const motion = animation.animation
const batch = { at: 0, count: 0 }

/** A card's place on the stage. It pops out from behind the orb when it mounts, then glides between places.
 * Each card is independent: pressing it brings it to the front, and dragging its header moves it anywhere on the stage. */
function StageSlot({ id, rect, z, orb, draggable, onRaise, onMove, children }: { id: string; rect: Box | null; z: number; orb: Orb; draggable: boolean; onRaise: () => void; onMove: (x: number, y: number) => void; children: ReactNode }) {
  const [entered, setEntered] = useState(false), [settled, setSettled] = useState(false)
  const [drag, setDrag] = useState<{ dx: number; dy: number } | null>(null)
  const pointer = useRef<{ id: number; x: number; y: number; dx: number; dy: number; moving: boolean } | null>(null)
  const delay = useRef(0)
  if (batch.at === 0 || Date.now() - batch.at > 80) batch.count = 0
  if (!entered && delay.current === 0) { delay.current = Math.min(batch.count, motion.staggerMax - 1) * motion.staggerMs; batch.count++; batch.at = Date.now() }
  useLayoutEffect(() => {
    const frame = requestAnimationFrame(() => setEntered(true))
    const timer = setTimeout(() => setSettled(true), motion.popMs + delay.current + 40)
    return () => { cancelAnimationFrame(frame); clearTimeout(timer) }
  }, [])
  if (!rect) return <div className="task-card-slot" hidden>{children}</div>
  const scale = motion.startScale, start = !entered
  const x = rect.x + (drag?.dx ?? 0), y = rect.y + (drag?.dy ?? 0)
  const style: CSSProperties = { width: rect.w, height: rect.h, zIndex: z, opacity: start ? 0 : 1,
    transform: start ? `translate(${orb.x - rect.w * scale / 2}px, ${orb.y - rect.h * scale / 2}px) scale(${scale})` : `translate(${x}px, ${y}px)`,
    transitionDuration: drag ? '0ms' : settled ? `${motion.shiftMs}ms` : `${motion.popMs}ms`, transitionDelay: settled || drag ? '0ms' : `${delay.current}ms` }
  function down(event: ReactPointerEvent<HTMLDivElement>) {
    onRaise()
    const target = event.target as Element
    if (!draggable || event.button !== 0 || !target.closest('.task-card > header') || target.closest('button, a, input, select, textarea, label')) return
    pointer.current = { id: event.pointerId, x: event.clientX, y: event.clientY, dx: 0, dy: 0, moving: false }
    try { event.currentTarget.setPointerCapture(event.pointerId) } catch { /* a synthetic pointer has no capture; moves still reach the card */ }
  }
  function moveTo(event: ReactPointerEvent<HTMLDivElement>) {
    const p = pointer.current
    if (!p || p.id !== event.pointerId) return
    const dx = event.clientX - p.x, dy = event.clientY - p.y
    if (!p.moving && Math.hypot(dx, dy) < motion.dragThreshold) return
    p.moving = true; p.dx = dx; p.dy = dy; event.preventDefault(); setDrag({ dx, dy })
  }
  function up(event: ReactPointerEvent<HTMLDivElement>) {
    const p = pointer.current
    if (!p || p.id !== event.pointerId) return
    pointer.current = null
    if (p.moving && event.type === 'pointerup') onMove(rect!.x + p.dx, rect!.y + p.dy)
    setDrag(null)
  }
  return <div className={`task-card-slot${draggable ? ' is-draggable' : ''}${drag ? ' is-dragging' : ''}`} data-slot-for={id} style={style} onPointerDown={down} onPointerMove={moveTo} onPointerUp={up} onPointerCancel={up}>
    {children}
  </div>
}

/** A card that just left the stage shrinks into the orb, then is removed. */
function Ghost({ rect, orb, title }: { rect: Box; orb: Orb; title: string }) {
  return <div className="task-card-ghost" aria-hidden="true" style={{ left: rect.x, top: rect.y, width: rect.w, height: rect.h, '--to-x': `${orb.x - rect.x - rect.w / 2}px`, '--to-y': `${orb.y - rect.y - rect.h / 2}px`, animationDuration: `${motion.closeMs}ms` } as CSSProperties}><span>{title}</span></div>
}

export default function TaskCards({ cards, store, reminders, workspace, notion, github, group, browse, workflows, tasks, memory, memoryActions, onSources, stopVoice, stage = false, children }: { cards: TaskCard[]; store: TaskCardStore; reminders: ReminderStore; workspace?: WorkspaceStore; notion?: NotionStore; github?: GitHubStore; group?: ApprovalGroup; browse?: BrowserSessionStore; workflows?: WorkflowStore; tasks?: TaskStore; memory?: MemoryStore; memoryActions?: MemoryActions; onSources?: () => void; stopVoice: () => void; stage?: boolean; children?: ReactNode }) {
  const [error, setError] = useState('')
  const view = useSyncExternalStore(store.subscribe, store.deckView)
  const maximized = view.maximized ? cards.find(card => card.id === view.maximized) : undefined
  const layout = useSyncExternalStore(store.subscribe, store.layoutState)
  const placed = new Map(layout.placements.map(p => [p.id, p]))
  // Stage mode keeps every visible card mounted; reading and Tab order follow recency, newest first.
  const shown = stage ? [...cards].sort((a, b) => (placed.get(b.id)?.z ?? 0) - (placed.get(a.id)?.z ?? 0)) : maximized ? [maximized] : [...cards].reverse()
  const known = useRef(new Map<string, { rect: Box; title: string }>())
  const [ghosts, setGhosts] = useState<{ id: string; rect: Box; title: string }[]>([])
  const [announcement, setAnnouncement] = useState('')
  const announced = useRef(new Set<string>())
  useEffect(() => {
    if (!stage) return
    const now = new Map<string, { rect: Box; title: string }>()
    for (const card of cards) { const rect = placed.get(card.id)?.rect; if (rect) now.set(card.id, { rect, title: card.title }) }
    const gone = [...known.current].filter(([id]) => !cards.some(card => card.id === id))
    if (gone.length) {
      setGhosts(current => [...current, ...gone.map(([id, value]) => ({ id: `${id}:${Date.now()}`, ...value }))])
      const ids = gone.map(([id]) => `${id}:`)
      setTimeout(() => setGhosts(current => current.filter(ghost => !ids.some(prefix => ghost.id.startsWith(prefix)))), motion.closeMs + 60)
    }
    known.current = now
    const fresh = cards.filter(card => !announced.current.has(card.id))
    if (fresh.length) { fresh.forEach(card => announced.current.add(card.id)); setAnnouncement(fresh.length === 1 ? `${fresh[0].title} card opened` : `${fresh.length} cards opened`) }
  }, [stage, cards, layout])
  useEffect(() => {
    if (!maximized) return
    const id = maximized.id
    const key = (event: KeyboardEvent) => { if (event.key === 'Escape') { event.preventDefault(); unmaximize(id) } }
    window.addEventListener('keydown', key)
    document.querySelector<HTMLElement>(`[data-card-id="${CSS.escape(id)}"] .task-card-body`)?.focus()
    return () => window.removeEventListener('keydown', key)
  }, [maximized?.id])
  /** Leaving maximized returns focus to that card's Maximize control. */
  function unmaximize(id: string) {
    store.unmaximize()
    setTimeout(() => document.querySelector<HTMLElement>(`[data-card-id="${CSS.escape(id)}"] .task-card-size`)?.focus(), 0)
  }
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
  return <section className={stage ? 'task-card-stage' : 'task-card-deck'} aria-label="Task cards">
    {children}
    {stage && <p className="sr-only" role="status" aria-live="polite">{announcement}</p>}
    {error && <p className="orbit-error" role="alert">{error}</p>}
    {stage && ghosts.map(ghost => <Ghost key={ghost.id} rect={ghost.rect} orb={layout.orb} title={ghost.title} />)}
    {maximized && cards.length > 1 && <p className="task-card-meta card-maximized-note">+{cards.length - 1} more card{cards.length === 2 ? '' : 's'} · press Esc or Restore size to see them</p>}
    {shown.map(card => {
      const rows = card.reminderIds.map(id => reminders.snapshot().items.find(item => item.id === id)).filter((item): item is Reminder => !!item)
      const status = card.workspace?.status || card.status
      const tone = card.kind === 'task' ? (['awaiting_approval', 'needs_attention'].includes(status || '') ? 'warm' : status === 'completed' ? 'ok' : ['expired', 'cancelled'].includes(status || '') ? 'alert' : 'accent') : ['pending', 'confirmation_required'].includes(status || '') && (card.kind === 'workspace' || card.kind === 'browser_session') ? 'warm' : (card.kind === 'notion_review' || card.kind === 'github_review' || card.kind === 'pending_changes') && ['pending', 'unknown'].includes(status || '') ? 'warm' : card.kind.startsWith('workflow') && ['waiting_user', 'waiting_approval', 'needs_review', 'paused'].includes(status || '') ? 'warm' : ['error', 'conflict', 'failed', 'unknown'].includes(status || '') ? 'alert' : ['succeeded', 'synced', 'completed', 'saved'].includes(status || '') ? 'ok' : 'accent'
      const big = card.id === view.maximized
      const place = placed.get(card.id)
      const article = <article className={`task-card${big ? ' is-maximized' : ''}`} data-tone={tone} data-card-id={card.id} key={card.id} aria-label={big ? `${card.title}, maximized` : card.title} role={big ? 'region' : undefined}>
        <header><span className="task-card-source" aria-hidden="true">{card.kind === 'chart' ? '▥' : card.kind === 'checklist' ? '✓' : card.kind.startsWith('reminder') ? '◷' : card.kind === 'google_accounts' ? 'G' : card.kind === 'workspace' ? '↗' : card.kind === 'browser_session' ? '◎' : card.kind.startsWith('workflow') ? '↻' : card.kind === 'task' ? '☑' : card.kind === 'places' || card.kind === 'route' || card.kind === 'weather' ? '⌖' : card.kind.startsWith('mail') ? '✉' : card.kind === 'chat_messages' ? '✎' : card.kind === 'memory' ? '◎' : card.kind.startsWith('notion') ? 'N' : card.kind.startsWith('github') ? '⌥' : '≡'}</span><div><p className="task-card-eyebrow">{card.kind === 'github_accounts' ? 'GitHub' : card.kind === 'github_review' ? 'GitHub · review before it changes' : card.kind.startsWith('github_') ? 'GitHub · untrusted content' : card.kind === 'notion_accounts' ? 'Notion' : card.kind === 'notion_review' ? 'Notion · review before it changes' : card.kind === 'notion_list' || card.kind === 'notion_page' || card.kind === 'notion_pages' ? 'Notion · untrusted content' : card.kind === 'pending_changes' ? 'Review before anything changes' : card.kind === 'places' || card.kind === 'route' || card.kind === 'weather' ? 'Google Maps' : card.kind === 'mail_list' || card.kind === 'mail_thread' ? 'Gmail · untrusted content' : card.kind === 'memory' ? 'Memory · all your devices' : card.kind === 'chat_messages' ? 'Google Chat · untrusted content' : card.kind === 'task' ? 'Task · continues on any of your devices' : card.kind === 'workflow_draft' ? 'Workflow draft · review before saving' : card.kind === 'workflow_run' ? 'Workflow run' : card.kind === 'workflows' ? 'Saved workflows' : card.kind === 'browser_session' ? 'Orbit browser · signed out, on Orbit’s server' : card.kind === 'workspace' || card.kind === 'google_accounts' ? 'Google Workspace' : card.kind === 'chart' ? 'Graph · this session' : card.kind === 'checklist' ? 'Suggested checklist · this session' : card.kind === 'note' ? 'Note · this session' : card.kind === 'browser' ? 'Browser request · this device' : card.kind === 'result' ? 'Action result' : 'Reminders'}</p><h2>{card.title}</h2></div>{cardNeedsAttention(card) && <span className="task-card-badge card-attention">Needs you</span>}<button className="task-card-dismiss task-card-size" aria-label={big ? `Restore ${card.title} to normal size` : `Maximize ${card.title}`} title={big ? 'Restore size (Esc)' : 'Maximize'} onClick={() => big ? unmaximize(card.id) : store.maximize(card.id)}>{big ? '⤡' : '⤢'}</button><button className="task-card-dismiss" aria-label={`Minimize ${card.title} card`} title="Send to background" onClick={() => store.minimize(card.id)}>−</button><button className="task-card-dismiss" aria-label={`Close ${card.title} card`} title="Close card" onClick={() => store.dismiss(card.id)}>×</button></header>
        <div className="task-card-body" tabIndex={big ? -1 : undefined}>
        {card.browser && <>
          <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{card.browser.body}</p>
          {card.browser.submitted ? <p role="status">Request handed off. Check Orbit or the new browser tab; page loading is not verified here.</p> : <div className="task-card-actions">
            {card.browser.href && <a className="browser-handoff" href={card.browser.href} onClick={() => { store.submittedBrowser(); stopVoice() }}>{card.browser.label}</a>}
            {card.browser.fallback && <a className="browser-handoff" href={card.browser.fallback} target="_blank" rel="noopener noreferrer" onClick={() => { store.submittedBrowser(); stopVoice() }}>Open in this browser</a>}
          </div>}
        </>}
        {browse && card.kind === 'browser_session' && <BrowserSessionCard store={browse} />}
        {workflows && card.kind === 'workflow_draft' && card.workflowRef && <WorkflowDraftCard store={workflows} draftId={card.workflowRef} />}
        {workflows && card.kind === 'workflow_run' && card.workflowRef && <WorkflowRunCard store={workflows} runId={card.workflowRef} />}
        {workflows && card.kind === 'workflows' && <WorkflowListCard store={workflows} />}
        {card.data && (card.kind === 'places' || card.kind === 'route' || card.kind === 'weather') && <MapsResultCard card={card.data as any} />}
        {card.data && card.kind === 'memory' && memory && memoryActions && <MemoryCard data={card.data} store={memory} actions={memoryActions} />}
        {card.data && card.kind === 'mail_list' && <MailListCard data={card.data} />}
        {card.data && card.kind === 'mail_thread' && <MailThreadCard data={card.data} />}
        {card.data && card.kind === 'chat_messages' && <ChatMessagesCard data={card.data} />}
        {card.data && card.kind === 'reminder_draft' && <ReminderDraftCard card={card} store={store} reminders={reminders} />}
        {tasks && card.kind === 'task' && card.taskRef && <TaskPlanCard store={tasks} taskId={card.taskRef} onShowReminder={id => store.recordReminder({ action: 'create' }, { status: 'synced', reminder: { id } }, reminders)} />}
        {workspace && card.kind === 'google_accounts' && <GoogleAccountsCard store={workspace} stopVoice={stopVoice} />}
        {notion && card.kind === 'notion_accounts' && <NotionAccountsCard store={notion} stopVoice={stopVoice} />}
        {notion && card.kind === 'notion_review' && card.notion && <NotionReviewCard key={card.notion.id} row={card.notion} store={notion} stopVoice={stopVoice} />}
        {card.data && card.kind === 'notion_list' && <NotionListCard data={card.data} stopVoice={stopVoice} />}
        {card.data && card.kind === 'notion_page' && <NotionPageCard data={card.data} stopVoice={stopVoice} />}
        {card.data && card.kind === 'notion_pages' && <NotionPagesCard data={card.data} stopVoice={stopVoice} />}
        {group && card.kind === 'pending_changes' && <PendingChangesCard group={group} />}
        {github && card.kind === 'github_accounts' && <GitHubAccountsCard store={github} stopVoice={stopVoice} />}
        {github && card.kind === 'github_review' && card.github && <GitHubReviewCard key={card.github.id} row={card.github} store={github} stopVoice={stopVoice} />}
        {card.data && card.kind === 'github_list' && <GitHubListCard data={card.data} stopVoice={stopVoice} />}
        {card.data && card.kind === 'github_item' && <GitHubItemCard data={card.data} stopVoice={stopVoice} />}
        {card.data && card.kind === 'github_code' && <GitHubCodeCard data={card.data} stopVoice={stopVoice} />}
        {workspace && card.kind === 'workspace' && card.workspace && <WorkspaceActionCard key={card.workspace.confirmation?.challengeId || card.id} row={card.workspace} store={workspace} stopVoice={stopVoice} />}
        {card.body && (['note', 'checklist', 'chart'].includes(card.kind) ? <LightText text={card.body} /> : <p className={card.status === 'error' || card.status === 'conflict' ? 'orbit-error' : ''}>{card.body}</p>)}
        {card.kind === 'chart' && card.chart && <Suspense fallback={<p role="status">Loading graph…</p>}><ChartCard chart={card.chart} expanded={big} /></Suspense>}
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
        {card.data && (card.kind === 'places' || card.kind === 'route' || card.kind === 'weather') && <MapsSourcesFooter card={card.data as any} onSources={onSources} />}
      </article>
      return stage ? <StageSlot key={card.id} id={card.id} rect={place?.hidden ? null : place?.rect ?? null} z={place?.z ?? 1} orb={layout.orb} draggable={layout.maximized === null} onRaise={() => store.raise(card.id)} onMove={(x, y) => store.move(card.id, x, y)}>{article}</StageSlot> : article
    })}
  </section>
}

/** Undo for the last close, and deck notices. Mounted even when no card is visible. */
export function CardUndo({ store }: { store: TaskCardStore }) {
  const view = useSyncExternalStore(store.subscribe, store.deckView)
  return <div className="card-undo-region" role="status" aria-live="polite">{(view.undo || view.notice) && <div className="card-undo">
      <span>{view.undo ? view.undo.count > 1 ? `Closed ${view.undo.count} cards` : `Closed ‘${view.undo.title}’` : view.notice}</span>
      {view.undo ? <button onClick={() => store.undo()}>Undo</button> : <button className="icon-button sm" aria-label="Dismiss notice" onClick={() => store.clearNotice()}>×</button>}
    </div>}</div>
}

export function TaskCardShelf({ cards, store }: { cards: TaskCard[]; store: TaskCardStore }) {
  const background = cards.filter(card => card.minimized)
  const waiting = background.filter(cardNeedsAttention).length
  return background.length ? <aside className="task-card-shelf" aria-label="Background task cards"><span>In background · {background.length}{waiting ? ` · ${waiting} need${waiting === 1 ? 's' : ''} you` : ''}</span>
    {background.map(card => <span className="task-card-chip" key={card.id}>
      <button onClick={() => store.restore(card.id)} aria-label={`Restore ${card.title} card${cardNeedsAttention(card) ? ', needs you' : ''}`}>{cardNeedsAttention(card) && <i className="card-attention-dot" aria-hidden="true" />}{card.title}<span aria-hidden="true">↗</span></button>
      <button className="task-card-chip-action" onClick={() => store.maximize(card.id)} aria-label={`Maximize ${card.title}`} title="Maximize">⤢</button>
      <button className="task-card-chip-action" onClick={() => store.dismiss(card.id)} aria-label={`Close ${card.title} card`} title="Close">×</button>
    </span>)}
    {background.length > 1 && <button onClick={() => store.restoreAll()}>Restore all</button>}</aside> : null
}
/** A reminder read offline by this device's own model. Save queues it in the outbox; it isn't synced until Orbit reconnects. */
function ReminderDraftCard({ card, store, reminders }: { card: TaskCard; store: TaskCardStore; reminders: ReminderStore }) {
  const draft = card.data as { title: string; dueLocal?: string; delayMinutes?: number; localDueAt: string; source: 'on_device' }
  const [title, setTitle] = useState(draft.title), [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const saved = card.status === 'saved', row = card.reminderIds[0] ? reminders.snapshot().items.find(item => item.id === card.reminderIds[0]) : undefined
  const when = new Date(draft.localDueAt).toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
  if (card.status === 'discarded') return <p role="status">Discarded. Nothing was saved.</p>
  if (saved) return <p role="status">{reminders.snapshot().queue.some(op => op.id === row?.id) || !row ? 'Saved on this device. It will sync when Orbit reconnects.' : 'Saved and synced.'}</p>
  const save = () => { setBusy(true); setError(''); void reminders.tool({ action: 'create', title: title.trim(), ...(draft.delayMinutes ? { delayMinutes: draft.delayMinutes } : { dueLocal: draft.dueLocal }) }).then((result: any) => {
    if (result.status === 'error') { setError(result.error); return }
    store.settleReminderDraft(card.id, 'saved', result.reminder?.id)
  }).finally(() => setBusy(false)) }
  return <div className="reminder-draft">
    <p>Orbit can’t connect, so this device’s own model read your request. Check it before saving.</p>
    <label>Remind me to <input value={title} maxLength={80} onChange={event => setTitle(event.target.value)} /></label>
    <p><strong>{when}</strong> <SourceBadge source={draft.source} /></p>
    <div className="task-card-actions"><button disabled={busy || !title.trim()} onClick={save}>Save</button><button disabled={busy} onClick={() => store.settleReminderDraft(card.id, 'discarded')}>Discard</button></div>
    {error && <p className="orbit-error" role="alert">{error}</p>}
  </div>
}
