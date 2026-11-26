import settings from '../../../../shared/config/settings.json'
/**
 * Card buttons, settings rows and toggles named in the user's own words (docs/features/confirmations.md, "Buttons and
 * settings by voice or typing"). Pure matcher; the rules live once in shared/config/settings.json `controls` and are
 * replayed from shared/fixtures/voice-controls.json on every client.
 */
export interface VoiceControl { id: string; label: string; kind: 'button' | 'toggle'; aliases?: string[]; destructive?: boolean }
export type ControlMatch =
  | { outcome: 'press' | 'confirm'; control: VoiceControl }
  | { outcome: 'toggle'; control: VoiceControl; value: 'on' | 'off' }
  | { outcome: 'ambiguous'; label: string }
export type ControlRules = typeof settings.controls
export const controlRules: ControlRules = settings.controls
export const controlReplies = settings.controls.replies
export const fillReply = (template: string, label: string) => template.replace('{label}', label)
export const normaliseWords = (raw: string) => raw.toLowerCase().replaceAll('’', "'").replace(/[^a-z0-9' ]/g, ' ').split(' ').filter(Boolean).join(' ')
const startsWith = (words: string[], phrase: string[]) => phrase.length <= words.length && phrase.every((word, index) => words[index] === word)
const phraseWords = (phrase: string) => phrase.split(' ')

export function matchControl(text: unknown, controls: readonly VoiceControl[], rules: ControlRules = controlRules): ControlMatch | null {
  if (typeof text !== 'string') return null
  let words = normaliseWords(text).split(' ').filter(Boolean)
  if (words[0] === 'please') words = words.slice(1)
  if (words.at(-1) === 'please') words = words.slice(0, -1)
  if (!words.length || words.length > rules.maxWords) return null
  const excluded = new Set(rules.excluded.map(normaliseWords))
  const confirm = new Set(rules.confirm.map(normaliseWords))
  const names = (control: VoiceControl) => [control.label, ...(control.aliases ?? [])].map(normaliseWords).filter(Boolean)
  const usable = controls.filter(control => !excluded.has(normaliseWords(control.label)))
  const pick = (candidates: string[], kind: VoiceControl['kind']) => {
    const found: VoiceControl[] = []
    for (const control of usable) if (control.kind === kind && names(control).some(name => candidates.includes(name)) && !found.includes(control)) found.push(control)
    return found
  }
  const decide = (found: VoiceControl[]): ControlMatch | null => found.length > 1 ? { outcome: 'ambiguous', label: found[0].label } : null
  // Toggle command: "turn on X", "switch on X", "enable X", "turn X on" (value on) and the off forms.
  for (const [value, prefixes] of [['on', rules.on], ['off', rules.off]] as const) {
    for (const prefix of prefixes) {
      const lead = phraseWords(prefix)
      if (startsWith(words, lead) && words.length > lead.length) return toggle(pick([words.slice(lead.length).join(' ')], 'toggle'), value)
    }
    if (words[0] === 'turn' && words.length > 2 && words.at(-1) === value) return toggle(pick([words.slice(1, -1).join(' ')], 'toggle'), value)
  }
  // Otherwise a press: one optional leading verb (with an optional "on" or "the") and one optional trailing "button".
  const bodies: string[][] = [words]
  for (const verb of rules.verbs) {
    const lead = phraseWords(verb)
    if (!startsWith(words, lead) || words.length === lead.length) continue
    let rest = words.slice(lead.length)
    if ((rest[0] === 'on' || rest[0] === 'the') && rest.length > 1) rest = rest.slice(1)
    bodies.push(rest)
  }
  const candidates = bodies.flatMap(body => body.at(-1) === 'button' && body.length > 1 ? [body.join(' '), body.slice(0, -1).join(' ')] : [body.join(' ')])
  const found = pick(candidates, 'button')
  if (found.length === 1) {
    const control = found[0]
    return control.destructive || confirm.has(normaliseWords(control.label)) ? { outcome: 'confirm', control } : { outcome: 'press', control }
  }
  return decide(found)
  function toggle(found: VoiceControl[], value: 'on' | 'off'): ControlMatch | null { return found.length === 1 ? { outcome: 'toggle', control: found[0], value } : decide(found) }
}
