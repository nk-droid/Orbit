import parallel from '../../../../shared/config/parallel.json'
import confirmations from '../../../../shared/config/confirmations.json'
import { decideApproval } from './voice-approval'
import { plainMessage } from './text'
import type { Outcomes } from './outcomes'

/**
 * Approval groups (spec: .kiro/specs/parallel-tools §4.5). The reviews the assistant prepares in one model turn, from any
 * integration, form a group of at most `group.max`. The user's next own words seal it: no more reviews join, and a later
 * review starts a new group. A sealed or open group can still be answered: a short yes or no (shared voiceApproval rule)
 * decides only the members whose integration accepts a spoken answer (Notion); Approve all and Reject all on the
 * Pending changes card decide the members a tap can approve. The model never decides anything.
 * Same rules on every client: shared/fixtures/voice-approval.json `group`.
 */
export type GroupSource = keyof typeof confirmations.sources
export type Via = 'card' | 'voice' | 'typed'
export type MemberState = 'pending' | 'approved' | 'rejected' | 'failed' | 'done'
export interface GroupMember {
  source: GroupSource; id: string; summary: string; targets: string[]
  /** Accepts the user's own spoken or typed yes or no. */
  voice: boolean
  /** A tap on Approve all is enough (not GitHub high tier, not a Gmail send). */
  tap: boolean
  /** Only a typed message equal to this text (case and surrounding spaces ignored) approves; a spoken or other yes returns typed_needed. */
  confirmText?: string
  /** Asks its own question; a yes or no decides it only when it is alone in its group. */
  ownQuestion?: boolean
  /** Seconds since the epoch; an expired review can't be decided by a spoken answer. */
  expiresAt?: number
}
export interface MemberActions { approve(member: GroupMember, via: Via): Promise<void>; reject(member: GroupMember, via?: Via): Promise<void> }
export interface GroupEntry extends GroupMember { state: MemberState; error?: string }
export interface GroupView { id: number; entries: GroupEntry[]; sealed: boolean; /** Pending reviews of earlier groups. */ older: GroupEntry[] }
export type HearResult = 'yes' | 'no' | 'typed_needed' | 'clarify' | 'expired' | null
export const GROUP = parallel.group
export const groupKey = (member: { source: string; id: string }) => `${member.source}:${member.id}`
const sourceLabel = (source: string) => (confirmations.sources as Record<string, string>)[source] ?? source
/** The question the assistant asks once for a group of two or more (exact text pinned by the shared vectors). */
export function groupPrompt(members: readonly GroupMember[]): string {
  const items = members.map(member => member.summary.trim().replace(/\.$/, '') + (member.targets[0] ? ` “${member.targets[0]}”` : ''))
  const typed = members.filter(member => member.confirmText).length
  const askable = members.filter(member => member.voice && !member.confirmText && !member.ownQuestion)
  const card = members.length - askable.length - typed
  let text = `${members.length} changes are ready: ${items.join('; ')}.`
  if (askable.length) {
    const which = askable.length === members.length ? (members.length === 2 ? 'both' : `all ${members.length}`)
      : `the ${askable.length === 1 ? '' : `${askable.length} `}${[...new Set(askable.map(member => sourceLabel(member.source)))].join(' and ')} change${askable.length === 1 ? '' : 's'}`
    text += ` Should I go ahead with ${which}? Say yes or no.`
  }
  if (typed) text += typed === 1 ? ' One needs its name typed in the message box.' : ` ${typed} need their names typed in the message box.`
  if (card) text += card === 1 ? ' One needs a tap on its card.' : ` ${card} need a tap on their cards.`
  return text
}
async function limited<T>(items: readonly T[], work: (item: T) => Promise<void>, cap = parallel.clientCalls) {
  let next = 0
  await Promise.all(Array.from({ length: Math.min(cap, items.length) }, async () => { while (next < items.length) await work(items[next++]) }))
}
const expired = (entry: GroupMember) => !!entry.expiresAt && entry.expiresAt * 1000 < Date.now()
export class ApprovalGroup {
  /** Where the outcomes of its members are told (outcomes.ts), set by the app. */
  outcomes?: Outcomes
  private entries: GroupEntry[] = []
  private older: GroupEntry[] = []
  private sealed = false
  private id = 0
  private need: string | undefined
  private listeners = new Set<() => void>()
  constructor(private actions: Partial<Record<GroupSource, MemberActions | undefined>>) {}
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  view = (): GroupView => ({ id: this.id, entries: this.entries.map(entry => ({ ...entry })), sealed: this.sealed, older: this.older.filter(entry => entry.state === 'pending').map(entry => ({ ...entry })) })
  private emit() { this.listeners.forEach(listener => listener()) }
  /** The name to type after hear() returned typed_needed. */
  typedNeeded() { return this.need }
  /** A review the assistant just prepared. Returns false when the group is full (it still has its own card). */
  add(member: GroupMember): boolean {
    if (this.sealed || !this.entries.some(entry => entry.state === 'pending')) {
      this.older = [...this.older, ...this.entries].filter(entry => entry.state === 'pending' && groupKey(entry) !== groupKey(member))
      this.entries = []; this.sealed = false; this.id++
    }
    if (this.entries.some(entry => groupKey(entry) === groupKey(member))) return true
    if (this.entries.length >= GROUP.max) return false
    this.entries.push({ ...member, state: 'pending' }); this.emit(); return true
  }
  has(source: GroupSource, id: string) { return this.entries.some(entry => entry.source === source && entry.id === id) }
  size() { return this.entries.length }
  members(): GroupMember[] { return this.entries.filter(entry => entry.state === 'pending') }
  prompt(): string | null { return this.entries.length >= 2 ? groupPrompt(this.entries) : null }
  /** The user spoke or typed: the group takes no more members. */
  seal() { if (this.entries.length) { this.sealed = true; this.emit() } }
  /** Decided somewhere else (its own card, another device, expiry). */
  settle(source: GroupSource, id: string, status: string) {
    const entry = [...this.entries, ...this.older].find(item => item.source === source && item.id === id && item.state === 'pending')
    if (!entry || status === 'pending') return
    entry.state = status === 'cancelled' || status === 'rejected' ? 'rejected' : 'done'; this.emit()
  }
  clear() { this.entries = []; this.older = []; this.sealed = false; this.id++; this.emit() }
  private async decide(targets: GroupEntry[], decision: 'approve' | 'reject', via: Via) {
    await limited(targets, async entry => {
      const actions = this.actions[entry.source]
      if (!actions || entry.state !== 'pending') return
      try {
        if (decision === 'approve') await actions.approve(entry, via); else await actions.reject(entry, via)
        entry.state = decision === 'approve' ? 'approved' : 'rejected'
      } catch (error) { entry.state = 'failed'; entry.error = plainMessage(error, 'This change could not be decided.') } // fails alone
      this.emit()
    })
  }
  /** Approve all on the card: every pending member a tap can approve. */
  approveAll(via: Via = 'card') { return this.decide(this.entries.filter(entry => entry.state === 'pending' && entry.tap), 'approve', via) }
  rejectAll(via: Via = 'card') { return this.decide(this.entries.filter(entry => entry.state === 'pending'), 'reject', via) }
  /**
   * The user's own words (speech transcript or typed message, never model output). A yes or no decides the members that
   * accept a spoken answer; a typed message equal to a member's confirmText approves it. Anything else decides nothing.
   * Either way the group is sealed.
   */
  async hear(text: string, via: 'voice' | 'typed'): Promise<HearResult> {
    this.seal(); this.need = undefined
    const pending = this.entries.filter(entry => entry.state === 'pending')
    const answer = decideApproval(text)
    const typedName = via === 'typed' ? text.trim().toLowerCase() : null
    const named = pending.filter(entry => entry.confirmText && typedName === entry.confirmText.trim().toLowerCase() && !expired(entry))
    if (named.length) { await this.decide(named, 'approve', 'typed'); return 'yes' }
    if (!answer && via === 'voice') {
      // A spoken repository name never counts; point to the message box.
      const spoken = pending.find(entry => entry.confirmText && !expired(entry) && text.trim().toLowerCase().replace(/[\s.]+$/, '') === entry.confirmText.trim().toLowerCase())
      if (spoken) { this.need = spoken.confirmText; return 'typed_needed' }
    }
    if (!answer) return null
    if (!pending.length) return this.older.some(entry => entry.state === 'pending') ? 'clarify' : null
    const alone = this.entries.length === 1
    const asked = pending.filter(entry => entry.voice && (!entry.ownQuestion || alone))
    if (!asked.length) return null
    const live = asked.filter(entry => !expired(entry))
    if (!live.length) return 'expired'
    if (answer === 'no') { await this.decide(live, 'reject', via); return 'no' }
    const plain = live.filter(entry => !entry.confirmText)
    if (!plain.length) { this.need = live.find(entry => entry.confirmText)?.confirmText; return 'typed_needed' }
    await this.decide(plain, 'approve', via)
    return 'yes'
  }
}
