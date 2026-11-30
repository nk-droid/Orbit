import { useState, useSyncExternalStore } from 'react'
import config from '../../../../shared/config/notion-intents.json'
import { safeNotionURL, type NotionAction, type NotionStore, type NotionTarget } from '../lib/notion'
import { useAutoRefresh } from './useAutoRefresh'
import { CodeBlock, DocOr, LightText, defaultOpen } from './RichText'

/** Notion cards (spec §9). Labels come from notion-intents.json so web, Android and macOS show the same words in the same order. */
const L = config.labels
const json = (value: unknown) => JSON.stringify(value, null, 2)
const path = (value: NotionTarget['path']) => Array.isArray(value) ? value.join(' › ') : value || ''
function OpenInNotion({ url, stopVoice }: { url: unknown; stopVoice: () => void }) {
  const safe = safeNotionURL(url)
  return safe ? <a className="browser-handoff" href={safe} target="_blank" rel="noopener noreferrer" onClick={stopVoice}>{L.openInNotion}</a> : null
}
export function NotionAccountsCard({ store, stopVoice }: { store: NotionStore; stopVoice: () => void }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const [labels, setLabels] = useState<Record<string, string>>({})
  const [readOnly, setReadOnly] = useState(false)
  const disclosure = state.status?.disclosure
  useAutoRefresh(() => store.refresh())
  return <div className="workspace-content notion-accounts">
    <p>{state.status?.message || 'Loading Notion connection status…'}</p>
    {disclosure && !disclosure.accepted && state.status?.configured && <section className="google-notice" aria-label={disclosure.title}><h3>{disclosure.title}</h3><p>{disclosure.text}</p>
      <button className="primary" disabled={state.busy} onClick={() => { void store.acceptDisclosure() }}>{disclosure.accept}</button></section>}
    <p className="task-card-meta">{L.intro}</p>
    {state.status?.connections.map(row => <div className={`workspace-account orbit-inset${state.selected === row.id ? ' is-selected' : ''}`} key={row.id}>
      <label><input type="radio" name="notion-workspace" disabled={row.status !== 'connected'} checked={state.selected === row.id} onChange={() => store.select(row.id)} /><strong>{row.label}</strong></label>
      <p>{row.workspaceName}{row.userName ? `, ${row.userName}` : ''}</p>
      {row.status === 'reconnect_required' && <p className="orbit-error">{L.reconnectNote}</p>}
      <details className="card-disclosure manage"><summary>Manage</summary><div>
      <label className="notion-readonly"><input type="checkbox" checked={row.readOnly} disabled={state.busy} onChange={event => { void store.setReadOnly(row.id, event.target.checked) }} />{L.readOnly}</label>
      <div className="task-card-actions"><input aria-label={`Label for ${row.workspaceName}`} placeholder={L.labelPlaceholder} maxLength={80} value={labels[row.id] ?? row.label} onChange={event => setLabels({ ...labels, [row.id]: event.target.value })} />
        <button disabled={state.busy || !(labels[row.id] ?? row.label).trim()} onClick={() => { void store.rename(row.id, labels[row.id] ?? row.label) }}>{L.saveLabel}</button>
        <button disabled={state.busy} onClick={() => { void store.connect({ connectionId: row.id }) }}>{L.reconnect}</button>
        <button disabled={state.busy || row.status !== 'connected'} onClick={() => { void store.checkConnection(row.id) }}>{L.check}</button>
        <button className="destructive end" disabled={state.busy} onClick={() => { void store.disconnect(row.id) }}>{L.disconnect}</button>
      </div></div></details>
    </div>)}
    <div className="workspace-connect orbit-inset">
    <label className="notion-readonly"><input type="checkbox" checked={readOnly} onChange={event => setReadOnly(event.target.checked)} />{L.readOnly}</label>
    <div className="task-card-actions">
      <button className="primary" disabled={!state.status?.configured || state.busy || disclosure?.accepted === false} onClick={() => { void store.connect({ readOnly }) }}>{L.connect}</button>
    </div>
    </div>
    {state.authorizationUrl && <a className="workspace-continue primary" href={state.authorizationUrl} target="_blank" rel="noopener noreferrer" onClick={stopVoice}>{L.continue}</a>}
    {state.authorizationUrl && <p className="task-card-meta">{L.continueHint}</p>}
    <p className="task-card-meta">{L.removeHint}</p>
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
  </div>
}
export function NotionReviewCard({ row, store, stopVoice }: { row: NotionAction; store: NotionStore; stopVoice: () => void }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const preview = row.preview || {}
  const statusLabel = (L.status as Record<string, string>)[row.status] || row.status.replaceAll('_', ' ')
  return <div className="workspace-content notion-review">
    <p className="workspace-source">Notion, {row.label}, {row.workspace}</p>
    <p><strong>{preview.summary}</strong> <span className="task-card-badge">{(L.tiers as Record<string, string>)[row.tier] || row.tier}</span> <span className="task-card-badge">{statusLabel}</span></p>
    {(preview.targets || []).length > 0 && <ul className="notion-targets">{preview.targets!.map(target => <li key={target.id}>
      <strong>{target.title || target.id}</strong>{path(target.path) && <span className="task-card-meta">, {path(target.path)}</span>}
      <span className="task-card-meta">, {(L.locations as Record<string, string>)[target.location || 'unknown'] || target.location}</span>
      {target.url && <> <OpenInNotion url={target.url} stopVoice={stopVoice} /></>}
    </li>)}</ul>}
    {(preview.warnings || []).map(warning => <p className="orbit-error" key={warning}>{warning}</p>)}
    {preview.body && <DocOr doc={(preview as any).bodyDoc} text={preview.body} open={url => { stopVoice(); defaultOpen(url) }} />}
    {preview.properties && <CodeBlock text={json(preview.properties)} language="json" />}
    {preview.attendees && preview.attendees.length > 0 && <p>Attendees: {preview.attendees.join(', ')}</p>}
    {row.intent === 'trash' && <p className="task-card-meta">{L.restorable}</p>}
    {row.status === 'pending' && <p>{L.pendingNote} Review expires {new Date(row.expiresAt * 1000).toLocaleTimeString()}.</p>}
    {row.status === 'pending' && row.approvalPrompt && <p><em>“{row.approvalPrompt}”</em></p>}
    {row.status === 'pending' && <p className="task-card-meta">{L.voiceHint}</p>}
    {row.status === 'pending' && <div className="task-card-actions"><button className="primary" disabled={state.busy} onClick={() => { void store.approve(row, 'card') }}>{L.approve}</button><button disabled={state.busy} onClick={() => { void store.cancel(row) }}>{L.reject}</button></div>}
    {row.status === 'succeeded' && row.result?.message && <p role="status">{row.result.message} <OpenInNotion url={row.result.url} stopVoice={stopVoice} /></p>}
    {row.status === 'failed' && row.result?.message && <p className="orbit-error" role="alert">{row.result.message}</p>}
    {row.approvedVia && row.status !== 'pending' && <p className="task-card-meta">{(L.approvedVia as Record<string, string>)[row.approvedVia]}</p>}
    {row.status === 'unknown' && <><p className="orbit-error">{L.unknownNote}</p><div className="task-card-actions"><button disabled={state.busy} onClick={() => { void store.check(row) }}>{L.checkNotion}</button></div></>}
    <details className="card-disclosure"><summary>Details</summary><div>
      <p className="task-card-meta">{L.exactArguments}</p><CodeBlock text={json(row.arguments)} language="json" />
      {row.result != null && <><p className="task-card-meta">{L.result}</p><CodeBlock text={json(row.result)} language="json" /></>}</div></details>
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
    <p className="task-card-meta">{L.untrusted}</p>
  </div>
}
export function NotionListCard({ data, stopVoice }: { data: Record<string, any>; stopVoice: () => void }) {
  const items: any[] = Array.isArray(data.items) ? data.items : []
  return <div className="workspace-content notion-list">
    {items.length === 0 && <p>{data.text || 'Nothing found.'}</p>}
    <ul>{items.map((item, index) => {
      const safe = safeNotionURL(item.url)
      const text = <><strong>{item.title || 'Untitled'}</strong>{item.section && <span className="task-card-meta">, {item.section}</span>}{path(item.path) && <span className="task-card-meta">, {path(item.path)}</span>}
        {item.properties && <span className="task-card-meta">, {Object.entries(item.properties).slice(0, 4).map(([key, value]) => `${key}: ${value}`).join(', ')}</span>}</>
      return <li key={item.id || index}>{safe ? <a className="task-row-link" href={safe} target="_blank" rel="noopener noreferrer" onClick={stopVoice}>{text}</a> : text}</li>
    })}</ul>
    <p className="task-card-meta">{L.untrusted}</p>
  </div>
}
export function NotionPageCard({ data, stopVoice }: { data: Record<string, any>; stopVoice: () => void }) {
  const comments: any[] = Array.isArray(data.comments) ? data.comments : []
  return <div className="workspace-content notion-page">
    {(path(data.path) || data.lastEdited) && <p className="task-card-meta">{[path(data.path), data.lastEdited && `edited ${data.lastEdited}`].filter(Boolean).join(', ')}</p>}
    <DocOr doc={data.doc} text={data.markdown} open={url => { stopVoice(); defaultOpen(url) }} moreHint={L.openInNotion} />
    {comments.length > 0 && <ul>{comments.map((comment, index) => <li key={index}><strong>{comment.byYou ? 'You' : comment.author || 'Someone'}</strong>: {comment.text}</li>)}</ul>}
    <OpenInNotion url={data.url} stopVoice={stopVoice} />
    <p className="task-card-meta">{L.untrusted}</p>
  </div>
}
/** intent=pages: one section per page, read in parallel (spec: parallel-tools §4.4). Failed pages show their message. */
export function NotionPagesCard({ data, stopVoice }: { data: Record<string, any>; stopVoice: () => void }) {
  const items: any[] = Array.isArray(data.items) ? data.items : []
  return <div className="workspace-content notion-pages">
    {items.map((item, index) => <section key={item.id || index} className="notion-page">
      <h3>{item.title || item.id || 'Notion page'}</h3>
      {item.status === 'succeeded' ? <>
        {(path(item.path) || item.lastEdited) && <p className="task-card-meta">{[path(item.path), item.lastEdited && `edited ${item.lastEdited}`].filter(Boolean).join(', ')}</p>}
        <DocOr doc={item.doc} text={item.markdown} open={url => { stopVoice(); defaultOpen(url) }} moreHint={L.openInNotion} />
      </> : <p className="orbit-error">{L.pageFailed}{item.message ? `: ${item.message}` : '.'}</p>}
      <OpenInNotion url={item.url} stopVoice={stopVoice} />
    </section>)}
    <p className="task-card-meta">{L.untrusted}</p>
  </div>
}
