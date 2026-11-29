import settings from '../../../../shared/config/device-tool.json'
import type { TaskCardStore } from './task-cards'
import { isBlank, truncate } from './text'
import { webUrl, withHttps } from './url'
import { plainMessage } from './text'

/** Same shape as the task store's authenticated transport: Firebase token plus this device's credential. */
export type DeviceRequest = (method: 'GET' | 'POST', path: string, body?: unknown) => Promise<{ status: number; json: any }>
export interface DeviceRef { id: string; displayName: string; platform: string; online: boolean; current?: boolean }
export interface DeviceCommand { id: string; action: 'show_card' | 'open_url'; label: string; status: string; statusLabel: string; message: string; sender: DeviceRef; target: DeviceRef; expiresAt: string; args?: Record<string, unknown> }
export interface DeviceCommandOptions { poll?: boolean; waitMs?: number; stepMs?: number; hidden?: () => boolean; random?: () => string }
const CARD_FIELDS = ['kind', 'title', 'body', 'items', 'chart']
const ARGS = ['operation', 'device', 'action', 'commandId', 'url', ...CARD_FIELDS]
const terminal = new Set<string>(settings.terminalStatuses)
const sleep = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))
const problem = (json: any, fallback: string) => typeof json?.detail?.message === 'string' ? json.detail.message : fallback

/** What the assistant and the sender's card say about an outcome. Exported for the checks. */
export function outcome(command: DeviceCommand) {
  const where = command.target.displayName
  if (command.status === 'done') return command.action === 'open_url' ? `Opened in Chrome on ${where}.` : `Shown on ${where}.`
  if (command.status === 'needs_tap') return `Waiting for you to tap Open on ${where}.`
  if (command.status === 'declined') return `Dismissed on ${where}.`
  if (command.status === 'failed') return `${where} couldn’t do it${command.message ? `: ${command.message}` : '.'}`
  if (command.status === 'expired') return `${where} didn’t pick this up in time. Nothing happened there.`
  if (command.status === 'delivered') return `Delivered to ${where}. Waiting for it to finish.`
  return command.target.online ? `Sent to ${where}. Waiting for it to pick this up.` : `${where} isn’t open right now. It will show this if Orbit opens there within ${Math.round(settings.ttlSeconds / 60)} minutes.`
}

/**
 * Sends actions to the user's other devices and runs the ones sent to this device.
 * This device polls its inbox while Orbit is open. Showing a card runs right away; nothing here opens a page without a tap.
 */
