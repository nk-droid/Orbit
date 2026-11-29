import { useState, useSyncExternalStore } from 'react'
import { googleServices, safeGoogleURL, parseFilePreview, safeViewURL, type WorkspaceAction, type WorkspaceStore } from '../lib/workspace'
import { FilePreview } from './FilePreview'
import { useAutoRefresh } from './useAutoRefresh'
import { ChatMessagesCard, ChatReviewCard, EmailReviewCard, MailListCard, MailThreadCard, emptyText } from './GoogleCards'
const json = (value: unknown) => JSON.stringify(value, null, 2)
export function GoogleAccountsCard({ store, stopVoice }: { store: WorkspaceStore; stopVoice: () => void }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const [services, setServices] = useState<string[]>(Object.keys(googleServices))
  const [labels, setLabels] = useState<Record<string, string>>({})
  useAutoRefresh(() => store.refresh())
  return <div className="workspace-content">
    <p>{state.status?.message || 'Loading Google connection status…'}</p>
    {state.status?.disclosure && !state.status.disclosure.accepted && <section className="google-notice" aria-label={state.status.disclosure.title}><h3>{state.status.disclosure.title}</h3><p>{state.status.disclosure.text}</p>
      <button className="primary" disabled={state.busy} onClick={() => { void store.acceptDisclosure() }}>{state.status.disclosure.accept}</button></section>}
    <p className="task-card-meta">Connect Google accounts independently of your Orbit sign-in. Choose an account before a task.</p>
    <div className="workspace-services">{Object.entries(googleServices).map(([id, label]) => <label key={id}><input type="checkbox" checked={services.includes(id)} onChange={() => setServices(current => current.includes(id) ? current.filter(value => value !== id) : [...current, id])} />{label}</label>)}</div>
    {state.status?.connections.map(row => <div className={`workspace-account orbit-inset${state.selected === row.id ? ' is-selected' : ''}`} key={row.id}>
      <label><input type="radio" name="google-account" checked={state.selected === row.id} onChange={() => store.select(row.id)} /><strong>{row.label}</strong></label>
      <p>{row.email}</p><p className="task-card-meta">{row.services.map(id => googleServices[id as keyof typeof googleServices] || id).join(' · ')}</p>
      <details className="card-disclosure manage"><summary>Manage</summary><div>
      <div className="task-card-actions"><input aria-label={`Label for ${row.email}`} placeholder="Account label" maxLength={80} value={labels[row.id] ?? row.label} onChange={event => setLabels({ ...labels, [row.id]: event.target.value })} />
        <button disabled={state.busy || !(labels[row.id] ?? row.label).trim()} onClick={() => { void store.rename(row.id, labels[row.id] ?? row.label) }}>Save label</button>
        <button disabled={state.busy || !services.length} onClick={() => { void store.connect(services, row.id) }}>Reconnect</button>
        <button className="destructive end" disabled={state.busy} onClick={() => { void store.disconnect(row.id) }}>Disconnect</button>
      </div></div></details>
    </div>)}
    <div className="workspace-connect orbit-inset"><div className="task-card-actions">
      <button className="primary" disabled={!state.status?.configured || state.busy || !services.length || state.status?.disclosure?.accepted === false} onClick={() => { void store.connect(services) }}>Add Google account</button>
    </div></div>
    {state.authorizationUrl && <a className="workspace-continue primary" href={state.authorizationUrl} target="_blank" rel="noopener noreferrer" onClick={stopVoice}>Continue with Google ↗</a>}
    {state.authorizationUrl && <p className="task-card-meta">Return here after consent and refresh. This link expires in ten minutes.</p>}
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
  </div>
}
export function WorkspaceActionCard({ row, store, stopVoice }: { row: WorkspaceAction; store: WorkspaceStore; stopVoice: () => void }) {
  const preview = row.preview as { emailPreview?: unknown; chatPreview?: unknown } | undefined
  if (row.service === 'gmail' && preview?.emailPreview && !row.readOnly && row.status !== 'confirmation_required') return <EmailReviewCard row={row} store={store} />
  if (row.service === 'chat' && preview?.chatPreview && !row.readOnly && row.status !== 'confirmation_required') return <ChatReviewCard row={row} store={store} />
  return <GenericActionCard row={row} store={store} stopVoice={stopVoice} />
}
function GenericActionCard({ row, store, stopVoice }: { row: WorkspaceAction; store: WorkspaceStore; stopVoice: () => void }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const [values, setValues] = useState<Record<string, unknown>>({})
  const confirmation = row.confirmation, properties = confirmation?.requestedSchema?.properties || {}
  const url = confirmation?.url && safeGoogleURL(confirmation.url)
  const summary = Object.entries((row.arguments || {}) as Record<string, unknown>).filter(([, value]) => ['string', 'number', 'boolean'].includes(typeof value)).slice(0, 6).map(([key, value]) => [key, String(value).slice(0, 160)] as [string, string])
  const view = row.status === 'succeeded' ? knownView((row.result as any)?.view) : null
  function confirm() {
    const content: Record<string, unknown> = {}
    for (const [key, field] of Object.entries(properties) as [string, any][]) {
      if (field.type === 'boolean') { content[key] = values[key] === true; continue }
      if (values[key] === undefined || values[key] === '') continue
      content[key] = field.type === 'number' || field.type === 'integer' ? Number(values[key]) : values[key]
    }
    void store.confirm(row, 'accept', content)
  }
  return <div className="workspace-content">
    <p className="workspace-source">{googleServices[row.service as keyof typeof googleServices] || row.service} · {row.label} · {row.account}</p>
    {view ? <p><strong>{viewTitle(view)}</strong> <span className="task-card-badge">{row.status.replaceAll('_', ' ')}</span></p> : <p><strong>{row.tool}</strong> <span className="task-card-badge">{row.status.replaceAll('_', ' ')}</span></p>}
    {row.status === 'pending' && <p>Review this exact change. It will run only after you approve it here, or say or type yes. Review expires {new Date(row.expiresAt * 1000).toLocaleTimeString()}.</p>}
    {row.status === 'failed' && <p className="orbit-error" role="alert">{(row.result as any)?.message || (row.result as any)?.content?.[0]?.text || 'Google refused this change. Nothing was changed.'}</p>}
    {row.status === 'unknown' && <p className="orbit-error">The outcome is unknown. Check Google before requesting another change.</p>}
    {!row.readOnly && summary.length > 0 && <ul className="google-summary">{summary.map(([key, value]) => <li key={key}><span className="task-card-meta">{key}</span> {value}</li>)}</ul>}
    {view && <GoogleView view={view} store={store} />}
    {((!row.readOnly) || (row.result != null && !view)) && <details className="card-disclosure"><summary>Details</summary><div>
      {!row.readOnly && <>{row.preview && Object.keys(row.preview).length > 0 && <pre>{json(row.preview)}</pre>}<pre>{json(row.arguments)}</pre></>}
      {row.result != null && !view && <><p className="task-card-meta">Google response</p><pre>{json(row.result)}</pre></>}</div></details>}
    {row.status === 'pending' && <div className="task-card-actions"><button className="primary" disabled={state.busy} onClick={() => { void store.action(row, 'approve') }}>Approve change</button><button disabled={state.busy} onClick={() => { void store.action(row, 'cancel') }}>Cancel</button></div>}
    {row.status === 'confirmation_required' && confirmation && <div className="workspace-confirm" key={confirmation.challengeId}>
      <p><strong>Google needs confirmation</strong></p><p>{confirmation.message}</p>
      {confirmation.mode === 'url' ? <>{url && <a href={url} target="_blank" rel="noopener noreferrer" onClick={stopVoice}>Open Google confirmation ↗</a>}<p className="task-card-meta">Finish on Google, then continue here.</p></> : Object.entries(properties).map(([key, field]: [string, any]) => <label key={key}>{field.title || key}{field.description && <span className="task-card-meta">{field.description}</span>}{field.type === 'boolean' ? <input type="checkbox" checked={values[key] === true} onChange={event => setValues({ ...values, [key]: event.target.checked })} /> : field.enum ? <select value={String(values[key] ?? '')} onChange={event => setValues({ ...values, [key]: event.target.value })}><option value="">Choose…</option>{field.enum.map((value: any) => <option key={String(value)}>{String(value)}</option>)}</select> : <input type={['number', 'integer'].includes(field.type) ? 'number' : 'text'} maxLength={4000} value={String(values[key] ?? '')} onChange={event => setValues({ ...values, [key]: event.target.value })} />}</label>)}
      <div className="task-card-actions"><button className="primary" disabled={state.busy} onClick={confirm}>{confirmation.mode === 'url' ? 'I finished on Google' : 'Confirm with Google'}</button><button disabled={state.busy} onClick={() => { void store.confirm(row, 'decline') }}>Decline</button></div>
    </div>}
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
    <p className="task-card-meta">Content from Google is shown as data. Dismissing this card does not cancel the task.</p>
  </div>
}

