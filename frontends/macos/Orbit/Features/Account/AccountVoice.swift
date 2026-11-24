@preconcurrency import AVFoundation
@preconcurrency import Speech
import Combine
import Foundation

enum AccountVoiceField: Sendable { case name, email }

/// Pre-account speech. Prompts use Orbit's cloud voice (fixed texts only) with the system voice as fallback;
/// dictation stays on on-device recognition. Never receives passwords.
@MainActor final class AccountVoice: ObservableObject {
    @Published private(set) var status = ""
    @Published private(set) var listening = false
    /// True while a prompt is being spoken (cloud or system voice), for the orb's speaking state.
    @Published private(set) var speaking = false
    private let systemDelegate = SystemSpeechDelegate()
    private let speaker = AVSpeechSynthesizer()
    private let cloud = CloudPromptVoice()
    private var engine: AVAudioEngine?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var recognizer: SFSpeechRecognizer?
    private var generation = 0
    private var tapped = false
    private var deadline: Task<Void, Never>?
    func stop() {
        generation += 1; listening = false; deadline?.cancel(); deadline = nil; speaker.stopSpeaking(at: .immediate); cloud.stop(); speaking = false
        task?.cancel(); task = nil; request?.endAudio(); request = nil
        if tapped { engine?.inputNode.removeTap(onBus: 0); tapped = false }
        engine?.stop(); engine = nil; recognizer = nil
    }
    func finish() {
        listening = false; request?.endAudio()
        if tapped { engine?.inputNode.removeTap(onBus: 0); tapped = false }
        engine?.stop(); engine = nil
        let current = generation; deadline?.cancel()
        deadline = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(3)) } catch { return }
            guard let self, current == self.generation else { return }
            self.stop(); self.status = "Dictation ended. You can type or try again."
        }
    }
    func speak(_ prompt: String) {
        stop(); status = ""
        let current = generation
        cloud.speak(prompt, ended: { [weak self] in if let self, current == self.generation { self.speaking = false } }) { [weak self] spoken in
            guard let self, current == self.generation else { return }
            if spoken { self.speaking = true } else { self.systemSpeak(prompt) }
        }
    }
    private func systemSpeak(_ prompt: String) {
        let current = generation
        speaker.delegate = systemDelegate
        systemDelegate.changed = { [weak self] active in if let self, current == self.generation { self.speaking = active } }
        Platform.prepareSpokenAudio()
        let utterance = AVSpeechUtterance(string: prompt)
        utterance.voice = AVSpeechSynthesisVoice(language: Locale.current.identifier.replacingOccurrences(of: "_", with: "-"))
        speaker.speak(utterance)
    }
    func listen(_ field: AccountVoiceField, receive: @escaping @MainActor (String) -> Void) {
        stop(); let current = generation; status = "Preparing voice entry…"
        Task { [self] in
            let speechAccess = await withCheckedContinuation { continuation in SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0) } }
            guard current == generation else { return }
            guard speechAccess == .authorized else { status = "Speech access is off. You can type instead."; return }
            let microphoneAccess = await AVCaptureDevice.requestAccess(for: .audio)
            guard current == generation else { return }
            guard microphoneAccess else { status = "Microphone access is off. You can type instead."; return }
            // System permission dialogs can briefly deactivate Orbit; wait for their dismissal.
            for _ in 0..<10 where !Platform.appIsActive {
                do { try await Task.sleep(for: .milliseconds(50)) } catch { return }
                guard current == generation else { return }
            }
            guard Platform.appIsActive else { status = "Return to Orbit and choose Use voice to try again."; return }
            guard let recognizer = SFSpeechRecognizer(locale: .current), recognizer.supportsOnDeviceRecognition else { status = "Local voice entry is unavailable in this language. You can type instead."; return }
            self.recognizer = recognizer
            let request = SFSpeechAudioBufferRecognitionRequest(); request.requiresOnDeviceRecognition = true; request.shouldReportPartialResults = false
            self.request = request
            Platform.prepareSpokenAudio()
            let engine = AVAudioEngine(); self.engine = engine
            let input = engine.inputNode, format = engine.inputNode.outputFormat(forBus: 0)
            guard format.sampleRate > 0, format.channelCount > 0 else { stop(); status = "A microphone is unavailable. You can type instead."; return }
            input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in request.append(buffer) }; tapped = true
            task = recognizer.recognitionTask(with: request) { [weak self] result, error in
                let text = result?.isFinal == true ? result?.bestTranscription.formattedString : nil
                let failed = error != nil
                Task { @MainActor in
                    guard let self, current == self.generation else { return }
                    if let text { self.stop(); receive(AccountJourney.dictation(text, email: field == .email)); self.status = "Review what I heard, then choose Continue." }
                    else if failed { self.stop(); self.status = "Could not hear that. Try again or type your answer." }
                }
            }
            do {
                engine.prepare(); try engine.start(); listening = true; status = field == .name ? "Listening for your name…" : "Listening for your email. Say at and dot for the address."
                deadline = Task { [weak self] in
                    do { try await Task.sleep(for: .seconds(12)) } catch { return }
                    guard let self, current == self.generation else { return }; self.finish()
                }
            }
            catch { stop(); status = "Voice entry is unavailable. You can type instead." }
        }
    }
}

/// Reports system speech start and end to AccountVoice on the main actor.
private final class SystemSpeechDelegate: NSObject, AVSpeechSynthesizerDelegate, @unchecked Sendable {
    var changed: (@MainActor (Bool) -> Void)?
    private func report(_ active: Bool) { let changed = changed; Task { @MainActor in changed?(active) } }
    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didStart utterance: AVSpeechUtterance) { report(true) }
    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) { report(false) }
    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) { report(false) }
}
