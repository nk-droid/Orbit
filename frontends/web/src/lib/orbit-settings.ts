import config from '../../../../shared/config/settings.json'
import { cloudFallbackAllowed, setCloudFallback } from './hybrid-task'
import { reviewFields } from './confirmations'
import type { ApprovalGroup, GroupMember, MemberActions } from './approval-group'
import type { RunnableControl } from './control-router'
/**
 * The `orbit_settings` tool and the settings the user can name (docs/features/confirmations.md, "Buttons and settings by
 * voice or typing"). The model can list, open a panel and prepare a change; only the user's own yes applies it.
 * Texts, ids and limits live once in shared/config/settings.json.
 */
export const MODEL_FIELDS: readonly string[] = config.modelFields
type Definition = (typeof config.settings)[number] & { destructive?: boolean; requires?: string }
const CLIENT = 'web'
const fill = (template: string, values: Record<string, string>) => template.replace(/\{(\w+)\}/g, (_, key: string) => values[key] ?? '')
const definitions = config.settings as Definition[]
export const webSettings = definitions.filter(item => item.clients.includes(CLIENT))
/** The parts of the app a setting reaches; each is the same store function the on-screen control calls. */
export interface SettingsHost {
  memory?: { snapshot(): { available: boolean; enabled: boolean; learn: boolean; loaded: boolean }; configure(patch: { enabled?: boolean; learn?: boolean; offered?: boolean }): Promise<unknown>; removeAll(): Promise<unknown>; forgetAllConversations(): Promise<unknown>; forgetConversation(): Promise<unknown> }
  reminders?: { enableAlerts(): Promise<unknown> }
  workspace?: { connect(services: string[]): Promise<unknown>; refresh(show?: boolean): Promise<unknown> }
  notion?: { connect(): Promise<unknown>; refresh(show?: boolean): Promise<unknown> }
  github?: { connect(): Promise<unknown>; refresh(show?: boolean): Promise<unknown> }
  workflows?: { refresh(): Promise<unknown> }
  browse?: { refresh(show?: boolean): Promise<unknown> }
  setup?: { restart(): void }
  screen?: { stop(): void; snapshot(): { approved: boolean } }
  interruptions?: () => boolean
  setInterruptions?: (allowed: boolean) => void
  openPanel?: (panel: 'settings' | 'conversation', section?: 'memory') => void
  closePanel?: () => void
  signOut?: () => unknown
}
export type SettingResult = { status: 'applied' | 'ran' | 'requires_tap' | 'unavailable' | 'error'; setting: string; message: string; reason?: string }
export class OrbitSettings {
  /** Shows a line of status text where the user can read it (set by the voice controller). */
  onStatus: (text: string) => void = () => {}
  group?: ApprovalGroup
  private values = new Map<string, 'on' | 'off' | undefined>()
  readonly results: SettingResult[] = []
  constructor(private host: () => SettingsHost) {}
  readonly groupActions: MemberActions = {
    approve: async member => { const id = member.id, value = this.values.get(id); this.values.delete(id); const result = await this.apply(id, value); this.onStatus(result.message) },
    reject: async member => { this.values.delete(member.id) },
  }
  private find = (id: unknown) => definitions.find(item => item.id === id)
  private unavailable(def: Definition): SettingResult { return { status: 'unavailable', setting: def.id, message: fill(config.replies.unavailable, { label: def.label }) } }
  private current(def: Definition): boolean | undefined {
    const host = this.host()
    switch (def.id) {
      case 'memory_enabled': return !!host.memory?.snapshot().enabled
      case 'memory_learn': return !!host.memory?.snapshot().learn
      case 'hybrid_cloud_fallback': return cloudFallbackAllowed()
      case 'voice_interruptions': return !!host.interruptions?.()
      default: return undefined
    }
  }
  /** This device has the setting and what it needs is there. */
  private available(def: Definition): boolean {
    const host = this.host()
    if (!def.clients.includes(CLIENT)) return false
    const memory = host.memory?.snapshot()
    if (['memory_enabled', 'memory_learn', 'delete_all_memories', 'delete_conversation_history', 'forget_this_conversation'].includes(def.id)) return !!memory && (!memory.loaded || memory.available)
    if (def.id === 'notifications') return typeof Notification !== 'undefined'
    if (def.id === 'voice_interruptions') return !!host.setInterruptions
    return true
  }
  list() {
    return webSettings.map(def => ({ id: def.id, label: def.label, type: def.type, ...(def.type === 'toggle' ? { value: this.current(def) ? 'on' : 'off' } : {}),
      available: this.available(def), needs: def.needs, destructive: !!def.destructive }))
  }
  open(panel: string): Record<string, unknown> {
    const host = this.host()
    switch (panel) {
      case 'settings': host.openPanel?.('settings'); break
      case 'memory': host.openPanel?.('settings', 'memory'); break
      case 'conversation': host.openPanel?.('conversation'); break
      case 'connections': host.openPanel?.('settings'); break
      case 'google': void host.workspace?.refresh(true); break
      case 'notion': void host.notion?.refresh(true); break
      case 'github': void host.github?.refresh(true); break
      case 'workflows': void host.workflows?.refresh(); break
      case 'orbit_browser': void host.browse?.refresh(true); break
      default: return { status: 'error', error: 'Unknown panel.' }
    }
    return { status: 'opened', panel }
  }
  /** Validates a change and adds it to the approval group. Changes nothing. */
  prepare(args: Record<string, unknown>): Record<string, unknown> {
    const id = args.setting, value = args.value
    if (typeof id !== 'string' || !id || id.length > config.limits.settingId) return { status: 'error', error: 'Say which setting. Call list for the ids.' }
    const def = this.find(id)
    if (!def) return { status: 'error', error: 'Unknown setting. Call list for the ids.' }
    if (!def.clients.includes(CLIENT) || !this.available(def)) return this.unavailable(def)
    if (def.type === 'toggle' && value !== 'on' && value !== 'off') return { status: 'error', error: 'A toggle needs value on or off.' }
    if (def.type === 'action' && value !== undefined && value !== null && value !== '') return { status: 'error', error: 'This setting is an action and takes no value.' }
    if (def.requires === 'memory_enabled' && !this.host().memory?.snapshot().enabled) return { status: 'unavailable', setting: id, message: `Turn on ${this.find('memory_enabled')?.label} first.` }
    if (def.type === 'toggle' && !!this.current(def) === (value === 'on')) return { status: 'unchanged', setting: id, value, message: `${def.label} is already ${value}.` }
    const prompt = fill(def.type === 'toggle' ? (value === 'on' ? config.prompts.on : config.prompts.off) : def.destructive ? config.prompts.destructive : config.prompts.action, { label: def.label })
    if (!this.group) return { status: 'error', error: 'Changes can’t be prepared right now.' }
    const member: GroupMember = { source: 'settings', id, summary: def.type === 'toggle' ? `Turn ${value} ${def.label}.` : `${def.label}.`, targets: [], voice: true, tap: true }
    if (!this.group.add(member)) return { status: 'error', error: 'Too many changes are waiting. Ask the user to decide those first.' }
    this.values.set(id, def.type === 'toggle' ? (value as 'on' | 'off') : undefined)
    return { status: 'review_required', setting: id, label: def.label, ...(def.type === 'toggle' ? { value } : {}), ...reviewFields(prompt) }
  }
  async tool(args: Record<string, unknown>): Promise<Record<string, unknown>> {
    const extra = Object.keys(args ?? {}).filter(key => !MODEL_FIELDS.includes(key))
    if (extra.length) return { status: 'error', error: `Unsupported field ${extra[0]}. Changes are approved only by the user.` }
    const operation = args.operation
    if (typeof operation !== 'string' || !(config.operations as string[]).includes(operation)) return { status: 'error', error: 'Unknown operation. Use list, open or prepare.' }
    if (args.panel !== undefined && (typeof args.panel !== 'string' || !(config.panels as string[]).includes(args.panel))) return { status: 'error', error: 'Unknown panel.' }
    if (args.value !== undefined && args.value !== null && args.value !== 'on' && args.value !== 'off') return { status: 'error', error: 'value must be on or off.' }
    if (operation === 'list') return { status: 'ok', settings: this.list() }
    if (operation === 'open') return typeof args.panel === 'string' ? this.open(args.panel) : { status: 'error', error: 'Say which panel to open.' }
    return this.prepare(args)
  }
  /** Applies a setting the user approved (through the same store function as the on-screen control). */
  async apply(id: string, value?: 'on' | 'off'): Promise<SettingResult> {
    const def = this.find(id), host = this.host()
    if (!def) return { status: 'error', setting: id, message: 'Unknown setting.' }
    if (!def.clients.includes(CLIENT) || !this.available(def)) return this.unavailable(def)
    const applied = (state: string): SettingResult => ({ status: 'applied', setting: id, message: fill(config.replies.applied, { label: def.label, state }) })
    const ran = (): SettingResult => ({ status: 'ran', setting: id, message: fill(config.replies.ran, { label: def.label }) })
    const tap = (reason: string): SettingResult => ({ status: 'requires_tap', setting: id, reason, message: fill(config.replies.requiresTap, { label: def.label, reason }) })
    let result: SettingResult
    try {
      switch (id) {
        case 'memory_enabled': await host.memory!.configure({ enabled: value === 'on', offered: true }); result = applied(value!); break
        case 'memory_learn': await host.memory!.configure({ learn: value === 'on' }); result = applied(value!); break
        case 'hybrid_cloud_fallback': setCloudFallback(value === 'on'); if (typeof window !== 'undefined') window.dispatchEvent(new Event('orbit:settings')); result = applied(value!); break
        case 'voice_interruptions': host.setInterruptions!(value === 'on'); result = applied(value!); break
        case 'notifications':
          if (Notification.permission === 'granted') result = ran()
          else if (Notification.permission === 'denied') result = tap('Notifications are blocked in this browser’s site settings.')
          else { void host.reminders?.enableAlerts().catch(() => {}); result = tap('Choose Allow in the browser’s notification prompt.') }
          break
        case 'connect_google': void host.workspace?.connect(['gmail', 'calendar', 'drive']).catch(() => {}); result = tap('Open Continue with Google on the card and choose your account.'); break
        case 'connect_notion': void host.notion?.connect().catch(() => {}); result = tap('Open Continue with Notion on the card and choose a workspace.'); break
        case 'connect_github': void host.github?.connect().catch(() => {}); result = tap('Open Continue with GitHub on the card and choose your account.'); break
        case 'delete_all_memories': await host.memory!.removeAll(); result = ran(); break
        case 'delete_conversation_history': await host.memory!.forgetAllConversations(); result = ran(); break
        case 'forget_this_conversation': await host.memory!.forgetConversation(); result = ran(); break
        case 'setup_again': host.closePanel?.(); host.setup?.restart(); result = ran(); break
        case 'stop_screen_access': host.screen?.stop(); result = ran(); break
        case 'sign_out': void host.signOut?.(); result = ran(); break
        default: result = this.unavailable(def)
      }
    } catch (error) { result = { status: 'error', setting: id, message: error instanceof Error && error.message ? error.message : `${def.label} didn’t work.` } }
    this.results.push(result); this.results.splice(0, Math.max(0, this.results.length - 20))
    return result
  }
  /** The settings the user can name even when they aren't on screen. Their words are the request; destructive ones ask first. */
  controls(): RunnableControl[] {
    return webSettings.filter(def => this.available(def) && !(def.requires === 'memory_enabled' && !this.host().memory?.snapshot().enabled)).map(def => ({
      id: `setting:${def.id}`, settingId: def.id, label: def.label, aliases: def.aliases, kind: def.type === 'toggle' ? 'toggle' as const : 'button' as const,
      destructive: !!def.destructive, state: def.type === 'toggle' ? !!this.current(def) : undefined,
      run: async (value?: 'on' | 'off') => { if (def.type === 'toggle' && !!this.current(def) === (value === 'on')) return fill(config.replies.applied, { label: def.label, state: value! }); return (await this.apply(def.id, def.type === 'toggle' ? value : undefined)).message } }))
  }
}
