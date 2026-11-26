import Combine
import Foundation
import FirebaseAILogic

struct ScreenTool: Decodable {
    let name: String; let description: String; let instruction: String
    static func load() throws -> ScreenTool {
        guard let url = Bundle.main.url(forResource: "ScreenAwareness", withExtension: "json") else { throw ScreenPolicy.failure("Screen awareness configuration is missing. Rebuild Orbit.") }
        return try JSONDecoder().decode(Self.self, from: Data(contentsOf: url))
    }
    var declaration: FunctionDeclaration { FunctionDeclaration(name: name, description: description, parameters: ["action": .enumeration(values: ["snapshot", "stream", "status", "stop"]), "question": .string()], optionalParameters: ["question"]) }
}

/// The macOS implementation (ScreenCaptureKit picker, Vision and Apple's model). iOS has its own refusing ScreenAwareness of
/// the same name in iOS/ScreenAwarenessIOS.swift.
#if os(macOS)
@preconcurrency import ScreenCaptureKit
import AppKit
@MainActor private final class ScreenPickerObserver: NSObject, SCContentSharingPickerObserver {
    private weak var screen: ScreenAwareness?
    private let epoch: Int
    @MainActor init(screen: ScreenAwareness, epoch: Int) { self.screen = screen; self.epoch = epoch }
    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) { Task { @MainActor [weak self] in guard let self else { return }; screen?.pickerCancelled(epoch) } }
    nonisolated func contentSharingPickerStartDidFailWithError(_ error: any Error) { Task { @MainActor [weak self] in guard let self else { return }; screen?.pickerFailed(epoch) } }
    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didUpdateWith filter: SCContentFilter, for stream: SCStream?) { Task { @MainActor [weak self] in guard let self else { return }; screen?.pickerSelected(filter, epoch: epoch) } }
}

@MainActor final class ScreenAwareness: NSObject, ObservableObject {
    static let shared = ScreenAwareness()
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
    /// Read answers aloud with the Mac's on-device voice. Remembered on this Mac.
    @Published var readAloud = UserDefaults.standard.object(forKey: "orbit.screen.readAloud") as? Bool ?? true { didSet { UserDefaults.standard.set(readAloud, forKey: "orbit.screen.readAloud"); if !readAloud { speaker.stop() } } }
    private let speaker = LocalSpeaker()
    /// The voice for screen answers; empty means the best installed voice. Remembered on this Mac.
    @Published var voiceID = UserDefaults.standard.string(forKey: LocalSpeaker.voiceKey) ?? "" { didSet { if voiceID.isEmpty { UserDefaults.standard.removeObject(forKey: LocalSpeaker.voiceKey) } else { UserDefaults.standard.set(voiceID, forKey: LocalSpeaker.voiceKey) } } }
    func previewVoice() { speaker.preview() }
    var privateMode: Bool { phase != "idle" }
    private var windows = Set<UUID>()
    private var owner: String?
    private var approval = ScreenSessionApproval()
    private var epoch = 0
    private var pickerEpoch = 0
    private var mode = "snapshot"
    private var filter: SCContentFilter?
    private var work: Task<Void, Never>?
    private var runtime = LocalVision()
    private var statusItem: NSStatusItem?
    private var pickerObserver: ScreenPickerObserver?

