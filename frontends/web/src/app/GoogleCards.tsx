import { useEffect, useState, useSyncExternalStore, type ReactNode } from 'react'
import maps from '../../../../shared/config/maps.json'
import { conditionGroup, mapsUrl, shortSourceTitle, type MapsCard } from '../lib/maps'
import { fileDetail, parseFilePreview, safeMailURL, type FilePreview as Preview, type WorkspaceAction, type WorkspaceStore } from '../lib/workspace'
import { FilePreview } from './FilePreview'
import type { ConversationLog } from '../lib/conversation'
import { CardSummary, DraftRewrite } from './HybridActions'
import { OrbitPanel } from './OrbitPanel'
import { CodeBlock, DocOr, LightText, defaultOpen } from './RichText'
import { plainMessage } from '../lib/text'
/** The backend's empty-state text for a Google list (`empty`), else the fallback. Shown as plain text. */
export const emptyText = (data: any, fallback: string) => typeof data?.empty === 'string' && data.empty.trim() && data.empty.length <= 200 ? data.empty : fallback
const when = (value?: string) => { const date = value ? new Date(value) : null; return date && !Number.isNaN(+date) ? date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : value || '' }
const who = (person?: { name?: string; email?: string }) => person?.name ? `${person.name} <${person.email}>` : person?.email || 'Unknown sender'
const P = (d: string) => <path d={d} />
const ICONS: Record<string, ReactNode> = {
  map: <>{P('M9 4 3 6v14l6-2 6 2 6-2V4l-6 2z')}{P('M9 4v14M15 6v14')}</>,
  directions: <>{P('M12 3 21 12 12 21 3 12z')}{P('M8.5 12.5V11a1.5 1.5 0 0 1 1.5-1.5h4.5m0 0-1.8-1.8m1.8 1.8-1.8 1.8')}</>,
  reviews: <>{P('M12 3.5l2.6 5.3 5.9.9-4.2 4.1 1 5.8-5.3-2.8-5.3 2.8 1-5.8L3.5 9.7l5.9-.9z')}</>,
  info: <><circle cx="12" cy="12" r="9" />{P('M12 11v5.5M12 7.5v.01')}</>,
  pin: <>{P('M12 21s-6.5-5.7-6.5-11a6.5 6.5 0 0 1 13 0c0 5.3-6.5 11-6.5 11z')}<circle cx="12" cy="10" r="2.3" /></>,
  car: <>{P('M5 16V12l1.6-4.5A2 2 0 0 1 8.5 6h7a2 2 0 0 1 1.9 1.5L19 12v4M4 16h16v2.5M6.5 18.5V16M17.5 18.5V16')}{P('M7.5 13h.01M16.5 13h.01')}</>,
  walk: <><circle cx="13" cy="4.5" r="1.8" />{P('M10 21l2-6-2.5-2.5L11 8l3 2 2.5.5M12 15l3 2v4M9.5 12.5 7 14')}</>,
  bicycle: <><circle cx="6" cy="16" r="3.5" /><circle cx="18" cy="16" r="3.5" />{P('M6 16l4-8h5l3 8M10 8 12 16h-6M14 5h3')}</>,
  tram: <>{P('M7 3h10a2 2 0 0 1 2 2v10a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3V5a2 2 0 0 1 2-2zM5 11h14M8 18l-2 3M16 18l2 3M9 6.5h6')}</>,
  sun: <><circle cx="12" cy="12" r="4" />{P('M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8')}</>,
  cloud: <>{P('M7 18a4.5 4.5 0 0 1-.4-9A6 6 0 0 1 18 10.5 3.8 3.8 0 0 1 17.5 18z')}</>,
  partly: <>{P('M8 3.5v1.5M3.2 8H4.7M4.7 4.7 5.8 5.8M11.3 4.7 10.2 5.8')}<circle cx="8" cy="8" r="2.5" />{P('M8 20a3.5 3.5 0 0 1-.3-7A5 5 0 0 1 17.3 14 3 3 0 0 1 17 20z')}</>,
  wind: <>{P('M3 9h11a3 3 0 1 0-3-3M3 14h15a3 3 0 1 1-3 3M3 19h7')}</>,
  rain: <>{P('M7 15a4.5 4.5 0 0 1-.4-9A6 6 0 0 1 18 7.5 3.8 3.8 0 0 1 17.5 15zM8 18l-1 3M12 18l-1 3M16 18l-1 3')}</>,
  storm: <>{P('M7 14a4.5 4.5 0 0 1-.4-9A6 6 0 0 1 18 6.5 3.8 3.8 0 0 1 17.5 14zM12.5 12l-2.5 4h3l-2 5')}</>,
  snow: <>{P('M7 14a4.5 4.5 0 0 1-.4-9A6 6 0 0 1 18 6.5 3.8 3.8 0 0 1 17.5 14zM8 18v.01M12 17v.01M16 18v.01M10 21v.01M14 21v.01')}</>,
  fog: <>{P('M7 12a4.5 4.5 0 0 1-.4-9A6 6 0 0 1 18 4.5 3.8 3.8 0 0 1 17.5 12zM4 16h16M6 20h12')}</>,
  thermometer: <>{P('M10 14.5V5a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0zM12 9v7')}</>,
  feels_like: <>{P('M8 14.5V5a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0zM10 9v7M17 5v1.5M20 8h-1.5M15.2 6.2l-1 1M18.8 6.2l1-1')}</>,
  umbrella: <>{P('M3 12a9 9 0 0 1 18 0zM12 12v6.5a2 2 0 0 1-4 0')}</>,
  humidity: <>{P('M12 3s6 6.2 6 11a6 6 0 0 1-12 0c0-4.8 6-11 6-11z')}</>,
  air: <>{P('M3 9h9a2.5 2.5 0 1 0-2.5-2.5M3 14h14a2.5 2.5 0 1 1-2.5 2.5M3 19h6')}</>,
  advice: <>{P('M12 4v8M12 12c0 3-2 5-5 6.5 0-3 .5-6 2-8M12 12c0 3 2 5 5 6.5 0-3-.5-6-2-8')}</>,
}
const FACT_ICONS: Record<string, string> = { place: 'pin', condition: 'partly', temperature: 'thermometer', feels_like: 'feels_like', rain: 'umbrella', humidity: 'humidity', wind: 'wind', uv: 'sun', cloud: 'cloud', storm: 'storm', air: 'air', advice: 'advice' }
const GROUP_ICONS: Record<string, string> = { clear: 'sun', partly: 'partly', cloudy: 'cloud', wind: 'wind', rain: 'rain', storm: 'storm', snow: 'snow', fog: 'fog' }
const MODE_ICONS: Record<string, string> = { DRIVE: 'car', WALK: 'walk', BICYCLE: 'bicycle', TRANSIT: 'tram' }
function Icon({ name, size = 18 }: { name: string; size?: number }) {
  return <svg className="maps-icon" data-icon={name} width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">{ICONS[name] ?? ICONS.info}</svg>
}
/** A round icon button that opens a vetted Google Maps link; hidden when the link is missing or rejected. */
function IconLink({ href, icon, label }: { href?: string | null; icon: string; label: string }) {
  const safe = href ? mapsUrl(href) : null
  return safe ? <a className="icon-button maps-icon-link" href={safe} target="_blank" rel="noopener noreferrer" aria-label={label} title={label}><Icon name={icon} /></a> : null
}
/** Sources live in the footer: the Google Maps label, an About button, and the source titles as small wrapping text links (never pills). */
export function MapsSourcesFooter({ card, onSources }: { card: MapsCard; onSources?: () => void }) {
  const sources = card.sources ?? []
  return <footer className="maps-footer">
    <div className="maps-footer-row"><Icon name="pin" size={14} /><span>{maps.disclosure.label}</span>
      <button type="button" className="icon-button maps-icon-link" aria-label="About Google content" title="About Google content" onClick={onSources}><Icon name="info" /></button></div>
    {sources.length > 0 && <p className="maps-sources task-card-meta">{sources.map((source, index) => { const title = shortSourceTitle(source.title || 'Source'), safe = source.url ? mapsUrl(source.url) : null
      return safe ? <a key={index} href={safe} target="_blank" rel="noopener noreferrer" aria-label={`Source: ${title}`}>{title}</a> : <span key={index}>{title}</span> })}</p>}
  </footer>
}
export function MapsResultCard({ card }: { card: MapsCard; onSources?: () => void }) {
  if (card.kind === 'route') {
    const mode = String(card.mode || 'DRIVE').toUpperCase()
    return <div className="maps-card">
      <div className="maps-route"><span className="maps-route-mode"><Icon name={MODE_ICONS[mode] ?? 'car'} size={22} /></span>
        <div className="maps-route-text"><strong>{card.duration || 'No route found'}</strong><span className="task-card-meta">{[card.distance, mode.toLowerCase(), card.trafficAware ? 'live traffic' : ''].filter(Boolean).join(' · ')}</span></div>
        <IconLink href={card.openUrl} icon="directions" label="Open directions in Google Maps" /></div>
      <p className="task-card-meta">Distance and time only. Open Google Maps for directions.</p>
    </div>
  }
  if (card.kind === 'weather') {
    const group = conditionGroup(card.condition), facts = (card.facts ?? []).filter(fact => fact.icon !== 'condition')
    return <div className="maps-card">
      {card.summary && <div className="maps-weather-head"><span className="maps-weather-icon" data-group={group ?? ''}><Icon name={GROUP_ICONS[group ?? ''] ?? 'partly'} size={26} /></span><p>{card.summary}</p></div>}
      <ul className="maps-facts">{facts.map((fact, index) => <li key={index}><span className="maps-fact-icon"><Icon name={FACT_ICONS[fact.icon ?? ''] ?? 'info'} /></span><span className="task-card-meta">{fact.label}</span><span className="maps-fact-value">{fact.value}</span></li>)}</ul>
    </div>
  }
  return <div className="maps-card">
    {card.summary && <p className="maps-summary">{card.summary}</p>}
    <ol className="maps-places">{(card.places ?? []).map((place, index) => {
      const detail = [place.address, place.openNow === true ? 'Open now' : place.openNow === false ? 'Closed now' : '', place.rating != null ? `${place.rating} ★` : '', place.detour?.duration ? `adds ${place.detour.duration}${place.detour.distance ? ` (${place.detour.distance})` : ''}` : ''].filter(Boolean).join(' · ')
      return <li key={index}>
        <div className="maps-place-text"><strong>{place.citation + 1}. {place.name}</strong>{detail && <span className="task-card-meta">{detail}</span>}</div>
        <div className="maps-place-actions"><IconLink href={place.placeUrl} icon="map" label={`Open ${place.name} in Google Maps`} /><IconLink href={place.directionsUrl} icon="directions" label={`Directions to ${place.name}`} /><IconLink href={place.reviewsUrl} icon="reviews" label={`Reviews of ${place.name}`} /></div>
      </li>})}</ol>
  </div>
}
export function MailListCard({ data }: { data: any }) {
  const threads = data.threads ?? []
  return <div className="mail-card"><p className="task-card-meta">Untrusted content from your mail, shown as text.</p>
    {!threads.length && <p>{emptyText(data, 'No matching emails.')}</p>}
    <ul className="mail-list">{threads.map((thread: any) => <li key={thread.threadId} data-unread={thread.unread}>
      <p>{thread.unread && <i className="card-attention-dot" aria-label="Unread" />}<strong>{thread.from?.name || thread.from?.email || 'Unknown sender'}</strong> <span className="task-card-meta">{when(thread.date)}</span></p>
      <p>{thread.subject}</p><p className="task-card-meta">{thread.snippet}</p></li>)}</ul></div>
}
/** One compact chip per Gmail attachment. Only a tap on Preview asks the backend; one preview is open at a time. */
function MailFiles({ data, message, store, open, setOpen }: { data: any; message: any; store?: WorkspaceStore; open: { key: string; preview: Preview } | null; setOpen: (value: { key: string; preview: Preview } | null) => void }) {
  const [busy, setBusy] = useState(''), [error, setError] = useState('')
  const files: any[] = Array.isArray(message.files) ? message.files.filter((file: any) => file && typeof file.attachmentId === 'string' && typeof file.messageId === 'string') : []
  if (!files.length) return null
  const toggle = async (file: any) => {
    const key = `${file.messageId}:${file.attachmentId}`
    if (open?.key === key) { setOpen(null); return }
    if (!store || !data.connectionId) return
    setBusy(key); setError('')
    try { setOpen({ key, preview: await store.previewFile({ source: 'gmail', connectionId: String(data.connectionId), messageId: file.messageId, attachmentId: file.attachmentId }) }) }
    catch (err) { setError(plainMessage(err, 'Orbit could not show this preview.')) }
    finally { setBusy('') }
  }
  return <div className="file-chips">{files.map((file: any) => {
    const key = `${file.messageId}:${file.attachmentId}`, name = String(file.name ?? 'Attachment')
    return <div key={key} className="file-chip"><span aria-hidden="true" className="file-icon">{/^image\//.test(file.mimeType) ? '🖼' : /pdf/.test(file.mimeType) ? '📄' : '📎'}</span>
      <span className="file-name">{name}</span><span className="task-card-meta">{fileDetail({ kind: 'other', mimeType: String(file.mimeType ?? ''), name, size: typeof file.size === 'number' ? file.size : null })}</span>
      <button aria-label={`Preview ${name}`} aria-expanded={open?.key === key} disabled={busy === key || !store} onClick={() => { void toggle(file) }}>{busy === key ? 'Loading…' : open?.key === key ? 'Hide' : 'Preview'}</button></div>
  })}{error && <p className="orbit-error" role="alert">{error}</p>}
    {open && files.some((file: any) => `${file.messageId}:${file.attachmentId}` === open.key) && <FilePreview key={open.key} preview={open.preview} store={store} onClose={() => setOpen(null)} />}</div>
}
export function MailThreadCard({ data, store }: { data: any; store?: WorkspaceStore }) {
  const [open, setOpen] = useState<{ key: string; preview: Preview } | null>(null)
  return <div className="mail-card"><p className="task-card-meta">Untrusted content from your mail, shown as text.</p>
    {(data.messages ?? []).map((message: any) => <article key={message.messageId} className="mail-message">
      <p><strong>{who(message.from)}</strong> <span className="task-card-meta">{when(message.date)}</span></p>
      {message.to?.length > 0 && <p className="task-card-meta">To {message.to.map(who).join(', ')}</p>}
      <p>{message.subject}</p><DocOr doc={message.doc} text={message.text} className="mail-body" />
      {Array.isArray(message.files) && message.files.length > 0 ? <MailFiles data={data} message={message} store={store} open={open} setOpen={setOpen} /> : message.attachments?.length > 0 && <p className="task-card-meta">Attachments: {message.attachments.join(', ')} (not opened)</p>}</article>)}
    <CardSummary text={(data.messages ?? []).map((message: any) => `From ${who(message.from)} on ${when(message.date)}\nSubject: ${message.subject}\n${message.text}`).join('\n\n')} /></div>
}
export function ChatMessagesCard({ data }: { data: any }) {
  return <div className="mail-card"><p className="task-card-meta">Untrusted content from Google Chat, shown as text.</p>
    {!(data.messages ?? []).length && <p>{emptyText(data, 'No messages.')}</p>}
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
    {row.status === 'pending' && <><p className="task-card-meta">Nothing is {draftOnly ? 'created' : 'sent'} until you press {draftOnly ? 'Create draft' : 'Send'}, or say or type yes. After Send you have {Math.round(((row.preview as any)?.undoSeconds ?? 10))} seconds to undo. Review expires {new Date(row.expiresAt * 1000).toLocaleTimeString()}.</p>
      <div className="task-card-actions"><button className="primary" disabled={state.busy} onClick={() => { void store.action(row, 'approve') }}>{draftOnly ? 'Create draft' : 'Send'}</button><button disabled={state.busy} onClick={() => { void store.action(row, 'cancel') }}>Cancel</button></div>
      <DraftRewrite row={row} store={store} /></>}
    {scheduled && <div className="task-card-actions" role="status"><span>Sending in {left} s…</span><button disabled={state.busy || left <= 0} onClick={() => { void store.action(row, 'cancel') }}>Undo</button></div>}
    {row.status === 'sending' && <p role="status">Sending…</p>}
    {row.status === 'succeeded' && <p role="status">{result.sent === false || row.tool === 'create_draft' ? result.message || 'Draft created in Gmail.' : 'Sent.'} {open && <a href={open} target="_blank" rel="noopener noreferrer">Open in Gmail ↗</a>}</p>}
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
