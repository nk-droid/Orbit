/** The current voice session's transcripts, verbatim, with the cards shown where they appeared. Memory only: cleared when the session ends or the user signs out. */
export interface ConversationEntry { id: number; role: 'user' | 'orbit' | 'card' | 'divider'; text: string; cardId?: string; device?: string; replayed?: boolean }
export class ConversationLog {
  private entries: ConversationEntry[] = []
  private counter = 0
  private open: 'user' | 'orbit' | null = null
  private listeners = new Set<() => void>()
  snapshot = () => this.entries
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  private emit() { this.entries = [...this.entries]; this.listeners.forEach(listener => listener()) }
  private add(role: 'user' | 'orbit', text: string) {
    if (!text) return
    const last = this.entries.at(-1)
    if (last && last.role === role && this.open === role) this.entries[this.entries.length - 1] = { ...last, text: last.text + text }
    else this.entries.push({ id: ++this.counter, role, text })
    this.open = role; this.emit()
  }
  input(text: string) { this.add('user', text) }
  output(text: string) { this.add('orbit', text) }
  /** A card that appeared during the conversation. */
  card(title: string, cardId?: string) { this.open = null; this.entries.push({ id: ++this.counter, role: 'card', text: title, cardId }); this.emit() }
  endTurn() { this.open = null }
  /** Earlier turns from another device (or an earlier session), shown above a divider. Never uploaded again. */
  replay(turns: { role: 'user' | 'orbit' | 'card'; text: string; device?: { displayName?: string } | null }[], line: string) {
    const earlier = turns.map(turn => ({ id: ++this.counter, role: turn.role, text: turn.text, device: turn.device?.displayName, replayed: true }))
    this.entries = [...earlier, { id: ++this.counter, role: 'divider', text: line, replayed: true }, ...this.entries]; this.open = null; this.emit()
  }
  /** A typed message (voice input arrives as transcription instead). */
  typed(text: string) { this.open = null; this.add('user', text); this.open = null }
  clear() { this.entries = []; this.open = null; this.emit() }
}
