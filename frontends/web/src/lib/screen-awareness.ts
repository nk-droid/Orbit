import { LocalSpeaker } from './local-speaker'
import config from '../../../../shared/config/screen-awareness.json'
import { screenRequest, validConsent, type ScreenConsent, type ScreenMode } from './screen-policy'
import { NanoVision } from './nano-vision'
import { plainMessage } from './text'
import type { ApprovalGroup, GroupMember, MemberActions } from './approval-group'
import { confirmPrompt, reviewFields, type Via } from './confirmations'

export interface LocalFrame { pixels: ArrayBuffer; width: number; height: number }
export interface LocalVision { load(progress: (value: number) => void): Promise<void>; infer(frame: LocalFrame, question: string): Promise<string>; close(): void }
export interface ScreenState {
  phase: 'idle' | 'confirmation' | 'choosing' | 'analyzing' | 'sharing' | 'result' | 'error' | 'ready' | 'reconnect'
  pending: ScreenConsent | null; mode: ScreenMode | null; ready: boolean; loading: boolean; progress: number
  approved: boolean; sourceReady: boolean; question: string; answer: string; error: string; frames: number; readAloud: boolean; speechNote: string
}
const initial = (): ScreenState => ({ phase: 'idle', pending: null, mode: null, approved: false, sourceReady: false, question: '', ready: false, loading: false, progress: 0, answer: '', error: '', frames: 0, readAloud: readAloudSaved(), speechNote: '' })
const readAloudKey = 'orbit:screen:readAloud'
function readAloudSaved() { try { return typeof localStorage === 'undefined' || localStorage.getItem(readAloudKey) !== 'off' } catch { return true } }
/** The session screen-access question as an approval-group member. A yes grants only the in-app session approval; the OS picker still needs a tap. */
export function screenMember(pending: ScreenConsent): GroupMember {
  return { source: 'screen', id: pending.id, summary: 'Look at your screen.', targets: [], voice: true, tap: true, expiresAt: Math.floor(pending.expiresAt / 1000) }
}
export class ScreenAwareness {
  /** The shared approval group, set by the app. */
  group?: ApprovalGroup
  readonly groupActions: MemberActions = {
    approve: async member => { this.approveByAnswer(member.id) },
    reject: async member => { if (this.state.pending?.id === member.id) this.finish() },
  }
  private speaker = new LocalSpeaker()
  /** Read answers aloud with an on-device browser voice. Remembered in this browser. */
  setReadAloud(value: boolean) {
    try { localStorage.setItem(readAloudKey, value ? 'on' : 'off') } catch { /* The choice still applies to this tab. */ }
    if (!value) this.speaker.stop()
    this.publish({ readAloud: value, speechNote: '' })
  }
  private state = initial()
  private listeners = new Set<() => void>()
  private generation = 0
  private stream: MediaStream | null = null
  private timer: ReturnType<typeof setTimeout> | null = null
  private busy = false
  constructor(private owner: string, private stopCloud: () => Promise<void>, private vision: LocalVision = new NanoVision(), private capture: (options: DisplayMediaStreamOptions) => Promise<MediaStream> = options => navigator.mediaDevices.getDisplayMedia(options), private readFrame?: () => Promise<LocalFrame>) {}
  snapshot = () => this.state
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  private publish(patch: Partial<ScreenState>) { this.state = { ...this.state, ...patch }; this.listeners.forEach(listener => listener()) }
  get privateMode() { return this.state.phase !== 'idle' }
  private hasSource() { return !!this.stream && this.stream.getVideoTracks()[0]?.readyState === 'live' }
  request(args: Record<string, unknown>): object {
    try {
      const request = screenRequest(args)
      if (request.action === 'status') return { status: this.state.phase, localOnly: true, approvedForSession: this.state.approved, sourceReady: this.hasSource(), requiresConfirmation: !!this.state.pending }
      if (request.action === 'stop') { this.stop(); return { status: 'stopped', localOnly: true } }
      if (!this.owner) throw Error('Sign in to Orbit first.')
      if (this.busy || this.state.loading || this.state.phase === 'choosing') return { status: 'busy', localOnly: true }
      this.pauseWork()
      this.publish({ mode: request.action, question: request.question, answer: '', error: '', frames: 0 })
      if (this.state.approved) {
        this.publish({ pending: null, phase: this.hasSource() ? 'ready' : 'reconnect' })
        if (this.hasSource() && this.state.ready) void this.run(request.action)
        return { status: this.hasSource() ? 'local_processing' : 'source_selection_required', localOnly: true, approvedForSession: true, message: 'Session approval is already granted. Local answers stay in the local panel.' }
      }
      const pending: ScreenConsent = { id: crypto.randomUUID(), owner: this.owner, mode: request.action, question: request.question, expiresAt: Date.now() + config.consentSeconds * 1000 }
      this.publish({ phase: 'confirmation', pending })
      this.group?.add(screenMember(pending))
      return { status: 'confirmation_required', requestId: pending.id, localOnly: true, note: 'Approve Orbit screen access once for this app session, then choose an OS source. Nothing has been captured. Later requests reuse this approval; local answers never return to this cloud conversation.', ...reviewFields(confirmPrompt('screen')) }
    } catch (error) { return { status: 'error', error: plainMessage(error, 'Invalid screen request.') } }
  }
  setQuestion(question: string) {
    if (this.busy || this.state.phase === 'choosing') return
    const text = question.slice(0, 1000)
    this.publish({ question: text, ...(this.state.pending ? { pending: { ...this.state.pending, question: text } } : {}) })
  }
  async loadModel() {
    if (this.state.loading || this.state.ready) return
    if (!this.readFrame && typeof navigator.mediaDevices?.getDisplayMedia !== 'function') { this.publish({ error: 'This browser cannot share its screen. Use a supported desktop browser or the native Orbit app.' }); return }
    const epoch = this.generation
    this.publish({ loading: true, error: '' })
    try {
      await this.vision.load(progress => { if (epoch === this.generation) this.publish({ progress }) })
      if (epoch === this.generation) this.publish({ ready: true, progress: 100,
        // Chrome's first download can outlast the original request. The user's
        // preparation action refreshes the pending card, never grants approval.
        pending: this.state.pending ? { ...this.state.pending, expiresAt: Date.now() + config.consentSeconds * 1000 } : null,
      })
    }
    catch (error) { if (epoch === this.generation) this.publish({ error: plainMessage(error, 'Local model could not load.') }) }
    finally { if (epoch === this.generation) this.publish({ loading: false }) }
  }
  /**
   * The user's own yes (spoken or typed) to the session question. It grants the same in-app session approval as the button;
   * choosing the screen or window still needs a tap, because the browser only opens its picker from a user gesture.
   */
  approveByAnswer(id: string) {
    if (!validConsent(this.state.pending, id, this.owner)) throw Error('This first confirmation expired or was replaced. Request screen access again.')
    if (!this.state.question.trim() || !this.state.ready) throw Error('Load the local model on the screen card first.')
    this.publish({ approved: true, pending: null, phase: 'reconnect', error: '' })
    this.group?.settle('screen', id, 'done')
  }
  async approve(id: string) {
    if (!validConsent(this.state.pending, id, this.owner)) { this.publish({ error: 'This first confirmation expired or was replaced. Request screen access again.' }); return }
    if (!this.state.question.trim() || !this.state.ready) { this.publish({ error: 'Enter a question and load the local model first.' }); return }
    // The user's button grants session access in memory only. No tool sets this flag.
    this.publish({ approved: true, pending: null })
    this.group?.settle('screen', id, 'done')
    await this.chooseSource()
  }
  async chooseSource() {
    if (!this.state.approved || !this.state.ready || this.busy || this.state.phase === 'choosing') return
    if (this.hasSource()) { await this.run(this.state.mode ?? 'snapshot'); return }
    const epoch = ++this.generation
    this.publish({ phase: 'choosing', error: '' })
    try {
      const stopped = this.stopCloud()
      // Called only from a user button: browsers require a fresh gesture for a new source.
      const choosing = this.capture({ video: { frameRate: { ideal: 1, max: 1 } }, audio: false }).then(stream => {
        if (epoch !== this.generation || !this.state.approved || this.state.phase !== 'choosing') { stream.getTracks().forEach(track => track.stop()); return null }
        this.stream = stream; return stream
      })
      const [, stream] = await Promise.all([stopped, choosing])
      if (!stream || epoch !== this.generation) return
      stream.getVideoTracks()[0]?.addEventListener('ended', () => { if (this.stream === stream) this.sourceEnded() }, { once: true })
      this.publish({ sourceReady: true })
      await this.analyze(epoch)
    } catch (error) {
      if (epoch === this.generation) { this.closeSource(); this.publish({ phase: 'reconnect', error: error instanceof DOMException && error.name === 'NotAllowedError' ? 'Source selection was canceled. Orbit session approval is still remembered; choose a source when ready.' : 'Could not open the screen source. Session approval is remembered; try selecting a source again.' }) }
    }
  }
  async run(mode: ScreenMode = this.state.mode ?? 'snapshot') {
    if (!this.state.approved || !this.hasSource() || !this.state.ready || this.busy || !this.state.question.trim()) return
    this.pauseWork()
    const epoch = this.generation
    this.publish({ mode, phase: 'analyzing', error: '' })
    try { await this.stopCloud(); if (epoch === this.generation) await this.analyze(epoch) }
    catch { if (epoch === this.generation) this.publish({ phase: 'error', error: 'Could not pause cloud voice. No screen frame was analyzed.' }) }
  }
  private async frame(epoch: number): Promise<LocalFrame> {
    if (!this.hasSource()) throw Error('No selected screen source.')
    const video = document.createElement('video'); video.muted = true; video.srcObject = this.stream
    try {
      await video.play()
      if (!video.videoWidth || !video.videoHeight) await new Promise<void>((resolve, reject) => { video.onloadeddata = () => resolve(); setTimeout(() => reject(Error('No screen frame.')), 3000) })
      if (epoch !== this.generation || !this.state.approved || !this.hasSource()) throw Error('Screen permission ended.')
      const scale = Math.min(1, config.maxImageDimension / Math.max(video.videoWidth, video.videoHeight))
      const width = Math.max(1, Math.round(video.videoWidth * scale)), height = Math.max(1, Math.round(video.videoHeight * scale))
      const canvas = document.createElement('canvas'); canvas.width = width; canvas.height = height
      const context = canvas.getContext('2d', { willReadFrequently: true })!; context.drawImage(video, 0, 0, width, height)
      const pixels = context.getImageData(0, 0, width, height).data.buffer as ArrayBuffer
      canvas.width = canvas.height = 0
      return { pixels, width, height }
    } finally { video.pause(); video.srcObject = null }
  }
  private async analyze(epoch: number) {
    if (epoch !== this.generation || this.busy || !this.state.approved || !this.hasSource()) return
    this.busy = true; this.publish({ phase: 'analyzing' })
    const question = this.state.question
    try {
      const frame = await (this.readFrame ? this.readFrame() : this.frame(epoch))
      if (epoch !== this.generation || !this.state.approved || !this.hasSource()) return
      const answer = await this.vision.infer(frame, question)
      if (epoch !== this.generation) return
      this.publish({ answer, frames: this.state.frames + 1, phase: this.state.mode === 'snapshot' ? 'result' : 'sharing' })
      if (this.state.readAloud && !this.speaker.say(answer)) this.publish({ speechNote: 'This browser has no on-device voice, so answers are shown but not read aloud.' })
      if (this.state.mode === 'stream') this.timer = setTimeout(() => { void this.analyze(epoch) }, config.sampleIntervalMs)
    } catch (error) { if (epoch === this.generation) { this.pauseWork(); this.busy = false; this.vision.close(); this.publish({ phase: 'error', ready: false, error: plainMessage(error, 'Local analysis failed.') }) } }
    finally { if (epoch === this.generation) this.busy = false }
  }
  private pauseWork() { ++this.generation; if (this.timer) clearTimeout(this.timer); this.timer = null }
  private closeSource() { const stream = this.stream; this.stream = null; stream?.getTracks().forEach(track => track.stop()); this.publish({ sourceReady: false }) }
  private sourceEnded() { this.finish(); this.closeSource() }
  /** Close the local panel without revoking the user's session approval/source. */
  finish() {
    this.speaker.stop()
    this.pauseWork()
    if (this.busy || this.state.loading) { this.vision.close(); this.publish({ ready: false, loading: false }) }
    this.busy = false
    if (this.state.phase === 'choosing') this.closeSource()
    if (this.state.pending) this.group?.settle('screen', this.state.pending.id, 'rejected')
    this.publish({ phase: 'idle', pending: null, question: '', answer: '', error: '', frames: 0, mode: null })
  }
  /** Explicit revoke, sign-out, or app/tab initialization boundary. */
  stop() { this.finish(); this.closeSource(); this.vision.close(); this.publish(initial()) }
  dispose() { this.stop(); this.listeners.clear() }
}

/** App wiring for the approval group. Lives here so code outside the screen modules never reads the screen object's members. */
export const screenGroupActions = (screen: ScreenAwareness): MemberActions => screen.groupActions
export function attachScreenGroup(screen: ScreenAwareness, group: ApprovalGroup) { screen.group = group }
