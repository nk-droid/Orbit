import { useEffect, useState, useSyncExternalStore } from 'react'
import type { MemoryItem, MemoryStore } from '../lib/memory'
import { hybridSettings } from '../lib/hybrid-task'
import { PanelSwitch } from './OrbitPanel'
import { CardMenu } from './CardMenu'
import { plainMessage } from '../lib/text'

/** Settings → Memory: the two switches, everything remembered, and deletion (requirements 1, 7 and 9.10). */
export function MemorySettings({ store, initialFilter = '' }: { store: MemoryStore; initialFilter?: '' | 'learned' | 'suggested' }) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<'' | 'learned' | 'suggested'>(initialFilter)
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null)
  const [adding, setAdding] = useState('')
  const [error, setError] = useState('')
  const [confirm, setConfirm] = useState<'' | 'memories' | 'conversations'>('')
  const run = (work: () => Promise<unknown>) => { setError(''); void work().catch(failure => setError(plainMessage(failure, 'That didn’t work.'))) }
  useEffect(() => { if (state.enabled) run(() => store.refresh(query, filter)) }, [state.enabled, filter])
  if (!state.loaded) return <p>Loading memory settings…</p>
  if (!state.available) return <p className="task-card-meta">Memory isn’t set up on this Orbit server yet. It needs an encryption key (<code>ORBIT_DATA_KEY</code>).</p>
  const when = (value?: string | null) => value ? new Date(value).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) : ''
  const row = (item: MemoryItem) => <li key={item.id} data-status={item.status}>
    {editing?.id === item.id
      ? <form onSubmit={event => { event.preventDefault(); run(async () => { await store.edit(item.id, { text: editing.text }); setEditing(null) }) }}><input aria-label="Memory text" value={editing.text} maxLength={300} onChange={event => setEditing({ id: item.id, text: event.target.value })} /><button className="primary">Save</button><button type="button" className="quiet" onClick={() => setEditing(null)}>Cancel</button></form>
      : <p>{item.pinned && '📌 '}{item.text}</p>}
    <p className="task-card-meta">{item.status === 'suggested' ? 'Suggested · not saved yet' : item.label}{item.source.by === 'learned' && item.source.inference ? ` ${hybridSettings.sourceLabels[item.source.inference].replace(/^O/, 'o').replace(/^I/, 'i')}` : ''}{item.source.deviceName ? ` · from ${item.source.deviceName}` : ''} · {when(item.createdAt)}{item.lastUsedAt ? ` · used ${when(item.lastUsedAt)}` : ''}</p>
    <div className="task-card-actions">
      {item.status === 'suggested' ? <><button className="primary" onClick={() => run(() => store.confirm(item.id))}>Save</button><button className="quiet" onClick={() => run(() => store.dismiss(item.id))}>Not now</button></>
        : <><button onClick={() => setEditing({ id: item.id, text: item.text })}>Edit</button><button onClick={() => run(() => store.edit(item.id, { pinned: !item.pinned }))}>{item.pinned ? 'Unpin' : 'Pin'}</button><button className="destructive" onClick={() => run(() => store.remove(item.id))}>Delete</button></>}
    </div>
  </li>
  return <div className="memory-settings">
    <PanelSwitch voice="memory_enabled" checked={state.enabled} onChange={enabled => run(() => store.configure({ enabled, offered: true }))}>Remember conversations and facts across my devices</PanelSwitch>
    {state.enabled && <PanelSwitch voice="memory_learn" checked={state.learn} onChange={learn => run(() => store.configure({ learn }))}>Learn from conversations</PanelSwitch>}
    <p className="task-card-meta">Conversations are kept 24 hours so you can continue on another device; facts stay until you delete them. Everything is stored encrypted on Orbit’s server and sent to Gemini through Firebase AI Logic at the start of each conversation. With learning on, what you said is read once more afterwards to find lasting facts: on this device when it can, otherwise by Gemini in the cloud. Health, money, beliefs, credentials and exact addresses are never learned automatically.</p>
    {!state.enabled && <p className="task-card-meta">Memory is off. Anything already saved stays until you delete it.</p>}
    {state.enabled && <>
      <form className="memory-search" onSubmit={event => { event.preventDefault(); run(() => store.refresh(query, filter)) }}>
        <input aria-label="Search memories" placeholder="Search memories" value={query} onChange={event => setQuery(event.target.value)} />
        <select aria-label="Show" value={filter} onChange={event => setFilter(event.target.value as typeof filter)}><option value="">All</option><option value="learned">Learned</option><option value="suggested">Suggestions</option></select>
      </form>
      {state.items.length ? <ul className="memory-list">{state.items.map(row)}</ul> : <p className="task-card-meta">Nothing remembered{filter ? ' here' : ' yet'}.</p>}
      <form className="memory-search" onSubmit={event => { event.preventDefault(); if (adding.trim()) run(async () => { await store.add(adding.trim()); setAdding('') }) }}>
        <input aria-label="Add a memory" placeholder="Add something for Orbit to remember" maxLength={300} value={adding} onChange={event => setAdding(event.target.value)} /><button className="primary">Add</button>
      </form>
    </>}
    <div className="task-card-actions">
      {confirm === 'memories' ? <><button className="destructive" onClick={() => run(async () => { await store.removeAll(); setConfirm('') })}>Delete all memories</button><button className="quiet" onClick={() => setConfirm('')}>Keep them</button></>
        : confirm === 'conversations' ? <><button className="destructive" onClick={() => run(async () => { await store.forgetAllConversations(); setConfirm('') })}>Delete conversation history</button><button className="quiet" onClick={() => setConfirm('')}>Keep it</button></>
        : <CardMenu className="delete-menu" label="Delete…" items={[{ label: 'Delete all memories…', destructive: true, onClick: () => setConfirm('memories') }, { label: 'Delete conversation history…', destructive: true, onClick: () => setConfirm('conversations') }]} />}
    </div>
    {error && <p className="orbit-error" role="alert">{error}</p>}
  </div>
}
