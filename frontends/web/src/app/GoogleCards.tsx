import { useEffect, useState, useSyncExternalStore } from 'react'
import maps from '../../../../shared/config/maps.json'
import { mapsUrl, type MapsCard } from '../lib/maps'
import { safeMailURL, type WorkspaceAction, type WorkspaceStore } from '../lib/workspace'
import type { ConversationLog } from '../lib/conversation'
import { CardSummary, DraftRewrite } from './HybridActions'
import { OrbitPanel } from './OrbitPanel'
import { CodeBlock, DocOr, LightText, defaultOpen } from './RichText'
const when = (value?: string) => { const date = value ? new Date(value) : null; return date && !Number.isNaN(+date) ? date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : value || '' }
const who = (person?: { name?: string; email?: string }) => person?.name ? `${person.name} <${person.email}>` : person?.email || 'Unknown sender'
/** Sources go directly after the text they support and need no further navigation (Maps requirement 6.1). */
function Sources({ sources, onSources }: { sources: { title: string; url: string | null }[]; onSources?: () => void }) {
  return <p className="maps-sources task-card-meta">{maps.disclosure.label}{sources.map((source, index) => <span key={index}> · {source.url && mapsUrl(source.url) ? <a href={mapsUrl(source.url)!} target="_blank" rel="noopener noreferrer">{source.title}</a> : source.title}</span>)}{onSources && <> · <button className="task-plan-link" onClick={onSources}>Sources</button></>}</p>
}
function Link({ href, children }: { href?: string | null; children: string }) { const safe = href && mapsUrl(href); return safe ? <a href={safe} target="_blank" rel="noopener noreferrer">{children}</a> : null }
export function MapsResultCard({ card, onSources }: { card: MapsCard; onSources?: () => void }) {
  if (card.kind === 'route') return <div className="maps-card">
    <p><strong>{card.duration || 'No route found'}</strong>{card.distance ? ` · ${card.distance}` : ''} · {String(card.mode || 'DRIVE').toLowerCase()}{card.trafficAware ? ' · with live traffic' : ''}</p>
    <p className="task-card-meta">Distance and time only. Open Google Maps for directions.</p>
    <Sources sources={card.sources} onSources={onSources} />
    {card.openUrl && mapsUrl(card.openUrl) && <p><a className="browser-handoff" href={mapsUrl(card.openUrl)!} target="_blank" rel="noopener noreferrer">Open in Google Maps ↗</a></p>}
  </div>
  if (card.kind === 'weather') return <div className="maps-card">
    {card.summary && <p>{card.summary}</p>}
    <ul className="maps-facts">{(card.facts ?? []).map((fact, index) => <li key={index}><span className="task-card-meta">{fact.label}</span> {fact.value}</li>)}</ul>
    <Sources sources={card.sources} onSources={onSources} />
  </div>
  return <div className="maps-card">
    {card.summary && <p className="maps-summary">{card.summary}</p>}
    <Sources sources={card.sources} onSources={onSources} />
    <ol className="maps-places">{(card.places ?? []).map((place, index) => <li key={index} value={place.citation + 1}>
      <strong>{place.name}</strong>{place.address && <span className="task-card-meta"> · {place.address}</span>}
      <p className="task-card-meta">{[place.openNow === true ? 'Open now' : place.openNow === false ? 'Closed now' : '', place.rating != null ? `${place.rating} ★` : '', place.detour?.duration ? `adds ${place.detour.duration}${place.detour.distance ? ` (${place.detour.distance})` : ''}` : ''].filter(Boolean).join(' · ')}</p>
      <p><Link href={place.placeUrl}>Google Maps</Link>{place.directionsUrl && mapsUrl(place.directionsUrl) ? <> · <Link href={place.directionsUrl}>Directions</Link></> : null}{place.reviewsUrl && mapsUrl(place.reviewsUrl) ? <> · <Link href={place.reviewsUrl}>Reviews</Link></> : null}</p>
      {place.attribution && <p className="task-card-meta">{place.attribution.url && mapsUrl(place.attribution.url) ? <a href={mapsUrl(place.attribution.url)!} target="_blank" rel="noopener noreferrer">{place.attribution.title}</a> : place.attribution.title}</p>}
    </li>)}</ol>
  </div>
}
export function MailListCard({ data }: { data: any }) {
  const threads = data.threads ?? []
  return <div className="mail-card"><p className="task-card-meta">Untrusted content from your mail, shown as text.</p>
    {!threads.length && <p>No matching email.</p>}
    <ul className="mail-list">{threads.map((thread: any) => <li key={thread.threadId} data-unread={thread.unread}>
      <p>{thread.unread && <i className="card-attention-dot" aria-label="Unread" />}<strong>{thread.from?.name || thread.from?.email || 'Unknown sender'}</strong> <span className="task-card-meta">{when(thread.date)}</span></p>
      <p>{thread.subject}</p><p className="task-card-meta">{thread.snippet}</p></li>)}</ul></div>
}
export function MailThreadCard({ data }: { data: any }) {
  return <div className="mail-card"><p className="task-card-meta">Untrusted content from your mail, shown as text.</p>
    {(data.messages ?? []).map((message: any) => <article key={message.messageId} className="mail-message">
      <p><strong>{who(message.from)}</strong> <span className="task-card-meta">{when(message.date)}</span></p>
      {message.to?.length > 0 && <p className="task-card-meta">To {message.to.map(who).join(', ')}</p>}
      <p>{message.subject}</p><DocOr doc={message.doc} text={message.text} className="mail-body" />
      {message.attachments?.length > 0 && <p className="task-card-meta">Attachments: {message.attachments.join(', ')} (not opened)</p>}</article>)}
    <CardSummary text={(data.messages ?? []).map((message: any) => `From ${who(message.from)} on ${when(message.date)}\nSubject: ${message.subject}\n${message.text}`).join('\n\n')} /></div>
}
export function ChatMessagesCard({ data }: { data: any }) {
  return <div className="mail-card"><p className="task-card-meta">Untrusted content from Google Chat, shown as text.</p>
    {!(data.messages ?? []).length && <p>No messages.</p>}
    <ul className="mail-list">{(data.messages ?? []).map((message: any) => <li key={message.messageId}><p><strong>{message.sender || 'Someone'}</strong> <span className="task-card-meta">{when(message.time)}</span></p><DocOr doc={message.doc} text={message.text} className="mail-body" /></li>)}</ul>
    <CardSummary text={(data.messages ?? []).map((message: any) => `${message.sender || 'Someone'} (${when(message.time)}): ${message.text}`).join('\n')} /></div>
}
const useNow = (active: boolean) => { const [now, setNow] = useState(Date.now()); useEffect(() => { if (!active) return; const timer = setInterval(() => setNow(Date.now()), 250); return () => clearInterval(timer) }, [active]); return now }
/** The review for an email: every address, the full text, who is new to this account, Send, a 10 second Undo, then the real outcome. */
export function EmailReviewCard({ row, store }: { row: WorkspaceAction; store: WorkspaceStore }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const email = (row.preview as any)?.emailPreview ?? {}, firstTime: string[] = (row.preview as any)?.firstTime ?? []
  const result = (row.result ?? {}) as any, scheduled = row.status === 'sending_scheduled'
  const now = useNow(scheduled), left = scheduled && result.undoUntil ? Math.max(0, Math.ceil(result.undoUntil - now / 1000)) : 0
  const draftOnly = row.tool === 'create_draft' || (row.preview as any)?.sendMode === 'draft_only'
  const open = safeMailURL(result.openUrl)
  const recipients = [...String(email.to || '').split(', ').filter(Boolean), ...String(email.cc || '').split(', ').filter(Boolean)]
  return <div className="workspace-content email-review">
    <p className="workspace-source">Gmail · {row.label} · {row.account}</p>
    <p><span className="task-card-badge">{row.status.replaceAll('_', ' ')}</span></p>
    <dl className="email-fields"><dt>From</dt><dd>{email.from || row.account}</dd><dt>To</dt><dd>{email.to}</dd>{email.cc && <><dt>Cc</dt><dd>{email.cc}</dd></>}<dt>Subject</dt><dd>{email.subject}</dd></dl>
    {recipients.filter(address => firstTime.includes(address)).map(address => <p key={address} className="orbit-warn" role="note">You haven’t emailed {address} before.</p>)}
    <pre className="mail-body">{email.body}</pre>
    {row.status === 'pending' && <><p className="task-card-meta">Nothing is {draftOnly ? 'created' : 'sent'} until you press {draftOnly ? 'Create draft' : 'Send'}. After Send you have {Math.round(((row.preview as any)?.undoSeconds ?? 10))} seconds to undo. Review expires {new Date(row.expiresAt * 1000).toLocaleTimeString()}.</p>
      <div className="task-card-actions"><button className="primary" disabled={state.busy} onClick={() => { void store.action(row, 'approve') }}>{draftOnly ? 'Create draft' : 'Send'}</button><button disabled={state.busy} onClick={() => { void store.action(row, 'cancel') }}>Cancel</button></div>
      <DraftRewrite row={row} store={store} /></>}
    {scheduled && <div className="task-card-actions" role="status"><span>Sending in {left} s…</span><button disabled={state.busy || left <= 0} onClick={() => { void store.action(row, 'cancel') }}>Undo</button></div>}
    {row.status === 'sending' && <p role="status">Sending…</p>}
    {row.status === 'succeeded' && <p role="status">{result.sent === false ? result.message || 'Draft created in Gmail.' : 'Sent.'} {open && <a href={open} target="_blank" rel="noopener noreferrer">Open in Gmail ↗</a>}</p>}
    {row.status === 'cancelled' && <p role="status">Cancelled. Nothing was sent.</p>}
    {row.status === 'failed' && <p className="orbit-error" role="alert">{result.message || 'This email wasn’t sent.'} {open && <a href={open} target="_blank" rel="noopener noreferrer">Open Gmail ↗</a>}</p>}
    {row.status === 'unknown' && <div role="alert"><p className="orbit-error">{result.message || 'Orbit isn’t sure this email was sent.'} It will not be sent again automatically.</p><button disabled={state.busy} onClick={() => { void store.checkSend(row) }}>Check Gmail</button></div>}
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
    <p className="task-card-meta">Dismissing this card does not cancel the email.</p>
  </div>
}
export function ChatReviewCard({ row, store }: { row: WorkspaceAction; store: WorkspaceStore }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const chat = (row.preview as any)?.chatPreview ?? {}, result = (row.result ?? {}) as any
  return <div className="workspace-content">
    <p className="workspace-source">Google Chat · {row.label} · {row.account}</p>
    <p><span className="task-card-badge">{row.status.replaceAll('_', ' ')}</span></p>
    <p>Post to <strong>{chat.conversation || 'a conversation'}</strong>{chat.threadId ? ' in a thread' : ''}</p>
    <pre className="mail-body">{chat.text}</pre>
    {row.status === 'pending' && <><div className="task-card-actions"><button className="primary" disabled={state.busy} onClick={() => { void store.action(row, 'approve') }}>Post</button><button disabled={state.busy} onClick={() => { void store.action(row, 'cancel') }}>Cancel</button></div><DraftRewrite row={row} store={store} /></>}
    {row.status === 'executing' && <p role="status">Posting…</p>}
    {row.status === 'succeeded' && <p role="status">Posted.</p>}
    {row.status === 'failed' && <p className="orbit-error" role="alert">{result.code === 'chat_app_missing' ? result.message : (result.message || 'This message wasn’t posted.')}</p>}
    {row.status === 'unknown' && <p className="orbit-error" role="alert">Orbit isn’t sure this was posted. Check the conversation before trying again.</p>}
    {row.status === 'confirmation_required' && <p>Google needs an extra confirmation. Open the Google accounts card to answer it.</p>}
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
  </div>
}
export function ConversationPanel({ log, onClose, memory }: { log: ConversationLog; onClose: () => void; memory?: { on: boolean; recording: boolean; notice: string; forget: () => void; fresh: () => void } }) {
  const entries = useSyncExternalStore(log.subscribe, log.snapshot)
  return <OrbitPanel title="Conversation" eyebrow="This session" closeLabel="Close" className="conversation-panel" onClose={onClose}>
    <p className="task-card-meta">{memory?.on ? 'Remembered across your devices for 24 hours, encrypted on Orbit’s server. Turn off in Settings → Memory.' : 'This session only, kept in memory. It is cleared when the conversation ends or you sign out.'}</p>
    {memory?.notice && <p className="task-card-meta" role="status">{memory.notice}</p>}
    {memory?.on && <div className="task-card-actions"><button onClick={memory.forget} disabled={!memory.recording}>Don’t remember this conversation</button><button onClick={memory.fresh}>Start fresh</button></div>}
    {!entries.length && <p>Nothing said yet.</p>}
    <ol>{entries.map(entry => <li key={entry.id} data-role={entry.role} data-replayed={entry.replayed || undefined}>{entry.role === 'divider' ? <hr aria-label={entry.text} /> : entry.role === 'card' ? <em>Card shown: {entry.text}</em> : <><b>{entry.role === 'user' ? 'You' : 'Orbit'}</b>{entry.device && <span className="task-card-meta"> · {entry.device}</span>} {entry.role === 'orbit' ? <LightText text={entry.text} /> : entry.text}</>}{entry.role === 'divider' && <p className="task-card-meta">{entry.text}</p>}</li>)}</ol>
  </OrbitPanel>
}
export function AboutGoogle({ onClose }: { onClose: () => void }) {
  return <OrbitPanel title="About Google content" eyebrow="Google Workspace" closeLabel="Close" onClose={onClose}><div className="orbit-panel-inset"><p>{maps.disclosure.about}</p></div></OrbitPanel>
}