export class DeviceCommandStore {
  private timer: ReturnType<typeof setTimeout> | null = null
  private running = false
  private polling = false
  /** Outcomes already reached here. A redelivered command re-sends its outcome instead of running again. */
  private handled = new Map<string, { status: string; message: string }>()
  private generation = 0
  private stopped = false
  constructor(private request: DeviceRequest, private cards: TaskCardStore, private options: DeviceCommandOptions = {}) {}
  start() {
    if (this.running) return
    this.running = true; this.stopped = false
    if (this.options.poll !== false) this.schedule(0)
  }
  stop() { this.running = false; this.stopped = true; this.generation++; if (this.timer) clearTimeout(this.timer); this.timer = null }
  private hidden() { return this.options.hidden ? this.options.hidden() : typeof document !== 'undefined' && document.hidden }
  private schedule(ms: number) {
    const generation = this.generation
    this.timer = setTimeout(async () => {
      if (generation !== this.generation) return
      await this.poll()
      if (generation === this.generation && this.running) this.schedule((this.hidden() ? settings.pollSeconds.background : settings.pollSeconds.foreground) * 1000)
    }, ms)
  }
  /** Leases this device's waiting commands, runs each once, and reports the outcome. */
  async poll() {
    if (this.polling || this.stopped) return
    this.polling = true
    const generation = this.generation
    try {
      const reply = await this.request('GET', '/device-commands/inbox')
      if (generation !== this.generation || reply.status !== 200 || !Array.isArray(reply.json?.items)) return
      for (const command of reply.json.items as DeviceCommand[]) {
        if (generation !== this.generation) return
        const done = this.handled.get(command.id)
        if (done) { await this.report(command.id, done.status, done.message); continue }
        await this.run(command)
      }
    } catch { /* Offline: the next poll retries, and the server lease hands the command out again. */ }
    finally { this.polling = false }
  }
  private async run(command: DeviceCommand) {
    if (command.action === 'show_card') {
      const args = Object.fromEntries(Object.entries(command.args ?? {}).filter(([key]) => CARD_FIELDS.includes(key)))
      const shown = this.cards.present(args) as { status: string; error?: string }
      this.finish(command.id, shown.status === 'displayed' ? 'done' : 'failed', shown.status === 'displayed' ? `Shown from ${command.sender.displayName}` : shown.error ?? 'The card could not be shown.')
    } else this.finish(command.id, 'failed', 'This device can’t open pages. Only a Mac can.')
    const done = this.handled.get(command.id)!
    await this.report(command.id, done.status, done.message)
  }
  private finish(id: string, status: string, message: string) { this.handled.set(id, { status, message }) }
  private async report(id: string, status: string, message: string) {
    try { await this.request('POST', `/device-commands/${id}/result`, { status, message }) } catch { /* The lease expires and the command is delivered again. */ }
  }
  private async get(id: string): Promise<DeviceCommand | null> {
    const reply = await this.request('GET', `/device-commands/${encodeURIComponent(id)}`)
    return reply.status === 200 ? reply.json.command : null
  }
  /** The use_device tool. The assistant can list devices, send one action, and read an outcome. */
  async tool(args: Record<string, unknown>): Promise<object> {
    try {
      if (Object.keys(args).some(key => !ARGS.includes(key)) || typeof args.operation !== 'string' || !settings.operations.includes(args.operation)) throw new Error('Unsupported device operation or field.')
      if (args.operation === 'devices') {
        const reply = await this.request('GET', '/device-commands/devices')
        if (reply.status !== 200) throw new Error(problem(reply.json, 'Orbit could not list your devices.'))
        return { status: 'ok', devices: reply.json.items, note: reply.json.items.length ? undefined : 'No other device is signed in to Orbit with this account.' }
      }
      if (args.operation === 'status') {
        const command = typeof args.commandId === 'string' ? await this.get(args.commandId) : null
        if (!command) throw new Error('That device action was not found.')
        return { status: command.status, commandId: command.id, device: command.target.displayName, outcome: outcome(command) }
      }
      const action = typeof args.action === 'string' ? args.action : ''
      if (!Object.hasOwn(settings.actions, action)) throw new Error('Choose show_card or open_url.')
      if (typeof args.device !== 'string' || isBlank(args.device)) throw new Error('Say which device, for example mac or phone.')
      const url = withHttps(args.url)
      if (action === 'open_url' && !webUrl(url)) throw new Error('Use a valid HTTP/HTTPS address.')
      const payload = action === 'open_url' ? { url } : Object.fromEntries(CARD_FIELDS.filter(key => args[key] !== undefined).map(key => [key, args[key]]))
      const reply = await this.request('POST', '/device-commands', { operationId: (this.options.random ?? (() => crypto.randomUUID()))(), device: args.device, action, args: payload })
      if (reply.status !== 200) {
        const detail = reply.json?.detail
        return { status: 'error', code: detail?.code ?? 'unavailable', error: problem(reply.json, 'Orbit could not reach your other devices.'), ...(Array.isArray(detail?.devices) ? { devices: detail.devices.map((device: DeviceRef) => device.displayName) } : {}) }
      }
      let command: DeviceCommand = reply.json.command
      // Wait briefly so the assistant can say what actually happened. A device that is open picks it up within a few seconds.
      const deadline = Date.now() + (this.options.waitMs ?? settings.waitSeconds * 1000)
      while (!terminal.has(command.status) && command.status !== 'needs_tap' && Date.now() < deadline) {
        await sleep(this.options.stepMs ?? 1000)
        command = (await this.get(command.id)) ?? command
      }
      this.cards.present({ kind: 'note', title: truncate(`${action === 'open_url' ? 'Open on' : 'Sent to'} ${command.target.displayName}`, 120), body: truncate(`${command.label}\n${outcome(command)}`, 1200) })
      return { status: command.status, commandId: command.id, device: command.target.displayName, outcome: outcome(command), next: terminal.has(command.status) ? undefined : 'Use operation status with this commandId if the user asks whether it worked.' }
    } catch (error) { return { status: 'error', error: plainMessage(error, 'The device action failed.') } }
  }
}