const viewKinds = ['mail_list', 'mail_thread', 'chat_messages', 'rows', 'text', 'table', 'file']
function knownView(view: any) { return view && typeof view === 'object' && viewKinds.includes(view.kind) ? view : null }
function viewTitle(view: any) {
  if (view.kind === 'mail_list') return 'Mail'
  if (view.kind === 'mail_thread') return String(view.messages?.[0]?.subject || 'Email')
  if (view.kind === 'chat_messages') return 'Chat messages'
  return String(view.title || 'Google result')
}
function GoogleView({ view, store }: { view: any; store: WorkspaceStore }) {
  if (view.kind === 'mail_list') return <MailListCard data={view} />
  if (view.kind === 'mail_thread') return <MailThreadCard data={view} store={store} />
  if (view.kind === 'file') { const preview = parseFilePreview(view.preview); return preview ? <div className="google-view"><FilePreview preview={preview} store={store} /></div> : null }
  if (view.kind === 'chat_messages') return <ChatMessagesCard data={view} />
  if (view.kind === 'rows') return <div className="google-view">
    <ul className="google-rows">{(Array.isArray(view.rows) ? view.rows : []).map((item: any, index: number) => {
      const safe = safeViewURL(item.url)
      const text = <div className="google-row-text"><span className="google-row-title">{String(item.title ?? '')}</span>{item.detail && <span className="task-card-meta">{String(item.detail)}</span>}{item.meta && <span className="task-card-meta google-row-meta">{String(item.meta)}</span>}</div>
      return <li key={index}>{safe ? <a className="task-row-link" href={safe} target="_blank" rel="noopener noreferrer" aria-label={`Open ${String(item.title ?? '')}`}>{text}</a> : text}</li>
    })}</ul>
    {!(Array.isArray(view.rows) && view.rows.length) && <p className="task-card-meta">{emptyText(view, 'Nothing to show.')}</p>}
    {view.truncated && <p className="task-card-meta">Showing the first 50.</p>}</div>
  if (view.kind === 'text') return <div className="google-view">
    <p className="google-view-text">{String(view.text ?? '')}</p>
    {safeViewURL(view.url) && <a href={safeViewURL(view.url)!} target="_blank" rel="noopener noreferrer">{typeof view.linkLabel === 'string' && view.linkLabel ? view.linkLabel : 'Open in Google Docs'} ↗</a>}
    {view.truncated && <p className="task-card-meta">Showing the start of the document.</p>}</div>
  const rows: unknown[][] = Array.isArray(view.rows) ? view.rows.map((row: unknown) => Array.isArray(row) ? row : []) : []
  return <div className="google-view">
    <div className="google-table-scroll"><table className="google-table"><tbody>{rows.map((cells, r) => <tr key={r}>{cells.map((cell, c) => r === 0 ? <th key={c} scope="col"><span>{String(cell ?? '')}</span></th> : <td key={c}><span>{String(cell ?? '')}</span></td>)}</tr>)}</tbody></table></div>
    {view.truncated && <p className="task-card-meta">Showing the first 50 rows and 12 columns.</p>}</div>
}
