import confirmations from '../../../../shared/config/confirmations.json'
/**
 * Spoken and typed confirmations (docs/features/confirmations.md): the questions the assistant asks and the replies Orbit
 * shows. Texts live once in shared/config/confirmations.json.
 */
export type Via = 'card' | 'voice' | 'typed'
const fill = (template: string, values: Record<string, string>) => template.replace(/\{(\w+)\}/g, (_, key: string) => values[key] ?? '')
export const CONFIRM_MESSAGE = confirmations.message
export type PromptKind = 'single' | 'gmailSend' | 'typed' | 'screen' | 'memory' | 'workflowSave' | 'browserScreenshots'
/** A summary as one sentence: trimmed, with a closing full stop when it has no end mark. */
const sentence = (text: string) => { const value = text.trim(); return !value || /[.!?…]$/.test(value) ? value : value + '.' }
export function confirmPrompt(kind: PromptKind, values: Record<string, string> = {}): string { return fill(confirmations.prompts[kind], values.summary === undefined ? values : { ...values, summary: sentence(values.summary) }) }
/** The question for one review: the backend's own approvalPrompt when it sent one, else built from the shared prompts. */
export function reviewPrompt(backend: unknown, kind: PromptKind, values: Record<string, string>): string {
  return typeof backend === 'string' && backend.trim() ? backend.trim() : confirmPrompt(kind, values)
}
/** What a review's tool result adds for the model: the question and the instruction to ask it once. */
export const reviewFields = (approvalPrompt: string) => ({ approvalPrompt, message: CONFIRM_MESSAGE })
export function replyText(outcome: 'clarify' | 'typed_needed' | 'expired', text?: string): string {
  return fill(outcome === 'clarify' ? confirmations.replies.clarify : outcome === 'typed_needed' ? confirmations.replies.typedNeeded : confirmations.replies.expired, { text: text ?? '' })
}
/** Short wording cards use where approval needs the user. */
export const SPOKEN_OR_TYPED = 'Or say or type yes or no.'
