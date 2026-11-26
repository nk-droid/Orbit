import { useEffect, useState, useSyncExternalStore } from 'react'
import { browserLabels, describeAction, safeWebURL, type BrowserSessionStore } from '../lib/browser-session'

function remaining(until: number, now: number) {
  const seconds = Math.max(0, Math.round(until - now / 1000))
  return seconds >= 60 ? `${Math.floor(seconds / 60)} min` : `${seconds} s`
}

export default function BrowserSessionCard({ store }: { store: BrowserSessionStore }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer) }, [])
  const session = state.session
  if (!session) return <div className="browser-session"><p>The Orbit browser is closed.</p>{state.error && <p className="orbit-error" role="alert">{state.error}</p>}</div>
  const pending = state.actions.filter(row => row.status === 'pending_approval')
  const recent = state.actions.filter(row => row.status !== 'pending_approval').slice(0, 4)
  const grant = session.grants.find(row => row.origin === session.origin)
  const link = safeWebURL(session.url)
  return <div className="browser-session">
    <p className="task-card-meta">{browserLabels[session.status] || session.status} · {session.origin || 'No page yet'}</p>
    {session.url && <p className="browser-session-url">{session.title ? `${session.title} — ` : ''}{session.url}</p>}
    {session.screenshot && <img className="browser-session-shot" src={session.screenshot} alt={`Latest view of ${session.url || 'the Orbit browser'}`} />}
    <p className="task-card-meta">{state.notice}</p>
    {pending.map(action => <section className="browser-session-review" key={action.id} aria-label={action.tool === 'dialog' ? 'The page is asking you to confirm' : 'Browser action awaiting approval'}>
      <strong>{describeAction(action)}</strong>
      <p className="task-card-meta">{action.tool === 'dialog' ? `Nothing else happens on ${action.origin || 'this page'} until you answer.` : `On ${action.origin || action.url}`} · expires in {remaining(action.expiresAt, now)} · or say or type yes or no</p>
      <div className="task-card-actions">
        <button className="primary" disabled={state.busy} onClick={() => { void store.approve(action) }}>{action.tool === 'dialog' ? 'Accept' : 'Approve'}</button>
        <button disabled={state.busy} onClick={() => { void store.reject(action) }}>{action.tool === 'dialog' ? 'Dismiss' : 'Reject'}</button>
      </div>
    </section>)}
    {session.screenshotRequested && !session.modelScreenshots && <section className="browser-session-review" aria-label="Orbit wants to see this page">
      <strong>Orbit wants to see this page</strong>
      <p className="task-card-meta">Screenshots of this signed-out browser would be sent to Gemini through Firebase AI Logic, only until you stop or the session ends. Your own screen and browser are never included. You can also say or type yes or no.</p>
      <div className="task-card-actions"><button disabled={state.busy} onClick={() => { void store.allowScreenshots(true) }}>Let Orbit see this browser</button><button disabled={state.busy} onClick={() => { void store.allowScreenshots(false) }}>Not now</button></div>
    </section>}
    {recent.map(action => <p className="task-card-meta" key={action.id}>{describeAction(action)} · <b>{browserLabels[action.status === 'failed' ? 'failed_action' : action.status === 'expired' ? 'expired_action' : action.status] || action.status}</b>{action.message ? ` · ${action.message}` : ''}</p>)}
    {session.log.length > 0 && <details className="browser-session-log"><summary>Steps</summary><ol>{session.log.slice(-5).map((row, index) => <li key={index}>{row.summary}</li>)}</ol></details>}
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
    <div className="task-card-actions">
      {session.origin && (grant ? <span className="task-card-meta">Clicks allowed on {session.origin} for {remaining(grant.expiresAt, now)}</span>
        : <button data-voice="off" disabled={state.busy} onClick={() => { void store.grant(session.origin!) }}>Allow clicks on this site for 10 min</button>)}
      {session.modelScreenshots ? <button disabled={state.busy} onClick={() => { void store.allowScreenshots(false) }}>Stop sharing screenshots</button>
        : !session.screenshotRequested && <button disabled={state.busy} onClick={() => { void store.allowScreenshots(true) }}>Let Orbit see this browser</button>}
      {link && <a className="browser-handoff" href={link} target="_blank" rel="noopener noreferrer">Open this page in my browser</a>}
      <button disabled={state.busy} onClick={() => { void store.close() }}>Stop browsing</button>
    </div>
  </div>
}