    func attachWindow(_ id: UUID) { windows.insert(id) }
    func detachWindow(_ id: UUID) { windows.remove(id); if windows.isEmpty { stop() } }
    func activate(_ uid: String?) { if owner != uid { stop(); owner = uid } }
    func tool(_ args: [String: Any]) -> [String: Any] {
        do {
            let request = try ScreenPolicy.request(args)
            if request.action == "status" { return ["status": phase, "localOnly": true, "approvedForSession": approval.valid(owner: owner), "sourceReady": sourceReady, "requiresConfirmation": pending != nil] }
            if request.action == "stop" { stop(); return ["status": "stopped", "localOnly": true] }
            guard let owner, !owner.isEmpty else { throw ScreenPolicy.failure("Sign in to Orbit before requesting screen access.") }
            if ["analyzing", "choosing"].contains(phase) || checking { return ["status": "busy", "localOnly": true] }
            finish(); question = request.question; mode = request.action
            if approval.valid(owner: owner) {
                phase = filter == nil ? "reconnect" : "ready"
                if filter != nil, ready { run(mode) }
                return ["status": filter == nil ? "source_selection_required" : "local_processing", "localOnly": true, "approvedForSession": true]
            }
            pending = ScreenConsent(id: UUID().uuidString.lowercased(), owner: owner, mode: mode, question: question, expiresAt: Date().addingTimeInterval(60))
            phase = "confirmation"
            return ["status": "confirmation_required", "requestId": pending!.id, "localOnly": true, "message": "Approve screen access once for this app session and select an OS source. Later requests reuse this approval. Nothing is captured yet; local answers never return to the cloud conversation."]
        } catch { return ["status": "error", "error": error.orbitMessage] }
    }
    func checkModel() {
        guard !checking else { return }; checking = true; error = ""
        let current = epoch
        Task {
            do { try await runtime.check(); if current == epoch { ready = true } }
            catch { if current == epoch { ready = false; self.error = error.orbitMessage } }
            if current == epoch { checking = false }
        }
    }
    /// This is the only approval setter: called by the user's first-session button.
    func approve(_ id: String, stopCloud: () -> Void) {
        guard let consent = pending, consent.valid(id: id, owner: owner), !question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, question.count <= 1000 else { error = "This first confirmation expired or changed. Request screen access again."; return }
        guard ready else { error = "Check the local model before allowing access."; return }
        guard approval.approve(consent, id: id, owner: owner) else { return }
        approved = true; pending = nil; stopCloud(); chooseSource()
    }
    /// The user's own spoken or typed yes or no to "Can Orbit look at your screen…?" (never the model's words). Yes does what the panel's Allow button does
    /// (the OS picker still needs a tap); no does what Cancel does.
    func answerConsent(_ yes: Bool, stopCloud: () -> Void) throws {
        guard let consent = pending else { throw ScreenPolicy.failure("Screen access isn't waiting for an answer.") }
        guard yes else { finish(); return }
        guard ready else { throw ScreenPolicy.failure("Check the local model before allowing access.") }
        approve(consent.id, stopCloud: stopCloud)
        guard approved else { throw ScreenPolicy.failure(error.isEmpty ? "Screen access could not be allowed. Request it again." : error) }
    }
    func chooseSource() {
        guard approval.valid(owner: owner), ready, !["choosing", "analyzing"].contains(phase) else { return }
        if filter != nil { run(mode); return }
        pauseWork(); pauseCloud(); phase = "choosing"; error = ""
        pickerEpoch += 1
        var settings = SCContentSharingPickerConfiguration()
        settings.allowedPickerModes = [.singleDisplay, .singleWindow]
        settings.allowsChangingSelectedContent = false
        let picker = SCContentSharingPicker.shared
        let observer = ScreenPickerObserver(screen: self, epoch: pickerEpoch); pickerObserver = observer
        picker.defaultConfiguration = settings; picker.add(observer); picker.isActive = true; picker.present()
    }
    fileprivate func pickerCancelled(_ expected: Int) { if expected == pickerEpoch { sourceLost() } }
    fileprivate func pickerFailed(_ expected: Int) { if expected == pickerEpoch { sourceLost(); phase = "reconnect"; error = "macOS could not open the source. Session approval is remembered; choose a source again." } }
    fileprivate func pickerSelected(_ selected: SCContentFilter, epoch expected: Int) {
        guard expected == pickerEpoch, phase == "choosing", approval.valid(owner: owner) else { return }
        filter = selected; sourceReady = true; phase = "ready"; installStopControl(); run(mode)
    }
    private func pauseCloud() { NotificationCenter.default.post(name: .init("OrbitScreenPrivacy"), object: nil) }
    func run(_ requestedMode: String = "snapshot") {
        guard approval.valid(owner: owner), filter != nil, ready, phase != "analyzing", !question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, question.count <= 1000 else { return }
        pauseWork(); mode = requestedMode; pauseCloud(); error = ""
        let current = epoch, prompt = question
        phase = "analyzing"
        work = Task { await self.analyze(current, question: prompt) }
    }
    private func analyze(_ current: Int, question prompt: String) async {
        do {
            while current == epoch, !Task.isCancelled, approval.valid(owner: owner), let filter {
                let settings = SCStreamConfiguration()
                let bounds = filter.contentRect
                let scale = min(1, 1440 / max(bounds.width, bounds.height))
                settings.width = max(2, Int(bounds.width * scale)); settings.height = max(2, Int(bounds.height * scale))
                settings.capturesAudio = false; settings.showsCursor = false
                phase = "analyzing"
                let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: settings)
                guard current == epoch, !Task.isCancelled, approval.valid(owner: owner) else { return }
                guard let jpeg = NSBitmapImageRep(cgImage: image).representation(using: .jpeg, properties: [.compressionFactor: 0.75]), jpeg.count <= 2_097_152 else { throw ScreenPolicy.failure("Choose a smaller screen source.") }
                let result = try await runtime.analyze(jpeg, question: prompt)
                guard current == epoch, !Task.isCancelled else { return }
                answer = result; frames += 1
                if readAloud { speaker.say(result) }
                if mode == "snapshot" { phase = "result"; return }
                phase = "sharing"
                try await Task.sleep(for: .seconds(5))
            }
        } catch is CancellationError {} catch {
            if current == epoch { sourceLost(); phase = "error"; ready = false; self.error = (error as NSError).domain == "OrbitLocalScreen" ? error.orbitMessage : "Apple’s local screen analysis could not complete. Check Apple Intelligence and choose a smaller text area; session approval is remembered. No cloud fallback is used." }
        }
    }
    private func installStopControl() {
        removeStopControl()
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.title = "◉ Orbit screen"
        item.button?.toolTip = "Screen access is enabled for this app session. Click to stop."
        let menu = NSMenu(); let stop = NSMenuItem(title: "Stop screen access", action: #selector(stopFromMenu), keyEquivalent: "")
        stop.target = self; menu.addItem(stop); item.menu = menu; statusItem = item
    }
    @objc private func stopFromMenu() { stop() }
    private func removeStopControl() { if let statusItem { NSStatusBar.system.removeStatusItem(statusItem) }; statusItem = nil }
    private func closePicker() { pickerEpoch += 1; if let pickerObserver { SCContentSharingPicker.shared.remove(pickerObserver) }; pickerObserver = nil; SCContentSharingPicker.shared.isActive = false }
    private func pauseWork() { epoch += 1; work?.cancel(); work = nil; runtime.cancel(); runtime = LocalVision(); checking = false }
    func finish() { if phase == "choosing" { closePicker() }; pauseWork(); speaker.stop(); pending = nil; question = ScreenPolicy.defaultQuestion; answer = ""; error = ""; frames = 0; phase = "idle" }
    func sourceLost() { finish(); filter = nil; sourceReady = false; closePicker(); removeStopControl() }
    func stop() { sourceLost(); approval.reset(); approved = false; ready = false }
}
#endif
