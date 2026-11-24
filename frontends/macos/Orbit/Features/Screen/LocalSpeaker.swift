#if os(macOS)
import AVFoundation
/// Reads local screen answers aloud with the Mac's own speech engine. AVSpeechSynthesizer runs on the device, so the answer
/// never reaches the cloud voice. While one answer is being read, only the newest waiting answer is kept.
@MainActor final class LocalSpeaker: NSObject, AVSpeechSynthesizerDelegate {
    struct Choice: Identifiable, Equatable { let id: String; let label: String }
    static let voiceKey = "orbit.screen.voice"
    private let synthesizer = AVSpeechSynthesizer()
    private var waiting: String?
    private var last = ""
    override init() { super.init(); synthesizer.delegate = self }
    private static var language: String { Locale.current.language.languageCode?.identifier ?? "en" }
    private static var region: String { Locale.current.identifier.replacingOccurrences(of: "_", with: "-") }
    private static func rank(_ quality: AVSpeechSynthesisVoiceQuality) -> Int { quality == .premium ? 2 : quality == .enhanced ? 1 : 0 }
    /// Installed voices for the user's language, best first. Novelty voices (Bells, Bubbles…) are left out.
    static func installed() -> [AVSpeechSynthesisVoice] {
        AVSpeechSynthesisVoice.speechVoices()
            .filter { $0.language.hasPrefix(language) && !$0.voiceTraits.contains(.isNoveltyVoice) }
            .sorted { (rank($0.quality), $0.language == region ? 1 : 0, $1.name) > (rank($1.quality), $1.language == region ? 1 : 0, $0.name) }
    }
    static func choices() -> [Choice] {
        installed().map { voice in
            let quality = voice.quality == .premium ? "Premium" : voice.quality == .enhanced ? "Enhanced" : "Basic"
            return Choice(id: voice.identifier, label: "\(voice.name) · \(quality) · \(voice.language)")
        }
    }
    /// True when only basic (compact) voices are installed, which sound robotic.
    static var onlyBasicVoices: Bool { !installed().contains { $0.quality != .default } }
    /// The chosen voice if it is still installed, otherwise the best installed voice for the user's language.
    static func current() -> AVSpeechSynthesisVoice? {
        if let id = UserDefaults.standard.string(forKey: voiceKey), let chosen = AVSpeechSynthesisVoice(identifier: id) { return chosen }
        return installed().first ?? AVSpeechSynthesisVoice(language: region)
    }
    /// Says the text unless it is the same as the last answer read (Watch mode repeats unchanged answers).
    func say(_ text: String) {
        let value = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !value.isEmpty, value != last else { return }
        last = value
        if synthesizer.isSpeaking { waiting = value; return }
        speak(value)
    }
    /// A short sample with the current voice, from Settings.
    func preview() { stop(); speak("This is how Orbit reads what’s on your screen.") }
    private func speak(_ value: String) {
        let utterance = AVSpeechUtterance(string: String(value.prefix(1200)))
        utterance.voice = Self.current()
        utterance.rate = AVSpeechUtteranceDefaultSpeechRate * 0.96
        utterance.postUtteranceDelay = 0.1
        synthesizer.speak(utterance)
    }
    func stop() { waiting = nil; last = ""; synthesizer.stopSpeaking(at: .immediate) }
    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        Task { @MainActor in if let next = self.waiting { self.waiting = nil; self.speak(next) } }
    }
}
#endif
