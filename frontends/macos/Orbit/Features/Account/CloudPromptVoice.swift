@preconcurrency import AVFoundation
import FirebaseAILogic
import Foundation

/// Orbit's fixed account prompts in Orbit's voice, via Firebase AI Logic text-to-speech.
/// Needs App Check only (no account yet). Each prompt is synthesised once per launch.
@MainActor final class CloudPromptVoice {
    private let allowed = AccountJourney.load().prompts
    private var cache: [String: Data] = [:]
    private var task: Task<Void, Never>?
    private var timer: Task<Void, Never>?
    private var player: AVAudioPlayer?
    private var model: GenerativeModel?

    func stop() { timer?.cancel(); timer = nil; task?.cancel(); task = nil; player?.stop(); player = nil }

    /// Calls `done(false)` when the caller should use the system voice instead.
    func speak(_ text: String, ended: @escaping @MainActor () -> Void = {}, done: @escaping @MainActor (Bool) -> Void) {
        stop()
        guard allowed.contains(text) else { done(false); return }
        task = Task { [weak self] in
            guard let self else { return }
            do {
                let wav: Data
                if let cached = cache[text] { wav = cached }
                else {
                    // A slow response falls back to the system voice instead of leaving silence.
                    let deadline = Task { @MainActor [weak self] in
                        do { try await Task.sleep(for: .seconds(8)) } catch { return }
                        self?.task?.cancel(); done(false)
                    }
                    timer = deadline
                    defer { deadline.cancel() }
                    wav = try await synthesize(text)
                    cache[text] = wav
                }
                try Task.checkCancellation()
                Platform.prepareSpokenAudio()
                let player = try AVAudioPlayer(data: wav)
                self.player = player
                let playing = player.play()
                done(playing)
                if playing { try await Task.sleep(for: .seconds(player.duration + 0.15)); ended() }
            } catch {
                if !Task.isCancelled { done(false) }
            }
        }
    }

    private func synthesize(_ text: String) async throws -> Data {
        if model == nil {
            try VoiceSession.configureFirebase()
            guard let url = Bundle.main.url(forResource: "Voice", withExtension: "json") else { throw CancellationError() }
            let config = try JSONDecoder().decode(VoiceConfiguration.self, from: Data(contentsOf: url))
            model = FirebaseAI.firebaseAI(backend: .googleAI(), useLimitedUseAppCheckTokens: true).generativeModel(
                modelName: config.promptModel ?? "gemini-3.8-flash-tts",
                generationConfig: GenerationConfig(responseModalities: [.audio], speechConfig: SpeechConfig(voiceName: config.voice)))
            style = config.promptStyle
        }
        let response = try await model!.generateContent([ModelContent(parts: [TextPart(text, speechMetadata: style.map { SpeechMetadata(style: $0) })])])
        guard let part = response.inlineDataParts.first(where: { $0.mimeType.hasPrefix("audio/") }) else { throw CancellationError() }
        return PromptAudio.wav(part.data, mime: part.mimeType)
    }
    private var style: String?

    #if DEBUG
    /// Synthesises the first prompt against Firebase (no playback) and returns its duration in seconds.
    static func check() async throws -> (bytes: Int, seconds: Double) {
        let journey = AccountJourney.load(), voice = CloudPromptVoice()
        let wav = try await voice.synthesize(journey.greeting + " " + journey.name)
        let player = try AVAudioPlayer(data: wav)
        guard player.duration > 0.3 else { throw NSError(domain: "OrbitPromptVoice", code: 1, userInfo: [NSLocalizedDescriptionKey: "The speech audio was empty."]) }
        return (wav.count, player.duration)
    }
    #endif
}
