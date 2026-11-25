import config from '../../../../shared/config/setup-tool.json'
import type { WorkspaceStore } from './workspace'
import { plainMessage } from './text'

export interface SetupReadiness { googleConfigured: boolean | null; googleConnections: number; googleServices: string[]; notificationsEnabled: boolean; voiceEnabled: boolean; screenReady: boolean }
export interface SetupState { active: boolean; index: number; services: string[]; actionRequested: boolean; error: string }
export const setupSteps = config.steps
export const setupVoiceWelcome = config.voiceWelcome
const legacySteps = ['google', 'notifications', 'voice', 'screen', 'done']
const initial = (): SetupState => ({ active: true, index: 0, services: [], actionRequested: false, error: '' })
const browserStorage = () => { try { return globalThis.localStorage } catch { return undefined } }
export class SetupStore {
  private state = initial()
  private listeners = new Set<() => void>()
  private alive = true
  private key: string
  constructor(owner: string, private readiness: () => SetupReadiness, private storage: Pick<Storage, 'getItem' | 'setItem'> | undefined = browserStorage()) {
    this.key = `orbit:setup:v1:${owner}`
    try {
      const row = JSON.parse(storage?.getItem(this.key) || 'null')
      const id = row?.version === 1 && Number.isInteger(row.index) ? legacySteps[row.index] : row?.version === 2 ? row.step : undefined
      const index = setupSteps.findIndex(step => step.id === id)
      if (index >= 0 && typeof row.active === 'boolean' && Array.isArray(row.services) && row.services.every((id: unknown) => typeof id === 'string' && config.services.includes(id)) && new Set(row.services).size === row.services.length) this.state = { ...initial(), active: row.active, index, services: row.services }
    } catch { /* A missing/corrupt preference never blocks the assistant. */ }
  }
  snapshot = () => this.state
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  get step() { return setupSteps[this.state.index] }
  canContinue() {
    const ready = this.readiness()
    switch (this.step.id) {
      case 'google': return ready.googleConfigured === true && ready.googleConnections > 0 && this.state.services.every(service => ready.googleServices.includes(service))
      case 'notifications': return ready.notificationsEnabled
      case 'voice': return ready.voiceEnabled
      case 'screen': return ready.screenReady
      default: return true
    }
  }
  private save(patch: Partial<SetupState>) {
    this.state = { ...this.state, error: '', ...patch }
    try { if (!this.storage) throw Error(); this.storage.setItem(this.key, JSON.stringify({ version: 2, active: this.state.active, step: this.step.id, services: this.state.services })) }
    catch { this.state = { ...this.state, error: 'Setup choices are available for this session. Device storage could not save them for next time.' } }
    this.listeners.forEach(listener => listener())
  }
  status(): Record<string, unknown> {
    return { status: 'setup', active: this.state.active, step: this.step.id, prompt: this.step.prompt, selectedServices: this.state.services,
      readiness: this.readiness(), steps: setupSteps.map(step => ({ id: step.id, title: step.title })), actions: ['services', 'connect', 'navigate', 'prepare', 'next', 'skip', 'back', 'dismiss'], actionRequested: this.state.actionRequested,
      permissionGrantedByTool: false, externalActionExecuted: false, ...(this.state.error ? { message: this.state.error } : {}) }
  }
  context() { return `${config.instruction}\nCurrent setup: ${JSON.stringify(this.status())}` }
  tool(args: Record<string, unknown>): Record<string, unknown> {
    try {
      if (!this.alive) throw Error('This setup workspace has closed.')
      if (Object.keys(args).some(key => !['action', 'step', 'services', 'target'].includes(key)) || typeof args.action !== 'string') throw Error('Use a supported setup action.')
      const action = args.action
      if (['status', 'restart'].includes(action)) {
        if (Object.keys(args).some(key => key !== 'action')) throw Error('This action takes only action.')
        if (action === 'restart') this.save({ active: true, index: 0, actionRequested: false })
        return this.status()
      }
      if (!this.state.active || args.step !== this.step.id) throw Error('The setup question changed. Read setup status before answering.')
      if (!['services', 'connect'].includes(action) && args.services !== undefined) throw Error('Only services/connect can select Google apps.')
      if (action !== 'navigate' && args.target !== undefined) throw Error('Only navigate takes a target.')
      if (action === 'navigate') {
        const index = setupSteps.findIndex(step => step.id === args.target)
        if (index < 0) throw Error('Choose a supported onboarding step.')
        this.save({ index, actionRequested: false })
      } else if (action === 'services' || action === 'connect') {
        const services = args.services === undefined && action === 'connect' ? this.state.services : args.services
        if (!Array.isArray(services) || services.length > config.services.length || services.some(id => typeof id !== 'string' || !config.services.includes(id)) || new Set(services).size !== services.length) throw Error('Choose only Gmail, Chat, Calendar, Docs, or Sheets once each.')
        if (action === 'services' && !['welcome', 'google'].includes(this.step.id)) throw Error('Open the Google apps step first.')
        this.save({ index: setupSteps.findIndex(step => step.id === 'google'), services: [...services], actionRequested: false })
        if (action === 'connect') {
          if (!services.length) return { ...this.status(), status: 'needs_details', message: 'Which Google apps would you like to connect: Gmail, Chat, Calendar, Docs, or Sheets?', missing: ['services'] }
          if (this.readiness().googleConfigured !== true) return { ...this.status(), status: 'unavailable', message: 'Google connection setup is not available on this host yet. You can set up another integration or skip for now.' }
          this.save({ actionRequested: true })
          return { ...this.status(), status: 'connect_requested', services: [...services] }
        }
      } else if (action === 'prepare') {
        if (this.step.id === 'done') throw Error('Choose Finish setup or go back.')
        if (this.step.id === 'google' && (!this.state.services.length || this.readiness().googleConfigured !== true)) throw Error('Select Google apps and wait for the host to configure Google services. You can skip this step for now.')
        this.save({ actionRequested: true })
        return { ...this.status(), status: 'requires_tap', message: `Press ${this.step.button} in the setup card. Voice cannot grant permissions or consent.` }
      } else if (action === 'back') this.save({ index: Math.max(0, this.state.index - 1), actionRequested: false })
      else if (action === 'dismiss') this.save({ active: false, actionRequested: false })
      else if (['next', 'skip'].includes(action)) {
        const step = this.step.id
        if (action === 'next' && !this.canContinue()) throw Error(`This step is not ready. Use ${this.step.button} and finish its user controls, or say Skip for now.`)
        this.save({ index: Math.min(setupSteps.length - 1, this.state.index + 1), active: step !== 'done', actionRequested: false })
      } else throw Error('Unsupported setup action. This tool cannot approve or configure external services.')
      return this.status()
    } catch (error) {
      const message = plainMessage(error, 'Setup could not change.')
      if (this.alive) { this.state = { ...this.state, error: message }; this.listeners.forEach(listener => listener()) }
      return { ...this.status(), status: 'error', error: message }
    }
  }
  choose(action: string) { return this.tool({ action, step: this.step.id }) }
  restart() { this.tool({ action: 'restart' }) }
  start() { this.alive = true }
  dispose() { this.alive = false; this.listeners.clear() }
}

/** Executes only the OAuth preparation requested by the user; Google owns consent. */
export async function handleSetup(args: Record<string, unknown>, store: SetupStore, workspace?: WorkspaceStore) {
  const result = store.tool(args)
  if (result.status !== 'connect_requested') return result
  if (!workspace) return { ...result, status: 'error', error: 'Google account connections are unavailable.' }
  const connected = await workspace.connectForSetup(result.services as string[])
  return { ...store.status(), ...connected }
}
