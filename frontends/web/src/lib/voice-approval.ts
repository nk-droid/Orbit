import config from '../../../../shared/config/notion-intents.json'

/**
 * The user's own short yes or no to the assistant's approval question (spec: notion-integration §7.5), from their speech
 * transcript or typed message only, never the model's words or tool output. Same rule on every client:
 * shared/fixtures/voice-approval.json.
 */
const rules = config.voiceApproval
export function decideApproval(raw: unknown): 'yes' | 'no' | null {
  if (typeof raw !== 'string') return null
  const text = raw.toLowerCase().replaceAll('’', "'").replace(/[^a-z0-9' ]/g, ' ').split(' ').filter(Boolean).join(' ')
  if (!text || text.split(' ').length > rules.maxWords) return null
  const padded = ` ${text} `
  if (rules.no.some(phrase => padded.includes(` ${phrase} `))) return 'no' // negation wins
  if (rules.yes.some(phrase => padded.includes(` ${phrase} `))) return 'yes'
  return null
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
  async typed(text: string) { this.heard = ''; await this.hear(text, 'typed').catch(() => null) }
  reset() { this.heard = '' }
}
