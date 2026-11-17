import voice from '../../../../shared/config/voice.json'

/** Speaker playback and microphone capture have separate lifetimes. Typing never
 * constructs an input graph or asks for microphone permission. */
export class LiveAudio {
  private output = new AudioContext({ sampleRate: 24_000 })
  private sources = new Map<AudioBufferSourceNode, number>()
  private next = 0
  private readonly bufferSeconds = Math.min(0.5, Math.max(0.08, voice.playbackBufferMs / 1000))
  private input: AudioContext | null = null
  private stream: MediaStream | null = null
  private capture: AudioWorkletNode | null = null
  private micGeneration = 0
  protectReplies = voice.protectSpeakerReplies
  private resumeMicAt = 0
  get replyProtected() {
    if (!this.protectReplies) return false
    if (this.sources.size) this.resumeMicAt = Math.max(this.resumeMicAt, this.output.currentTime + voice.replyEchoGuardMs / 1000)
    return this.output.currentTime < this.resumeMicAt
  }
  private closed = false
  constructor(private failed: (message: string) => void = () => {}) {
    this.output.onstatechange = () => {
      if (!this.closed && this.output.state !== 'running' && this.sources.size) this.failed('Audio playback paused. Type or tap Orbit to try again.')
    }
  }
  get playing() { return this.output.state === 'running' && this.sources.size > 0 }
  async prepare() { await this.output.resume(); if (this.output.state !== 'running') throw Error('Allow audio playback in your browser, then try again.') }
  play(base64: string) {
    if (this.closed) return
    const bytes = Uint8Array.from(atob(base64), value => value.charCodeAt(0))
    const count = Math.floor(bytes.length / 2)
    if (!count) return
    const buffer = this.output.createBuffer(1, count, 24_000), samples = buffer.getChannelData(0), view = new DataView(bytes.buffer)
    for (let i = 0; i < count; i++) samples[i] = view.getInt16(i * 2, true) / 32768
    const source = this.output.createBufferSource(); source.buffer = buffer; source.connect(this.output.destination)
    const start = this.next > this.output.currentTime ? this.next : this.output.currentTime + this.bufferSeconds
    this.sources.set(source, start); this.next = start + buffer.duration
    source.onended = () => { this.sources.delete(source); source.disconnect(); if (!this.sources.size) this.resumeMicAt = this.output.currentTime + voice.replyEchoGuardMs / 1000 }
    source.start(start)
  }
  interrupt() {
    for (const source of this.sources.keys()) { try { source.stop() } catch {} }
    this.sources.clear(); this.next = 0; this.resumeMicAt = this.output.currentTime + voice.replyEchoGuardMs / 1000
  }
  async enableMic(send: (data: string) => void) {
    const generation = ++this.micGeneration
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true }, video: false })
    if (generation !== this.micGeneration || this.closed) { stream.getTracks().forEach(track => track.stop()); return false }
    this.stream = stream
    stream.getAudioTracks().forEach(track => track.addEventListener('ended', () => {
      if (generation === this.micGeneration && !this.closed) this.failed('The microphone disconnected. You can type or start voice again.')
    }))
    const input = new AudioContext({ sampleRate: 16_000 }); this.input = input
    try {
      if (input.sampleRate !== 16_000) throw Error('This browser cannot capture the 16 kHz audio Orbit needs.')
      await input.audioWorklet.addModule('/orbit-capture.js')
      if (generation !== this.micGeneration || this.closed) return false
      const capture = new AudioWorkletNode(input, 'orbit-capture'); this.capture = capture
      capture.port.onmessage = ({ data }: MessageEvent<ArrayBuffer>) => {
        if (generation !== this.micGeneration || this.closed) return
        const bytes = this.replyProtected ? new Uint8Array(data.byteLength) : new Uint8Array(data)
        send(btoa(String.fromCharCode(...bytes)))
      }
      const mute = input.createGain(); mute.gain.value = 0
      input.createMediaStreamSource(stream).connect(capture); capture.connect(mute); mute.connect(input.destination)
      await input.resume()
      if (input.state !== 'running') throw Error('The microphone could not start. You can still type.')
      return generation === this.micGeneration && !this.closed
    } catch (error) { this.disableMic(); throw error }
  }
  disableMic() {
    ++this.micGeneration
    this.capture?.disconnect(); this.capture = null
    this.stream?.getTracks().forEach(track => track.stop()); this.stream = null
    const input = this.input; this.input = null
    void input?.close().catch(() => {})
  }
  async close() { this.closed = true; this.disableMic(); this.interrupt(); await this.output.close().catch(() => {}) }
}
