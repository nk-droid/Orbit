import voice from '../../../../shared/config/voice.json'
const phrases = new Set(voice.endPhrases.map(normalize))
/** Lowercase, trim, drop surrounding quotes and trailing . ! ? and collapse spaces. */
function normalize(raw: string): string {
  let text = raw.toLowerCase().replaceAll('’', "'").replace(/\s+/g, ' ').trim()
  text = text.replace(/^["'“”‘]+/, '').replace(/["'“”’]+$/, '')
  text = text.replace(/[.!?]+["'“”’]*$/, '').replace(/["'“”’]+$/, '').replace(/\s+/g, ' ').trim()
  return text
}
/** True when the user's own words (transcript or typed, never model output) are exactly an end phrase from voice.json. */
export function isEndPhrase(text: unknown): boolean {
  return typeof text === 'string' && phrases.has(normalize(text))
}
