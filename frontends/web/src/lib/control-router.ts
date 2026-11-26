import { decideApproval } from './voice-approval'
import { controlReplies, fillReply, matchControl, normaliseWords, type VoiceControl } from './voice-controls'
/**
 * Finds the controls the user can see (cards and Orbit panels) and routes their own words to one of them
 * (docs/features/confirmations.md, "Buttons and settings by voice or typing"). Nothing here reads model output.
 */
export interface RunnableControl extends VoiceControl {
  /** Current state of a toggle. */
  state?: boolean
  /** Presses the control, or sets a toggle to `value`. May return the text to show instead of the standard "Done" line. */
  run: (value?: 'on' | 'off') => unknown
  /** False once the element left the page (a menu that closed, a card that went away). */
  alive?: () => boolean
  /** A registered setting id (or the setting an on-screen switch stands for). */
  settingId?: string
}
const SELECTOR = 'button, [role="switch"], [role="menuitem"], input[type="checkbox"], a[role="button"], a.browser-handoff, a.workspace-continue, a.file-open'
const hiddenStyle = (element: Element) => { try { const style = getComputedStyle(element); return style.display === 'none' || style.visibility === 'hidden' } catch { return false } }
/** Rendered and not hidden. A closed card menu still counts: its items are the card's own buttons. */
function visible(element: Element): boolean {
  const menu = element.getAttribute('role') === 'menuitem'
  for (let node: Element | null = element; node; node = node.parentElement) {
    if (node.hasAttribute('hidden') || node.getAttribute('aria-hidden') === 'true' || hiddenStyle(node)) return false
    if (!menu && node.tagName === 'DETAILS' && !(node as HTMLDetailsElement).open && node !== element && !element.closest('summary')) return false
  }
  return true
}
const labelOf = (element: Element): string => {
  const own = element.getAttribute('aria-label')?.trim()
  if (own) return own
  if (element instanceof HTMLInputElement) return (element.closest('label')?.textContent ?? '').replace(/\s+/g, ' ').trim()
  return (element.textContent ?? '').replace(/\s+/g, ' ').trim()
}
/** Visible controls inside cards and Orbit panels (`data-voice-scope`). */
export function discoverControls(root: ParentNode | undefined = typeof document === 'undefined' ? undefined : document, registry: readonly { id: string; label: string; aliases?: readonly string[] }[] = []): RunnableControl[] {
  if (!root) return []
  const found: RunnableControl[] = []
  const seen = new Set<Element>()
  root.querySelectorAll('[data-voice-scope]').forEach(scope => scope.querySelectorAll(SELECTOR).forEach(element => {
    if (seen.has(element)) return; seen.add(element)
    if (element.closest('[data-voice="off"]') || (element as HTMLButtonElement).disabled || element.getAttribute('aria-disabled') === 'true') return
    if (element.closest('form')?.querySelector('input[type="password"]')) return
    if (!visible(element)) return
    const label = labelOf(element)
    if (!label) return
    const toggle = element instanceof HTMLInputElement || element.getAttribute('role') === 'switch'
    const setting = element.getAttribute('data-voice-setting') ?? undefined
    const known = setting ? registry.find(item => item.id === setting) : undefined
    const checked = () => element instanceof HTMLInputElement ? element.checked : element.getAttribute('aria-checked') === 'true'
    found.push({ id: `dom:${found.length}`, label, kind: toggle ? 'toggle' : 'button', settingId: setting,
      aliases: known ? [known.label, ...(known.aliases ?? [])] : undefined, state: toggle ? checked() : undefined,
      run: value => { if (!toggle) { (element as HTMLElement).click(); return undefined } if (checked() !== (value === 'on')) (element as HTMLElement).click(); return undefined },
      alive: () => element.isConnected })
  }))
  return found
}
/** On-screen controls first; a registered setting is dropped when its switch or button is already on screen. */
export function mergeControls(onScreen: RunnableControl[], registered: RunnableControl[]): RunnableControl[] {
  const ids = new Set(onScreen.map(item => item.settingId).filter(Boolean))
  const names = new Set(onScreen.map(item => normaliseWords(item.label)))
  return [...onScreen, ...registered.filter(item => !(item.settingId && ids.has(item.settingId)) && !names.has(normaliseWords(item.label)))]
}
/** Routes the user's words to a control, holding at most one destructive confirmation. */
export class ControlRouter {
  private pending: RunnableControl | null = null
  constructor(private gather: () => RunnableControl[], private say: (text: string) => void) {}
  hasPending() { return !!this.pending }
  reset() { this.pending = null }
  private async execute(control: RunnableControl, value?: 'on' | 'off') {
    try {
      const reply = await control.run(value)
      this.say(typeof reply === 'string' && reply ? reply : fillReply(controlReplies.done, control.label))
    } catch (error) { this.say(error instanceof Error && error.message ? error.message : `${control.label} didn’t work.`) }
  }
  /** Returns true when the words were used as a control command, a confirmation answer or a cancel. */
  async hear(text: string): Promise<boolean> {
    if (this.pending) {
      const control = this.pending; this.pending = null
      if (decideApproval(text) === 'yes' && (control.alive?.() ?? true)) await this.execute(control)
      else this.say(fillReply(controlReplies.cancelled, control.label))
      return true
    }
    const controls = this.gather()
    const match = matchControl(text, controls)
    if (!match) return false
    if (match.outcome === 'ambiguous') { this.say(fillReply(controlReplies.ambiguous, match.label)); return true }
    const control = match.control as RunnableControl
    if (match.outcome === 'confirm') { this.pending = control; this.say(fillReply(controlReplies.confirm, control.label)); return true }
    if (match.outcome === 'toggle') { await this.execute(control, match.value); return true }
    await this.execute(control)
    return true
  }
}
