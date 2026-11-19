import { getAI, getGenerativeModel, GoogleAIBackend, ResponseModality } from 'firebase/ai'
import config from './firebase-config.json'
import voice from '../../../../shared/config/voice.json'
import journey from '../../../../shared/config/account-journey.json'
import { ensureAppCheck } from './firebase'
import type { PromptSpeaker } from './account-voice'

/** The only texts that may be sent for cloud speech before sign-in: Orbit's own fixed prompts, never user input. */
const PROMPTS = new Set([...Object.values(journey), `${journey.greeting} ${journey.name}`])
export const isAccountPrompt = (text: string) => PROMPTS.has(text)

/** Some responses are raw 16-bit PCM (audio/L16;rate=…); wrap those so every path plays a WAV. */
export function wavBytes(bytes: Uint8Array, mime: string) {
  if (/wav/i.test(mime) || String.fromCharCode(...bytes.subarray(0, 4)) === 'RIFF') return bytes
  const rate = Number(/rate=(\d+)/i.exec(mime)?.[1] || 24000)
  const header = new DataView(new ArrayBuffer(44)), text = (at: number, value: string) => [...value].forEach((c, i) => header.setUint8(at + i, c.charCodeAt(0)))
  text(0, 'RIFF'); header.setUint32(4, 36 + bytes.length, true); text(8, 'WAVE'); text(12, 'fmt ')
  header.setUint32(16, 16, true); header.setUint16(20, 1, true); header.setUint16(22, 1, true); header.setUint32(24, rate, true)
  header.setUint32(28, rate * 2, true); header.setUint16(32, 2, true); header.setUint16(34, 16, true); text(36, 'data'); header.setUint32(40, bytes.length, true)
  const out = new Uint8Array(44 + bytes.length); out.set(new Uint8Array(header.buffer)); out.set(bytes, 44); return out
}

/**
 * Speaks Orbit's fixed account prompts in Orbit's voice with Firebase AI Logic text-to-speech.
 * Needs App Check only (no account yet). Each prompt is synthesised once per page load.
 * Resolves false when cloud speech isn't available, so the caller can use the system voice.
 */
export class CloudPromptVoice implements PromptSpeaker {
  private cache = new Map<string, Promise<Uint8Array>>()
  private context?: AudioContext
  private source?: AudioBufferSourceNode
  private generation = 0
  private model?: ReturnType<typeof getGenerativeModel>
  private synthesize(text: string) {
    this.model ??= getGenerativeModel(getAI(ensureAppCheck(config, {
      debugToken: import.meta.env.DEV ? import.meta.env.VITE_FIREBASE_APPCHECK_DEBUG_TOKEN : undefined,
      siteKey: import.meta.env.VITE_FIREBASE_RECAPTCHA_ENTERPRISE_SITE_KEY,
    }), { backend: new GoogleAIBackend(), useLimitedUseAppCheckTokens: true }), {
      model: voice.promptModel,
      generationConfig: { responseModalities: [ResponseModality.AUDIO], speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: voice.voice } } } },
    })
    const result = this.model.generateContent([{ type: 'text', text, speechMetadata: { style: voice.promptStyle } }]).then(response => {
      const part = response.response.inlineDataParts()?.find(row => row.inlineData.mimeType.startsWith('audio/'))
      if (!part) throw Error('No speech was returned.')
      return wavBytes(Uint8Array.from(atob(part.inlineData.data), c => c.charCodeAt(0)), part.inlineData.mimeType)
    })
    result.catch(() => this.cache.delete(text)) // a failure is retried on the next request
    return result
  }
  stop() {
    ++this.generation
    try { this.source?.stop() } catch { /* already ended */ }
    this.source = undefined
  }
  async speak(text: string, ended: () => void = () => {}) {
    this.stop()
    if (!isAccountPrompt(text) || typeof AudioContext === 'undefined') return false
    const current = this.generation
    try {
      this.context ??= new AudioContext()
      if (this.context.state === 'suspended') await this.context.resume().catch(() => {})
      if (!this.cache.has(text)) this.cache.set(text, this.synthesize(text))
      const wav = await Promise.race([this.cache.get(text)!, new Promise<never>((_, reject) => setTimeout(() => reject(Error('timeout')), 8000))])
      if (current !== this.generation) return true // superseded: the newer request decides
      if (this.context.state !== 'running') return false // autoplay blocked; the system voice may still speak
      const buffer = await this.context.decodeAudioData(wav.slice().buffer)
      if (current !== this.generation) return true
      const source = this.context.createBufferSource(); source.buffer = buffer; source.connect(this.context.destination)
      source.onended = () => { if (this.source === source) { this.source = undefined; ended() } }
      source.start()
      this.source = source
      return true
    } catch { return current !== this.generation }
  }
}
