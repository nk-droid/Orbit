#if os(iOS)
import AVFoundation
import Foundation

/// The iPhone/iPad audio session for a Live conversation: play and record, voice-chat processing (echo cancellation),
/// Bluetooth headsets and the speaker. Reports interruptions (calls, Siri, alarms) and route changes (headphones,
/// Bluetooth) to LiveAudioIO, which pauses or restarts its engine. Not used on macOS.
final class OrbitAudioSession: @unchecked Sendable {
    enum Event: Sendable { case interruptionBegan, interruptionEnded(shouldResume: Bool), routeChanged }
    var onEvent: (@Sendable (Event) -> Void)?
    private var observers: [NSObjectProtocol] = []
    private let lock = NSLock()

    /// Configures and activates the shared session. Call before the audio engine starts.
    func activate() throws {
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: .voiceChat, options: [.allowBluetoothHFP, .defaultToSpeaker])
        try session.setActive(true)
        observe(session)
    }

    /// Releases the session after the engine stopped, so other apps' audio can resume.
    func deactivate() {
        unobserve()
        try? AVAudioSession.sharedInstance().setActive(false, options: [.notifyOthersOnDeactivation])
    }

    /// Re-activates after an interruption ended. Throws if the system still refuses.
    func reactivate() throws { try AVAudioSession.sharedInstance().setActive(true) }

    private func observe(_ session: AVAudioSession) {
        lock.lock(); defer { lock.unlock() }
        guard observers.isEmpty else { return }
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: session, queue: nil) { [weak self] note in
            guard let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt, let type = AVAudioSession.InterruptionType(rawValue: raw) else { return }
            if type == .began { self?.onEvent?(.interruptionBegan); return }
            let options = (note.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt).map(AVAudioSession.InterruptionOptions.init(rawValue:)) ?? []
            self?.onEvent?(.interruptionEnded(shouldResume: options.contains(.shouldResume)))
        })
        observers.append(center.addObserver(forName: AVAudioSession.routeChangeNotification, object: session, queue: nil) { [weak self] note in
            guard let raw = note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt, let reason = AVAudioSession.RouteChangeReason(rawValue: raw) else { return }
            // A new or removed device changes the engine's I/O format; other reasons (category changes we made ourselves) don't.
            if reason == .newDeviceAvailable || reason == .oldDeviceUnavailable || reason == .override { self?.onEvent?(.routeChanged) }
        })
    }

    private func unobserve() {
        lock.lock(); defer { lock.unlock() }
        observers.forEach(NotificationCenter.default.removeObserver)
        observers = []
    }
}
#endif
