#if os(iOS)
import Combine
import Foundation

/// Screen awareness is not available on iPhone or iPad yet: iOS can capture other apps' screens only through a ReplayKit
/// broadcast extension. The tool refuses with the reason and never falls back to the cloud, and nothing is captured.
/// The macOS class of the same name (Features/Screen/ScreenAwareness.swift) does the real work, on the device only.
@MainActor final class ScreenAwareness: NSObject, ObservableObject {
    static let shared = ScreenAwareness()
    static let unavailable = "Screen awareness isn’t available on iPhone or iPad yet. Use it on the Mac, web or Android app."
    @Published private(set) var phase = "idle"
    @Published private(set) var pending: ScreenConsent?
    @Published var question = ScreenPolicy.defaultQuestion
    @Published private(set) var answer = ""
    @Published private(set) var error = ""
    @Published private(set) var ready = false
    @Published private(set) var checking = false
    @Published private(set) var frames = 0
    @Published private(set) var approved = false
    @Published private(set) var sourceReady = false
    @Published var readAloud = false
    @Published var voiceID = ""
    /// Always false: the screen path never runs here, so Orbit never enters local-screen mode.
    var privateMode: Bool { false }
    func previewVoice() {}
    func attachWindow(_ id: UUID) {}
    func detachWindow(_ id: UUID) {}
    func activate(_ uid: String?) {}
    func tool(_ args: [String: Any]) -> [String: Any] {
        if (args["action"] as? String) == "stop" { return ["status": "stopped", "localOnly": true] }
        if (args["action"] as? String) == "status" { return ["status": "unavailable", "localOnly": true, "approvedForSession": false, "sourceReady": false, "requiresConfirmation": false, "message": Self.unavailable] }
        return ["status": "unavailable", "localOnly": true, "error": Self.unavailable]
    }
    func checkModel() {}
    func approve(_ id: String, stopCloud: () -> Void) {}
    func answerConsent(_ yes: Bool, stopCloud: () -> Void) throws { throw ScreenPolicy.failure(Self.unavailable) }
    func chooseSource() {}
    func run(_ requestedMode: String = "snapshot") {}
    func finish() {}
    func sourceLost() {}
    func stop() {}
}
#endif
