import { useState } from 'react'
import { continuedLine, type MemoryItem, type MemoryStore } from '../lib/memory'
import { SourceBadge, useContinueTitle } from './HybridActions'
import { plainMessage } from '../lib/text'
import { useCardCommand } from '../lib/card-commands'

export interface MemoryActions { onContinue: (yes: boolean) => void; onReview: () => void }
/** The body of a memory card: offer, continue, saved, suggestion, learned or forgotten. Buttons call the memory store; the model has no path to them. */
export function MemoryCard({ data, store, actions }: { data: Record<string, any>; store: MemoryStore; actions: MemoryActions }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [undone, setUndone] = useState<string[]>([])
  const act = (work: () => Promise<unknown>) => { setBusy(true); setError(''); void work().catch(failure => setError(plainMessage(failure, 'That didn’t work.'))).finally(() => setBusy(false)) }
  const key = String(data.key ?? '')
  const title = useContinueTitle(key === 'continue' ? data.conversation?.id : undefined, id => store.peek(id))
  const offersContinue = key === 'continue' && !data.resolved && !busy
  useCardCommand('continue', offersContinue ? () => actions.onContinue(true) : null)
  useCardCommand('startFresh', offersContinue ? () => actions.onContinue(false) : null)
  if (data.resolved) return <p role="status">{data.resolved}</p>
  const memory = data.memory as MemoryItem | undefined
  const body = (() => {
    if (key === 'offer') return <>
      <p>Orbit can remember your conversations for 24 hours so you can carry on from another device, keep facts you ask it to, and learn lasting facts about you from what you say.</p>
      <p className="task-card-meta">Stored encrypted on Orbit’s server and sent to Gemini through Firebase AI Logic at the start of each conversation. You can see, edit and delete everything in Settings → Memory.</p>
      <div className="task-card-actions"><button className="primary" disabled={busy} onClick={() => act(() => store.configure({ enabled: true, offered: true }))}>Turn on memory</button><button disabled={busy} onClick={() => act(() => store.configure({ offered: true }))}>Not now</button></div>
    </>
    if (key === 'continue') return <>
      <p>{data.conversation ? continuedLine(data.conversation).replace('Continued from', 'Carry on the conversation from') + '?' : 'Carry on your last conversation?'}</p>
      {title && <p className="task-card-meta">“{title.text}” <SourceBadge source={title.source} /></p>}
      <div className="task-card-actions"><button disabled={busy} onClick={() => actions.onContinue(true)}>Continue</button><button disabled={busy} onClick={() => actions.onContinue(false)}>Start fresh</button></div>
    </>
    if (key.startsWith('suggestion:') && memory) return <>
      <p>“{memory.text}”</p><p className="task-card-meta">Nothing is saved unless you tap Save, or say or type yes.</p>
      <div className="task-card-actions"><button className="primary" disabled={busy} onClick={() => act(() => store.confirm(memory.id, 'card'))}>Save</button><button disabled={busy} onClick={() => act(() => store.dismiss(memory.id))}>Not now</button></div>
    </>
    if ((key.startsWith('saved:') || key.startsWith('forgot:')) && memory) return <>
      <p>“{memory.text}”</p><p className="task-card-meta">{key.startsWith('saved:') ? 'Saved to memory on all your devices.' : 'Removed from memory on all your devices.'}</p>
      <div className="task-card-actions"><button disabled={busy} onClick={() => act(() => store.undo(memory.id, key))}>Undo</button></div>
    </>
    if (key === 'learned') return <>
      <ul className="memory-learned">{(data.items as MemoryItem[]).map(item => <li key={item.id}>{undone.includes(item.id) ? <s>{item.text}</s> : item.text}
        {!undone.includes(item.id) && <button className="task-plan-link" disabled={busy} onClick={() => act(async () => { await store.undo(item.id); setUndone(list => [...list, item.id]) })}>Undo</button>}</li>)}</ul>
      <p className="task-card-meta">Learned from what you said. Health, money, beliefs, credentials and exact addresses are never learned.</p>
      <div className="task-card-actions"><button onClick={actions.onReview}>Review</button></div>
    </>
    return null
  })()
  return <div className="memory-card">{body}{error && <p className="orbit-error" role="alert">{error}</p>}</div>
}
