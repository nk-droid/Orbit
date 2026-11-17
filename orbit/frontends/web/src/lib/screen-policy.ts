import config from '../../../../shared/config/screen-awareness.json'
export type ScreenMode = 'snapshot' | 'stream'
export interface ScreenConsent { id: string; owner: string; mode: ScreenMode; question: string; expiresAt: number }
export function screenRequest(args: Record<string, unknown>): { action: ScreenMode | 'status' | 'stop'; question: string } {
  if (Object.keys(args).some(key => !['action', 'question'].includes(key)) || typeof args.action !== 'string' || !['snapshot', 'stream', 'status', 'stop'].includes(args.action) || (args.question !== undefined && typeof args.question !== 'string')) throw Error('Unsupported screen request. Only a user button can confirm capture.')
  const question = typeof args.question === 'string' ? args.question.trim() : config.defaultQuestion
  if (!question || question.length > 1000 || (['status', 'stop'].includes(args.action) && args.question !== undefined)) throw Error('Use a screen question of 1–1000 characters, or omit it.')
  return { action: args.action as ScreenMode | 'status' | 'stop', question }
}
export function validConsent(pending: ScreenConsent | null, id: string, owner: string, now = Date.now()) {
  return !!pending && pending.id === id && !!owner && pending.owner === owner && now < pending.expiresAt
}
/** Used before cloud submission; the dedicated screen panel owns further questions. */
export function screenIntent(text: string): ScreenMode | null {
  if (/\b(?:stop|end)\b.*\b(?:screen|sharing)\b/i.test(text)) return null
  if (!/\b(?:screen|screenshot|screen shot)\b/i.test(text)) return null
  if (!/\b(?:see|look|read|describe|analy[sz]e|watch|share|capture|screenshot|screen shot|what(?:'s| is)|help)\b/i.test(text)) return null
  return /\b(?:stream|watch|continuously|live|sharing)\b/i.test(text) ? 'stream' : 'snapshot'
}
