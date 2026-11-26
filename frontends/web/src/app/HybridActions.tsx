import { useEffect, useState } from 'react'
import { CardMenu } from './CardMenu'
import { framed, hybridSettings, runHybrid, sourceLabel, type InferenceOrigin } from '../lib/hybrid-task'
import { rewriteTarget, type WorkspaceAction, type WorkspaceStore } from '../lib/workspace'
import { plainMessage } from '../lib/text'
import { useCardCommand } from '../lib/card-commands'

/** "On this device" or "In the cloud", shown with every hybrid result (requirement 2.2). */
export function SourceBadge({ source }: { source: InferenceOrigin }) {
  return <span className="task-card-badge" data-source={source} title={hybridSettings.notice}>{sourceLabel(source)}</span>
}
const message = (error: unknown) => plainMessage(error, 'That didn’t work.')

/** Summarize on a mail thread or Chat messages card. Shown here only: never sent to the conversation, stored or synced. */
export function CardSummary({ text }: { text: string }) {
  const [state, setState] = useState<{ busy: boolean; summary?: string; source?: InferenceOrigin; error?: string }>({ busy: false })
  const run = () => {
    setState({ busy: true })
    void runHybrid<string>({ task: 'card_summary', prompt: framed(text) })
      .then(result => setState({ busy: false, summary: result.value, source: result.source }))
      .catch(error => setState({ busy: false, error: message(error) }))
  }
  // "Summarize" in the user's own words does what the button does (the hybrid cloud setting still applies).
  useCardCommand('summarize', text.trim() && !state.summary && !state.busy ? run : null)
  if (!text.trim()) return null
  return <section className="hybrid-summary" aria-label="Summary">
    {state.summary ? <><p>{state.summary}</p><p className="task-card-meta">Summary {state.source && <SourceBadge source={state.source} />} · may miss details; the messages above are the source.</p></>
      : <button className="icon-button sm summarize-button" aria-label="Summarize" title="Summarize" disabled={state.busy} onClick={run}><span aria-hidden="true">{state.busy ? '…' : '✦'}</span></button>}
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
  </section>
}

/** Shorter and Friendlier on a pending email or Chat review. The rewrite becomes a new review that still needs Send or Post. */
export function DraftRewrite({ row, store }: { row: WorkspaceAction; store: WorkspaceStore }) {
  const [state, setState] = useState<{ busy: string; error?: string; source?: InferenceOrigin }>({ busy: '' })
  const target = rewriteTarget(row)
  const available = !!target && row.status === 'pending'
  const rewrite = (style: keyof typeof hybridSettings.tasks.draft_rewrite.styles) => {
    setState({ busy: style })
    void (async () => {
      const result = await runHybrid<string>({ task: 'draft_rewrite', instruction: `${hybridSettings.tasks.draft_rewrite.styles[style]} ${hybridSettings.tasks.draft_rewrite.instruction}`, prompt: framed(target!.text) })
      await store.rewrite(row, result.value)
      setState({ busy: '', source: result.source })
    })().catch(error => setState({ busy: '', error: message(error) }))
  }
  useCardCommand('shorter', available && !state.busy ? () => rewrite('shorter') : null)
  useCardCommand('friendlier', available && !state.busy ? () => rewrite('friendlier') : null)
  if (!available || !target) return null
  return <div className="hybrid-rewrite">
    <div className="task-card-actions"><CardMenu label={state.busy ? 'Rewriting…' : 'Rewrite'} disabled={!!state.busy} items={[{ label: 'Shorter', onClick: () => rewrite('shorter') }, { label: 'Friendlier', onClick: () => rewrite('friendlier') }]} /></div>
    <p className="task-card-meta">Rewriting makes a new draft for you to review. Nothing is sent until you approve it.</p>
    {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
  </div>
}

/** A short title for the continue card, written from the conversation's last turns. Falls back to nothing. */
export function useContinueTitle(conversationId: string | undefined, peek: (id: string) => Promise<{ role: string; text: string }[]>) {
  const [title, setTitle] = useState<{ text: string; source: InferenceOrigin } | null>(null)
  useEffect(() => {
    if (!conversationId) return
    let live = true
    void (async () => {
      const turns = await peek(conversationId)
      if (!turns.length) return
      const result = await runHybrid<string>({ task: 'continue_title', prompt: framed(turns.map(turn => `${turn.role === 'user' ? 'User' : 'Orbit'}: ${turn.text}`).join('\n')) })
      if (live) setTitle({ text: result.value, source: result.source })
    })().catch(() => { /* the card keeps its default text */ })
    return () => { live = false }
  }, [conversationId])
  return title
}

/** A suggested name and description for a saved-workflow draft, from its step metadata. The user edits before applying. */
export function WorkflowNameSuggestion({ steps, onApply, busy }: { steps: string[]; onApply: (name: string, description: string) => void; busy: boolean }) {
  const [state, setState] = useState<{ working: boolean; name?: string; description?: string; source?: InferenceOrigin; error?: string }>({ working: false })
  if (!steps.length) return null
  const suggest = () => {
    setState({ working: true })
    void runHybrid<{ name: string; description: string }>({ task: 'workflow_title', prompt: framed(steps.map((step, index) => `${index + 1}. ${step}`).join('\n')),
      validate: value => typeof value?.name === 'string' && value.name.trim().length > 0 && typeof value?.description === 'string' })
      .then(result => setState({ working: false, name: result.value.name.trim().slice(0, 40), description: result.value.description.trim().slice(0, 140), source: result.source }))
      .catch(error => setState({ working: false, error: message(error) }))
  }
  if (state.name === undefined) return <p>{state.error ? <span className="orbit-error" role="alert">{state.error} </span> : null}<button className="task-plan-link" disabled={state.working} onClick={suggest}>{state.working ? 'Suggesting…' : 'Suggest a name'}</button></p>
  return <form className="hybrid-name" onSubmit={event => { event.preventDefault(); if (state.name?.trim()) onApply(state.name.trim(), state.description?.trim() ?? '') }}>
    <label>Name <input value={state.name} maxLength={40} onChange={event => setState({ ...state, name: event.target.value })} /></label>
    <label>Description <input value={state.description ?? ''} maxLength={140} onChange={event => setState({ ...state, description: event.target.value })} /></label>
    <p className="task-card-meta">Suggested {state.source && <SourceBadge source={state.source} />}. Edit before using it.</p>
    <div className="task-card-actions"><button disabled={busy || !state.name?.trim()}>Use this name</button><button type="button" onClick={() => setState({ working: false })}>Dismiss</button></div>
  </form>
}
