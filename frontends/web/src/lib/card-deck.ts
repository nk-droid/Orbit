import definition from '../../../../shared/config/card-tool.json'

/** Pure card-deck rules (spec: .kiro/specs/card-controls/design.md §6), replayed from shared/fixtures/card-deck.json. */
const settings = definition.manageCards
export type CloseBy = 'user' | 'model'
export interface DeckResult { result: string; evicted?: string[]; closed?: number; remaining?: number }
export interface DeckAdapter<T> { id(card: T): string; attention(card: T): boolean; trusted(card: T): boolean; minimized(card: T): boolean; withMinimized(card: T, value: boolean): T }

/** Whether a card's underlying task waits on the user. Computed from trusted client state only. */
export function needsAttention(kind: string, status?: string, submitted = false) {
  const rule = (settings.attention as Record<string, string | string[]>)[kind]
  if (rule === undefined) return false
  if (rule === 'unsubmitted') return !submitted
  if (rule === 'unsaved') return status !== 'saved'
  return Array.isArray(rule) && rule.includes(status ?? '')
}

export class CardDeck<T> {
  items: T[] = []
  maximized: string | null = null
  suppressed = new Set<string>()
  undoEntry: { by: CloseBy; entries: { card: T; index: number }[]; maximized: string | null } | null = null
  constructor(private card: DeckAdapter<T>, readonly softMax = settings.softMax, readonly hardMax = settings.hardMax) {}
  private index(id: string) { return this.items.findIndex(item => this.card.id(item) === id) }

  add(next: T, explicit = false): DeckResult {
    const id = this.card.id(next), at = this.index(id)
    if (at >= 0) {
      this.items[at] = this.card.withMinimized(next, this.card.minimized(this.items[at]))
      if (explicit) this.restore(id)
      return { result: 'updated' }
    }
    if (this.suppressed.has(id) && !explicit) return { result: 'suppressed' }
    if (this.items.length >= this.hardMax && !this.card.trusted(next)) return { result: 'full' }
    this.suppressed.delete(id)
    this.undoEntry = null // a new card changes positions, so an older close can't be undone
    this.items.push(this.card.withMinimized(next, false))
    const evicted: string[] = []
    while (this.items.length > this.softMax) {
      const victim = this.items.slice(0, -1).find(item => !this.card.attention(item) && this.card.id(item) !== this.maximized)
      if (!victim) break
      this.items = this.items.filter(item => item !== victim); evicted.push(this.card.id(victim))
    }
    return { result: 'added', evicted }
  }
  minimize(id: string): DeckResult {
    const at = this.index(id); if (at < 0) return { result: 'not_found' }
    this.items[at] = this.card.withMinimized(this.items[at], true)
    if (this.maximized === id) this.maximized = null
    return { result: 'ok' }
  }
  restore(id: string): DeckResult {
    const at = this.index(id); if (at < 0) return { result: 'not_found' }
    const [item] = this.items.splice(at, 1); this.items.push(this.card.withMinimized(item, false))
    return { result: 'ok' }
  }
  maximize(id: string): DeckResult {
    const at = this.index(id); if (at < 0) return { result: 'not_found' }
    this.items[at] = this.card.withMinimized(this.items[at], false); this.maximized = id
    return { result: 'ok' }
  }
  unmaximize(): DeckResult { this.maximized = null; return { result: 'ok' } }
  private remove(ids: string[], by: CloseBy) {
    const maximized = this.maximized !== null && ids.includes(this.maximized) ? this.maximized : null
    const entries = ids.map(id => { const index = this.index(id); return { card: this.items[index], index } })
    for (const { card } of entries) {
      const id = this.card.id(card)
      this.items = this.items.filter(item => this.card.id(item) !== id)
      if (this.card.trusted(card)) this.suppressed.add(id)
      if (this.maximized === id) this.maximized = null
    }
    if (entries.length) this.undoEntry = { by, entries, maximized }
  }
  close(id: string, by: CloseBy): DeckResult {
    const at = this.index(id); if (at < 0) return { result: 'not_found' }
    if (by === 'model' && this.card.attention(this.items[at])) return { result: 'needs_user' }
    this.remove([id], by); return { result: 'closed' }
  }
  closeAll(by: CloseBy): DeckResult {
    const ids = this.items.filter(item => !this.card.attention(item)).map(item => this.card.id(item))
    this.remove(ids, by)
    return { result: 'ok', closed: ids.length, remaining: this.items.length }
  }
  minimizeAll(): DeckResult { this.items = this.items.map(item => this.card.withMinimized(item, true)); this.maximized = null; return { result: 'ok' } }
  restoreAll(): DeckResult { this.items = this.items.map(item => this.card.withMinimized(item, false)); return { result: 'ok' } }
  undo(by: CloseBy): DeckResult {
    const entry = this.undoEntry
    if (!entry || (by === 'model' && entry.by !== 'model')) return { result: 'nothing' }
    for (const { card, index } of [...entry.entries].sort((a, b) => a.index - b.index)) {
      const id = this.card.id(card)
      if (this.index(id) >= 0) continue
      this.suppressed.delete(id)
      this.items.splice(Math.min(index, this.items.length), 0, card)
    }
    if (entry.maximized && this.maximized === null && this.index(entry.maximized) >= 0) this.maximized = entry.maximized
    this.undoEntry = null
    return { result: 'restored' }
  }
  expireUndo(): DeckResult { this.undoEntry = null; return { result: 'ok' } }
  reset() { this.items = []; this.maximized = null; this.suppressed.clear(); this.undoEntry = null }
  state() {
    return { cards: this.items.map(item => ({ id: this.card.id(item), minimized: this.card.minimized(item), attention: this.card.attention(item) })),
      maximized: this.maximized, suppressed: [...this.suppressed].sort(), undo: this.undoEntry && { by: this.undoEntry.by, ids: this.undoEntry.entries.map(entry => this.card.id(entry.card)) } }
  }
}
