import config from '../../../../shared/config/notion-intents.json'
import confirmations from '../../../../shared/config/confirmations.json'

/**
 * The user's own short yes or no to the assistant's approval question (spec: notion-integration §7.5), from their speech
 * transcript or typed message only, never the model's words or tool output. Same rule on every client:
 * shared/fixtures/voice-approval.json.
 */
const rules = config.voiceApproval
const normalise = (raw: string) => raw.toLowerCase().replaceAll('’', "'").replace(/[^a-z0-9' ]/g, ' ').split(' ').filter(Boolean).join(' ')
export type CardCommand = 'approveAll' | 'rejectAll' | 'undo' | 'summarize' | 'shorter' | 'friendlier' | 'continue' | 'startFresh'
const phrases = Object.fromEntries(Object.entries(confirmations.phrases).filter(([, list]) => Array.isArray(list))) as Record<CardCommand, string[]>
/** A card command in the user's own words: the whole message (one leading or trailing "please" ignored) must be one phrase. */
export function cardCommand(raw: unknown): CardCommand | null {
  if (typeof raw !== 'string') return null
  let words = normalise(raw).split(' ').filter(Boolean)
  if (words[0] === 'please') words = words.slice(1); else if (words.at(-1) === 'please') words = words.slice(0, -1)
  const text = words.join(' ')
  if (!text) return null
  for (const [command, list] of Object.entries(phrases)) if (list.includes(text)) return command as CardCommand
  return null
}
export function decideApproval(raw: unknown): 'yes' | 'no' | null {
  if (typeof raw !== 'string') return null
  const text = normalise(raw)
  if (!text || text.split(' ').length > rules.maxWords) return null
  const padded = ` ${text} `
  if (rules.no.some(phrase => padded.includes(` ${phrase} `))) return 'no' // negation wins
  return wholeYes(text.split(' ')) ? 'yes' : null
}
/** A yes must be the whole message: yes phrases and fillers only, with at least one yes. "yes but change the time" decides nothing. */
function wholeYes(words: string[]) {
  const reached = new Map<number, boolean>([[0, false]]) // position → whether a yes phrase was used to get there
  for (let at = 0; at < words.length; at++) {
    if (!reached.has(at)) continue
    for (const [phrases, isYes] of [[rules.yes, true], [rules.filler, false]] as const) for (const phrase of phrases) {
      const parts = phrase.split(' '), end = at + parts.length
      if (parts.every((part, index) => words[at + index] === part)) reached.set(end, reached.get(end) || isYes || !!reached.get(at))
    }
  }
  return reached.get(words.length) === true
}
/**
 * Collects the user's own speech transcript for one turn and hands it over once the turn's words are complete (the model
 * starts answering, calls a tool, or the turn ends). Only input transcription and typed messages go in; model output never does.
 */
export class UserAnswer {
  private heard = ''
  constructor(private hear: (text: string, via: 'voice' | 'typed') => Promise<unknown>) {}
  speech(chunk: string) { this.heard += chunk }
  async boundary() { const text = this.heard.trim(); this.heard = ''; if (text) await this.hear(text, 'voice').catch(() => null) }
  async typed(text: string) { this.heard = ''; return this.hear(text, 'typed').catch(() => null) }
  reset() { this.heard = '' }
}
