import confirmations from '../../../../shared/config/confirmations.json'
/**
 * What happened to a review after the user answered (docs/features/confirmations.md). The model only ever prepares a change, so
 * without this it never learns of a tap on Approve or Reject: it kept asking about changes the user had already decided.
 * One note per review, only for reviews asked about in this tab, only when the outcome is final. Notes are facts from the app,
 * framed as such; they carry no approval and can't cause one.
 */
export interface OutcomeNote { text: string; /** Orbit says it aloud; otherwise it's only told. */ speak: boolean }
const FINAL: Record<string, keyof typeof confirmations.outcomes> = { succeeded: 'done', sent: 'done', failed: 'failed', cancelled: 'no', rejected: 'no', undone: 'no', expired: 'expired', unknown: 'unknown' }
const KEY = 'orbit.asked', MAX = 40
const read = (): string[] => { try { const value = JSON.parse(sessionStorage.getItem(KEY) ?? '[]'); return Array.isArray(value) ? value.filter(x => typeof x === 'string') : [] } catch { return [] } }
/** The reviews this tab asked about, kept across a reload so a yes still reaches them. A review another device asked about is never in here. */
export const asked = {
  add(key: string) { try { sessionStorage.setItem(KEY, JSON.stringify([...read().filter(x => x !== key), key].slice(-MAX))) } catch { /* private mode: only this page load */ } },
  has: (key: string) => read().includes(key),
  drop(key: string) { try { sessionStorage.setItem(KEY, JSON.stringify(read().filter(x => x !== key))) } catch { /* nothing kept */ } },
}
export class Outcomes {
  private waiting = new Set<string>()
  private listeners = new Set<(note: OutcomeNote) => void>()
  subscribe = (listener: (note: OutcomeNote) => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  track(source: string, id: string) { const key = `${source}:${id}`; this.waiting.add(key); asked.add(key) }
  asked(source: string, id: string) { const key = `${source}:${id}`; return this.waiting.has(key) || asked.has(key) }
  update(source: string, id: string, status: string, summary: string, message = '') {
    const key = `${source}:${id}`, kind = FINAL[status]
    if (!kind || !this.asked(source, id)) return
    this.waiting.delete(key); asked.drop(key)
    const text = confirmations.outcomes[kind].replace('{summary}', () => summary.trim()).replace('{message}', () => message.trim()).replace(/ {2,}/g, ' ').trim()
    this.listeners.forEach(listener => listener({ text: text.slice(0, 1200), speak: kind !== 'no' && kind !== 'expired' }))
  }
}
