type Recognition = {
  lang: string; continuous: boolean; interimResults: boolean;
  onresult: ((event: {results: ArrayLike<ArrayLike<{transcript: string}>>}) => void) | null;
  onerror: ((event: {error: string}) => void) | null; onend: (() => void) | null;
  start(): void; abort(): void;
}
type SpeechWindow = Window & { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition }

export function dictatedAccountValue(value: string, email: boolean) {
  const text = value.trim().replace(email ? /^(?:my email(?: address)? is|my address is|it is|it's)\s+/i : /^(?:my name is|call me|i am|i'm)\s+/i, '')
  return email ? text.toLowerCase().replace(/\s+at\s+/g, '@').replace(/\s+dot\s+/g, '.').replace(/\s+underscore\s+/g, '_').replace(/\s+(?:dash|hyphen)\s+/g, '-').replace(/\s+plus\s+/g, '+').replace(/\s+/g, '').replace(/[.,!?]+$/, '').slice(0,254) : text.slice(0,80)
}

/** Pre-account speech only. No Firebase, model, password, or storage API. */
export class AccountVoice {
  private recognition?: Recognition
  private generation = 0
  private deadline?: ReturnType<typeof setTimeout>
  constructor(private status: (message: string) => void) {}
  stop() {
    ++this.generation
    clearTimeout(this.deadline); this.deadline = undefined
    const old = this.recognition; this.recognition = undefined
    if (old) { old.onresult = old.onerror = old.onend = null; old.abort() }
    window.speechSynthesis?.cancel()
  }
  speak(prompt: string) {
    this.stop()
    if (!window.speechSynthesis || typeof SpeechSynthesisUtterance === 'undefined') return
    const utterance = new SpeechSynthesisUtterance(prompt)
    utterance.lang = navigator.language || 'en-US'
    // Prefer an installed voice; never send credentials to an AI model.
    utterance.voice = window.speechSynthesis.getVoices().find(voice => voice.localService && voice.lang.split('-')[0] === utterance.lang.split('-')[0]) ?? null
    window.speechSynthesis.speak(utterance)
  }
  listen(field: 'name' | 'email', receive: (value: string) => void) {
    this.stop()
    const current = this.generation
    const speech = window as SpeechWindow
    const Constructor = speech.SpeechRecognition || speech.webkitSpeechRecognition
    if (!Constructor) { this.status('Voice entry is unavailable in this browser. You can type instead.'); return }
    const recognition = new Constructor(); this.recognition = recognition
    recognition.lang = navigator.language || 'en-US'; recognition.continuous = false; recognition.interimResults = false
    recognition.onresult = event => {
      if (current !== this.generation) return
      const value = dictatedAccountValue(event.results[0]?.[0]?.transcript || '', field === 'email')
      this.stop(); if (value) receive(value)
      this.status('Review what I heard, then choose Continue.')
    }
    recognition.onerror = () => { if (current === this.generation) { this.stop(); this.status('Could not hear that. Try again or type your answer.') } }
    recognition.onend = () => { if (current === this.generation) { this.stop(); this.status('Listening ended. Review your answer or try again.') } }
    this.status(field === 'name' ? 'Listening for your name…' : 'Listening for your email. Say at and dot for the address.')
    try {
      recognition.start()
      this.deadline = setTimeout(() => { if (current === this.generation) { this.stop(); this.status('Dictation ended. You can type or try again.') } }, 15_000)
    } catch { this.stop(); this.status('Voice entry is unavailable. You can type instead.') }
  }
}
