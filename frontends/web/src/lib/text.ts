/** Shared text rules: what counts as empty, how long a text is, and how to cut it. Backend limits count code points (Python len). */
const INVISIBLE = /[\p{Cf}\u3164\u115F\u1160\uFFA0]/gu
const BIDI_AND_ZERO_WIDTH = /[\u202A-\u202E\u2066-\u2069\u200E\u200F\u200B-\u200D\u2060\uFEFF]/g
/** Text without format characters (Unicode Cf) and the Hangul filler characters, which render as nothing. */
export const stripInvisible = (value: string) => value.replace(INVISIBLE, '')
/** True when nothing visible is left after removing whitespace and invisible characters. */
export const isBlank = (value: unknown) => typeof value !== 'string' || stripInvisible(value).trim() === ''
export const stripBidiAndZeroWidth = (value: string) => value.replace(BIDI_AND_ZERO_WIDTH, '')
/** Length in code points, as the backend counts. */
export const codePointLength = (value: string) => { let count = 0; for (const _ of value) count++; return count }
type Segmenter = { segment(input: string): Iterable<{ segment: string }> }
const segmenter: Segmenter | null = (() => { try { const ctor = (Intl as unknown as { Segmenter?: new (locale?: string, options?: { granularity: 'grapheme' }) => Segmenter }).Segmenter; return ctor ? new ctor(undefined, { granularity: 'grapheme' }) : null } catch { return null } })()
/** The first `max` code points, cut on a grapheme boundary when the platform can segment, and never inside a surrogate pair. */
export function truncate(value: string, max: number): string {
  if (max <= 0) return ''
  if (codePointLength(value) <= max) return value
  let out = '', used = 0
  if (segmenter) {
    for (const { segment } of segmenter.segment(value)) {
      const size = codePointLength(segment)
      if (used + size > max) break
      out += segment; used += size
    }
    if (out) return out
  }
  out = ''; used = 0
  for (const char of value) { if (used >= max) break; out += char; used++ }
  return out
}
/** Our own fixed messages pass through; exceptions thrown by the platform or a library (RangeError, TypeError, SyntaxError, DOMException) never reach the user or the model. */
export const plainMessage = (error: unknown, fallback: string) => error instanceof Error && !(error instanceof RangeError) && !(error instanceof TypeError) && !(error instanceof SyntaxError) && !(typeof DOMException !== 'undefined' && error instanceof DOMException) ? error.message : fallback
