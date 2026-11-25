import { codePointLength, isBlank } from './text'
/** Rules for the typed-message composer. Sending is refused out loud when over the limit; text is never cut short. */
export const MESSAGE_LIMIT = 2000
export const COUNTER_FROM = 1800
export const MESSAGE_TOO_LONG = `That message is too long. Shorten it to ${MESSAGE_LIMIT} characters or fewer.`
/** `blank` means nothing to send (no message shown); `too_long` carries the message to show. */
export function checkMessage(value: string): { ok: true } | { ok: false; reason: 'blank' | 'too_long'; message: string | null } {
  if (isBlank(value)) return { ok: false, reason: 'blank', message: null }
  if (codePointLength(value) > MESSAGE_LIMIT) return { ok: false, reason: 'too_long', message: MESSAGE_TOO_LONG }
  return { ok: true }
}
/** "1950/2000" once the text reaches 1800 characters, otherwise nothing. */
export function composerCounter(value: string): string | null {
  const count = codePointLength(value)
  return count >= COUNTER_FROM ? `${count}/${MESSAGE_LIMIT}` : null
}
/** After a failed send: put the text back only when the composer is still empty. Never merged with newer text. */
export const restoreComposer = (current: string, sent: string) => current === '' ? sent : current
