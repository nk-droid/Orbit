import { useState, useSyncExternalStore } from 'react'
import config from '../../../../shared/config/github-intents.json'
import { safeGitHubURL, type GitHubAction, type GitHubStore } from '../lib/github'
import { useAutoRefresh } from './useAutoRefresh'
import { CodeBlock, DocOr, LightText, defaultOpen } from './RichText'

/** GitHub cards (spec §9). Labels come from github-intents.json so web, Android and macOS show the same words in the same order. */
const L = config.labels
const json = (value: unknown) => JSON.stringify(value, null, 2)
const visibility = (value?: string | null) => (L.visibility as Record<string, string>)[value || 'unknown'] || value || L.visibility.unknown
function OpenInGitHub({ url, stopVoice, label = L.openInGithub }: { url: unknown; stopVoice: () => void; label?: string }) {
  const safe = safeGitHubURL(url)
  return safe ? <a className="browser-handoff" href={safe} target="_blank" rel="noopener noreferrer" onClick={stopVoice}>{label}</a> : null
}
export function GitHubAccountsCard({ store, stopVoice }: { store: GitHubStore; stopVoice: () => void }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const [labels, setLabels] = useState<Record<string, string>>({})
  const [readOnly, setReadOnly] = useState(false)
  const disclosure = state.status?.disclosure
  useAutoRefresh(() => store.refresh())
  return <div className="workspace-content github-accounts">
    <p>{state.status?.message || 'Loading GitHub connection status…'}</p>
    {disclosure && !disclosure.accepted && state.status?.configured && <section className="google-notice" aria-label={disclosure.title}><h3>{disclosure.title}</h3><p>{disclosure.text}</p>
      <button className="primary" disabled={state.busy} onClick={() => { void store.acceptDisclosure() }}>{disclosure.accept}</button></section>}
    <p className="task-card-meta">{L.intro}</p>
    {state.status?.connections.map(row => <div className={`workspace-account orbit-inset${state.selected === row.id ? ' is-selected' : ''}`} key={row.id}>
      <label><input type="radio" name="github-account" disabled={row.status !== 'connected'} checked={state.selected === row.id} onChange={() => store.select(row.id)} /><strong>{row.label}</strong></label>
      <p>@{row.login}</p>
      {row.status === 'reconnect_required' && <p className="orbit-error">{L.reconnectNote}</p>}
      {row.installations && <p className="task-card-meta">{row.installations.length ? `${L.installations}: ${row.installations.map(item => `${item.account} (${item.repositorySelection === 'all' ? 'all repositories' : 'selected repositories'})`).join(', ')}` : L.noInstallations}</p>}
      <details className="card-disclosure manage"><summary>Manage</summary><div>
      <label className="notion-readonly"><input type="checkbox" checked={row.readOnly} disabled={state.busy} onChange={event => { void store.setReadOnly(row.id, event.target.checked) }} />{L.readOnly}</label>
      <div className="task-card-actions"><input aria-label={`Label for ${row.login}`} placeholder={L.labelPlaceholder} maxLength={80} value={labels[row.id] ?? row.label} onChange={event => setLabels({ ...labels, [row.id]: event.target.value })} />
        <button disabled={state.busy || !(labels[row.id] ?? row.label).trim()} onClick={() => { void store.rename(row.id, labels[row.id] ?? row.label) }}>{L.saveLabel}</button>
        <button disabled={state.busy} onClick={() => { void store.connect({ connectionId: row.id }) }}>{L.reconnect}</button>
        <button className="destructive end" disabled={state.busy} onClick={() => { void store.disconnect(row.id) }}>{L.disconnect}</button>
        <OpenInGitHub url={state.status?.installUrl} stopVoice={stopVoice} label={L.installMore} />
      </div></div></details>
    </div>)}
    <div className="workspace-connect orbit-inset">
    <label className="notion-readonly"><input type="checkbox" checked={readOnly} onChange={event => setReadOnly(event.target.checked)} />{L.readOnly}</label>
    <div className="task-card-actions">
      <button className="primary" disabled={!state.status?.configured || state.busy || disclosure?.accepted === false} onClick={() => { void store.connect({ readOnly }) }}>{L.connect}</button>
    </div>
    </div>
    {!state.status?.connections.length && <OpenInGitHub url={state.status?.installUrl} stopVoice={stopVoice} label={L.installMore} />}
    {state.authorizationUrl && <a className="workspace-continue primary" href={state.authorizationUrl} target="_blank" rel="noopener noreferrer" onClick={stopVoice}>{L.continue}</a>}
    {state.authorizationUrl && <p className="task-card-meta">{L.continueHint}</p>}
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
  </div>
}
export function GitHubReviewCard({ row, store, stopVoice }: { row: GitHubAction; store: GitHubStore; stopVoice: () => void }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const [typed, setTyped] = useState('')
  const preview = row.preview || {}
  const statusLabel = (L.status as Record<string, string>)[row.status] || row.status.replaceAll('_', ' ')
  const ready = !row.requiresTypedConfirmation || typed.trim() === (row.confirmationText || '').trim()
  const pull = preview.pull, target = preview.target
  return <div className="workspace-content github-review">
    <p className="workspace-source">GitHub, {row.label}, @{row.account}</p>
    <p><strong>{preview.repo || row.repo || 'GitHub'}</strong> <span className="task-card-badge">{visibility(preview.visibility)}</span></p>
    <p><strong>{preview.summary}</strong> <span className="task-card-badge">{(L.tiers as Record<string, string>)[row.tier] || row.tier}</span> <span className="task-card-badge">{statusLabel}</span></p>
    {target && <p>#{target.number} {target.title}<span className="task-card-meta">, {target.state}</span> <OpenInGitHub url={target.url} stopVoice={stopVoice} /></p>}
    {pull && <p>#{pull.number} {pull.title}<span className="task-card-meta">, {pull.headRef} → {pull.baseRef}, {(pull.headSha || '').slice(0, 7)}, {pull.mergeableState || (pull.mergeable === false ? 'not mergeable' : 'mergeable')}</span>
      <br /><span className="task-card-meta">{L.checks}: {pull.checks.passing} passing, {pull.checks.failing} failing, {pull.checks.pending} pending</span> <OpenInGitHub url={pull.url} stopVoice={stopVoice} /></p>}
    {(preview.warnings || []).map(warning => <p className="orbit-error" key={warning}>{warning}</p>)}
    {preview.body && <DocOr doc={(preview as any).bodyDoc} text={preview.body} open={url => { stopVoice(); defaultOpen(url) }} />}
    {preview.diff && <details open><summary>{L.diff}</summary><CodeBlock text={preview.diff} language="diff" /></details>}
    {row.status === 'pending' && <p>{L.pendingNote} You can also say or type yes{row.requiresTypedConfirmation ? ` (this one needs ${row.confirmationText || 'the repository name'} typed in the message box)` : ''}. Review expires {new Date(row.expiresAt * 1000).toLocaleTimeString()}.</p>}
    {row.status === 'pending' && row.requiresTypedConfirmation && <label className="notion-typed">{L.typedPrompt.replace('{text}', row.confirmationText || '')}
      <input value={typed} onChange={event => setTyped(event.target.value)} autoComplete="off" spellCheck={false} aria-label={L.typedPrompt.replace('{text}', row.confirmationText || '')} /></label>}
    {row.status === 'pending' && <div className="task-card-actions"><button className="primary" disabled={state.busy || !ready} onClick={() => { void store.approve(row, typed) }}>{L.approve}</button><button disabled={state.busy} onClick={() => { void store.cancel(row) }}>{L.reject}</button></div>}
    {row.status === 'unknown' && <><p className="orbit-error">{L.unknownNote}</p><div className="task-card-actions"><button disabled={state.busy} onClick={() => { void store.check(row) }}>{L.checkGithub}</button></div></>}
    {row.result?.url && <OpenInGitHub url={row.result.url} stopVoice={stopVoice} />}
    <details className="card-disclosure"><summary>Details</summary><div>
      <p className="task-card-meta">{L.exactArguments}</p><CodeBlock text={json(row.arguments)} language="json" />
      {row.result != null && <><p className="task-card-meta">{L.result}</p><CodeBlock text={json(row.result)} language="json" /></>}</div></details>
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
    <p className="task-card-meta">{L.untrusted}</p>
  </div>
}
export function GitHubListCard({ data, stopVoice }: { data: Record<string, any>; stopVoice: () => void }) {
  const items: any[] = Array.isArray(data.items) ? data.items : []
  return <div className="workspace-content github-list">
    {items.length === 0 && <p>Nothing found.</p>}
    <ul>{items.map((item, index) => {
      const safe = safeGitHubURL(item.url)
      const text = <><strong>{item.title}</strong>{(() => { const meta = [item.repo !== item.title ? item.repo : '', item.number ? `#${item.number}` : '', item.state, item.author ? `@${item.author}` : ''].filter(Boolean).join(', '); return meta ? <span className="task-card-meta">, {meta}</span> : null })()}</>
      return <li key={item.url || index}>{safe ? <a className="task-row-link" href={safe} target="_blank" rel="noopener noreferrer" onClick={stopVoice}>{text}</a> : text}</li>
    })}</ul>
    <p className="task-card-meta">{L.untrusted}</p>
  </div>
}
export function GitHubItemCard({ data, stopVoice }: { data: Record<string, any>; stopVoice: () => void }) {
  const comments: any[] = Array.isArray(data.comments) ? data.comments : []
  return <div className="workspace-content github-item">
    <p className="task-card-meta">{[data.repo, data.state, data.author ? `@${data.author}` : '', data.visibility ? visibility(data.visibility) : ''].filter(Boolean).join(', ')}</p>
    {data.itemKind === 'pr' && <p className="task-card-meta">{data.head} → {data.base}, {data.mergeableState ? `${data.mergeableState}, ` : ''}{L.checks}: {data.checks?.passing ?? 0} passing, {data.checks?.failing ?? 0} failing, {data.checks?.pending ?? 0} pending</p>}
    {Array.isArray(data.labels) && data.labels.length > 0 && <p className="task-card-meta">{data.labels.join(', ')}</p>}
    {data.body && <DocOr doc={data.bodyDoc} text={data.body} open={url => { stopVoice(); defaultOpen(url) }} />}
    {Array.isArray(data.reviews) && data.reviews.length > 0 && <p className="task-card-meta">Reviews: {data.reviews.map((review: any) => `@${review.author} ${String(review.state || '').toLowerCase()}`).join(', ')}</p>}
    {Array.isArray(data.runs) && <ul>{data.runs.map((run: any, index: number) => {
      const safe = safeGitHubURL(run.url), text = `${run.name}, ${run.conclusion || run.status}, ${run.branch}`
      return <li key={run.id || index}>{safe ? <a className="task-row-link" href={safe} target="_blank" rel="noopener noreferrer" onClick={stopVoice}>{text}</a> : text}</li>
    })}</ul>}
    {comments.length > 0 && <ul className="github-comments">{comments.map((comment, index) => <li key={index}><p className="task-card-meta"><strong>@{comment.author}</strong></p><DocOr doc={comment.doc} text={comment.body} open={url => { stopVoice(); defaultOpen(url) }} /></li>)}</ul>}
    {data.extra && <CodeBlock text={data.extra} language={data.extraLanguage || "diff"} />}
    <OpenInGitHub url={data.url} stopVoice={stopVoice} />
    <p className="task-card-meta">{L.untrusted}</p>
  </div>
}
export function GitHubCodeCard({ data, stopVoice }: { data: Record<string, any>; stopVoice: () => void }) {
  return <div className="workspace-content github-code">
    <p className="task-card-meta">{[data.repo, data.path, data.ref].filter(Boolean).join(', ')}{data.truncated ? ', clipped' : ''}</p>
    {data.doc ? <DocOr doc={data.doc} open={url => { stopVoice(); defaultOpen(url) }} moreHint={L.openInGithub} /> : <CodeBlock text={data.text ?? ""} language={data.language} lines={data.codeKind === "file"} />}
    <OpenInGitHub url={data.url} stopVoice={stopVoice} />
    <p className="task-card-meta">{L.untrusted}</p>
  </div>
}
