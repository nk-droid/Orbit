import { codePointLength, isBlank } from './text'
import config from '../../../../shared/config/screen-awareness.json'
export type ScreenMode = 'snapshot' | 'stream'
export interface ScreenConsent { id: string; owner: string; mode: ScreenMode; question: string; expiresAt: number }
export function screenRequest(args: Record<string, unknown>): { action: ScreenMode | 'status' | 'stop'; question: string } {
  if (Object.keys(args).some(key => !['action', 'question'].includes(key)) || typeof args.action !== 'string' || !['snapshot', 'stream', 'status', 'stop'].includes(args.action) || (args.question !== undefined && typeof args.question !== 'string')) throw Error('Unsupported screen request. Only a user button can confirm capture.')
  const question = typeof args.question === 'string' ? args.question.trim() : config.defaultQuestion
  if (!question || isBlank(question) || codePointLength(question) > 1000 || (['status', 'stop'].includes(args.action) && args.question !== undefined)) throw Error('Use a screen question of 1–1000 characters, or omit it.')
  return { action: args.action as ScreenMode | 'status' | 'stop', question }
}
export function validConsent(pending: ScreenConsent | null, id: string, owner: string, now = Date.now()) {
  return !!pending && pending.id === id && !!owner && pending.owner === owner && now < pending.expiresAt
}
const NAMES_SCREEN = /\b(?:screen|screenshot|screen shot)\b/
const REQUEST_VERB = /\b(?:see|look|read|describe|analy[sz]e|watch|share|capture|screenshot|screen shot|what's|what is|help)\b/
const NEGATION = /\b(?:don't|dont|do not|never|not|no need|stop|can't|cannot|without)\b/
const STREAM_WORD = /\b(?:stream|watch|continuously|live|sharing)\b/
/**
 * Used before cloud submission; the dedicated screen panel owns further questions.
 * Rule (shared/fixtures/screen-consent.json intentRule): split into sentences at . ! ? ; or newline. A sentence asks for the screen
 * when it names the screen and has a request verb, unless it is negated. The first asking sentence decides.
 */
export function screenIntent(text: string): ScreenMode | null {
  for (const raw of String(text).split(/[.!?;\n]+/)) {
    const sentence = raw.toLowerCase().replace(/[\u2019\u2018]/g, "'")
    if (!NAMES_SCREEN.test(sentence) || !REQUEST_VERB.test(sentence) || NEGATION.test(sentence)) continue
    return STREAM_WORD.test(sentence) ? 'stream' : 'snapshot'
  }
  return null
}
