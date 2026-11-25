import parallel from '../../../../shared/config/parallel.json'
import { decideApproval } from './voice-approval'
import { plainMessage } from './text'

/**
 * Approval groups (spec: .kiro/specs/parallel-tools §4.5). The reviews the assistant prepares in one model turn, from any
 * integration, form a group of at most `group.max`. The user's next own words seal it: no more reviews join, and a later
 * review starts a new group. A sealed or open group can still be answered: a short yes or no (shared voiceApproval rule)
 * decides only the members whose integration accepts a spoken answer (Notion); Approve all and Reject all on the
 * Pending changes card decide the members a tap can approve. The model never decides anything.
 * Same rules on every client: shared/fixtures/voice-approval.json `group`.
 */
export type GroupSource = 'notion' | 'github' | 'google'
export type MemberState = 'pending' | 'approved' | 'rejected' | 'failed' | 'done'
export interface GroupMember {
  source: GroupSource; id: string; summary: string; targets: string[]
  /** Accepts the user's own spoken or typed yes or no. */
  voice: boolean
  /** A tap on Approve all is enough (not GitHub high tier, not a Gmail send). */
  tap: boolean
  /** Seconds since the epoch; an expired review can't be decided by a spoken answer. */
  expiresAt?: number
}
export interface MemberActions { approve(member: GroupMember, via: 'card' | 'voice' | 'typed'): Promise<void>; reject(member: GroupMember): Promise<void> }
export interface GroupEntry extends GroupMember { state: MemberState; error?: string }
export interface GroupView { id: number; entries: GroupEntry[]; sealed: boolean }
export const GROUP = parallel.group
export const groupKey = (member: { source: string; id: string }) => `${member.source}:${member.id}`
const sourceLabel = (source: string) => (GROUP.sources as Record<string, string>)[source] ?? source
/** The question the assistant asks once for a group of two or more (exact text pinned by the shared vectors). */
export function groupPrompt(members: readonly GroupMember[]): string {
  const items = members.map(member => member.summary.trim().replace(/\.$/, '') + (member.targets[0] ? ` “${member.targets[0]}”` : ''))
  const voice = members.filter(member => member.voice), card = members.length - voice.length
  let text = `${members.length} changes are ready: ${items.join('; ')}.`
  if (voice.length) {
    const which = voice.length === members.length ? (members.length === 2 ? 'both' : `all ${members.length}`)
      : `the ${voice.length === 1 ? '' : `${voice.length} `}${[...new Set(voice.map(member => sourceLabel(member.source)))].join(' and ')} change${voice.length === 1 ? '' : 's'}`
    text += ` Should I go ahead with ${which}? Say yes or no.`
  }
  if (card) text += card === 1 ? ' One needs a tap on its card.' : ` ${card} need a tap on their cards.`
  return text
}
async function limited<T>(items: readonly T[], work: (item: T) => Promise<void>, cap = parallel.clientCalls) {
  let next = 0
  await Promise.all(Array.from({ length: Math.min(cap, items.length) }, async () => { while (next < items.length) await work(items[next++]) }))
}
export class ApprovalGroup {
  private entries: GroupEntry[] = []
  private sealed = false
  private id = 0
  private listeners = new Set<() => void>()
  constructor(private actions: Record<GroupSource, MemberActions | undefined>) {}
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  view = (): GroupView => ({ id: this.id, entries: this.entries.map(entry => ({ ...entry })), sealed: this.sealed })
  private emit() { this.listeners.forEach(listener => listener()) }
  /** A review the assistant just prepared. Returns false when the group is full (it still has its own card). */
  add(member: GroupMember): boolean {
    if (this.sealed || !this.entries.some(entry => entry.state === 'pending')) { this.entries = []; this.sealed = false; this.id++ }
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
    const entry = this.entries.find(item => item.source === source && item.id === id)
    if (!entry || entry.state !== 'pending' || status === 'pending') return
    entry.state = status === 'cancelled' || status === 'rejected' ? 'rejected' : 'done'; this.emit()
  }
  clear() { this.entries = []; this.sealed = false; this.id++; this.emit() }
  private async decide(targets: GroupEntry[], decision: 'approve' | 'reject', via: 'card' | 'voice' | 'typed') {
    await limited(targets, async entry => {
      const actions = this.actions[entry.source]
      if (!actions || entry.state !== 'pending') return
      try {
        if (decision === 'approve') await actions.approve(entry, via); else await actions.reject(entry)
        entry.state = decision === 'approve' ? 'approved' : 'rejected'
      } catch (error) { entry.state = 'failed'; entry.error = plainMessage(error, 'This change could not be decided.') } // fails alone
      this.emit()
    })
  }
  /** Approve all on the card: every pending member a tap can approve. */
  approveAll() { return this.decide(this.entries.filter(entry => entry.state === 'pending' && entry.tap), 'approve', 'card') }
  rejectAll() { return this.decide(this.entries.filter(entry => entry.state === 'pending'), 'reject', 'card') }
  /**
   * The user's own words (speech transcript or typed message, never model output). A yes or no decides the voice members;
   * anything else decides nothing. Either way the group is sealed.
   */
  async hear(text: string, via: 'voice' | 'typed'): Promise<'yes' | 'no' | null> {
    const voice = this.entries.filter(entry => entry.state === 'pending' && entry.voice && !(entry.expiresAt && entry.expiresAt * 1000 < Date.now()))
    this.seal()
    if (!voice.length) return null
    const decision = decideApproval(text)
    if (decision) await this.decide(voice, decision === 'yes' ? 'approve' : 'reject', via)
    return decision
  }
}
