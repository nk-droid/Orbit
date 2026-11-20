/**
 * Reads local screen answers aloud with a voice the browser marks as local (`localService`). Remote voices, such as
 * Chrome's Google voices, send text to a server, so they are never used. With no local voice, nothing is spoken.
 */
export class LocalSpeaker {
  private last = ''
  constructor(private synth: SpeechSynthesis | undefined = typeof window !== 'undefined' ? window.speechSynthesis : undefined) {}
  private voice(): SpeechSynthesisVoice | null {
    const voices = this.synth?.getVoices().filter(voice => voice.localService) ?? []
    const language = (typeof navigator !== 'undefined' ? navigator.language : 'en-US').split('-')[0]
    // Prefer the natural-sounding downloads (Safari and macOS label them Premium or Enhanced), then the exact locale.
    const score = (voice: SpeechSynthesisVoice) => (/premium/i.test(voice.name) ? 4 : /enhanced|natural|neural/i.test(voice.name) ? 2 : 0) + (voice.lang === (typeof navigator !== 'undefined' ? navigator.language : '') ? 1 : 0)
    const matching = voices.filter(voice => voice.lang.split('-')[0] === language)
    return [...(matching.length ? matching : voices)].sort((a, b) => score(b) - score(a))[0] ?? null
  }
  /** Returns false when no on-device voice exists. Unchanged answers (Watch mode) are not repeated. */
  say(text: string): boolean {
    const value = text.trim()
    if (!value || value === this.last) return true
    const voice = this.voice()
    if (!this.synth || typeof SpeechSynthesisUtterance === 'undefined' || !voice) return false
    this.last = value
    const utterance = new SpeechSynthesisUtterance(value.slice(0, 1200))
    utterance.voice = voice; utterance.lang = voice.lang
    if (this.synth.speaking) this.synth.cancel()
    this.synth.speak(utterance)
    return true
  }
  stop() { this.last = ''; this.synth?.cancel() }
}
