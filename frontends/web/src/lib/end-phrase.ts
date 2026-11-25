import voice from '../../../../shared/config/voice.json'
const phrases = new Set(voice.endPhrases.map(normalize))
/** Lowercase, trim, drop surrounding quotes and trailing punctuation (. ! ? , ; : and quotes) and collapse spaces. */
function normalize(raw: string): string {
  const text = raw.toLowerCase().replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"').replace(/\s+/g, ' ').trim()
  return text.replace(/^["'\s]+/, '').replace(/[\s.!?,;:"']+$/, '').replace(/\s+/g, ' ').trim()
}
/** True when the user's own words (transcript or typed, never model output) are exactly an end phrase from voice.json. */
export function isEndPhrase(text: unknown): boolean {
  return typeof text === 'string' && phrases.has(normalize(text))
}
