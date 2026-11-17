import Combine
import Foundation

struct SetupStep: Decodable { let id: String; let title: String; let prompt: String; let button: String }
struct SetupDefinition: Decodable {
    let name: String; let description: String; let instruction: String; let steps: [SetupStep]; let services: [String]; let voiceWelcome: String
    static func load() throws -> Self {
        guard let url = Bundle.main.url(forResource: "SetupTool", withExtension: "json") else { throw NSError(domain: "OrbitSetup", code: 1, userInfo: [NSLocalizedDescriptionKey: "Setup prompts are missing. Rebuild Orbit."]) }
        return try JSONDecoder().decode(Self.self, from: Data(contentsOf: url))
    }
}
struct SetupProgress: Codable {
    var version = 2; var active = true; var index = 0; var services: [String] = []; var step: String? = nil
}

/// Local choices only: no OAuth, microphone, notifications, capture, or network APIs.
@MainActor final class SetupStore: ObservableObject {
    @Published private(set) var progress = SetupProgress(active: false)
    @Published private(set) var actionRequested = false
    @Published private(set) var error = ""
    let definition: SetupDefinition?
    var readiness: () -> [String: Any] = { ["googleConfigured": NSNull(), "googleConnections": 0, "googleServices": [], "notificationsEnabled": false, "voiceEnabled": false, "screenReady": false] }
    private var owner: String?
    private let read: (String) -> Data?
    private let write: (String, Data) -> Bool
    init(definition: SetupDefinition? = try? SetupDefinition.load(), read: @escaping (String) -> Data? = { UserDefaults.standard.data(forKey: $0) }, write: @escaping (String, Data) -> Bool = { UserDefaults.standard.set($1, forKey: $0); return true }) {
        self.definition = definition; self.read = read; self.write = write
    }
    var step: SetupStep? { guard let definition, definition.steps.indices.contains(progress.index) else { return nil }; return definition.steps[progress.index] }
    private var key: String { "orbit.setup.v1.\(owner ?? "")" }
    func canContinue() -> Bool {
        let ready = readiness()
        switch step?.id {
        case "google": return ready["googleConfigured"] as? Bool == true && (ready["googleConnections"] as? Int ?? 0) > 0 && progress.services.allSatisfy { (ready["googleServices"] as? [String] ?? []).contains($0) }
        case "notifications": return ready["notificationsEnabled"] as? Bool == true
        case "voice": return ready["voiceEnabled"] as? Bool == true
        case "screen": return ready["screenReady"] as? Bool == true
        case "welcome", "browser", "done": return true
        default: return false
        }
    }
    func activate(_ uid: String?) {
        owner = uid; error = ""; actionRequested = false
        guard uid != nil, let definition else { progress = SetupProgress(active: false); return }
        if let data = read(key), var row = try? JSONDecoder().decode(SetupProgress.self, from: data), [1, 2].contains(row.version), row.services.allSatisfy(definition.services.contains), Set(row.services).count == row.services.count {
            let legacy = ["google", "notifications", "voice", "screen", "done"]
            let id = row.version == 1 && legacy.indices.contains(row.index) ? legacy[row.index] : row.version == 2 ? row.step : nil
            if let index = definition.steps.firstIndex(where: { $0.id == id }) { row.index = index; row.version = 2; progress = row }
            else { progress = SetupProgress() }
        }
        else { progress = SetupProgress() }
    }
    private func save(_ value: SetupProgress) {
        var row = value; row.version = 2; row.step = definition?.steps[row.index].id
        progress = row; error = ""
        if let data = try? JSONEncoder().encode(row), write(key, data) { return }
        error = "Setup choices are available for this session. Device storage could not save them for next time."
    }
    func status() -> [String: Any] {
        ["status": "setup", "active": progress.active, "step": step?.id ?? "unavailable", "prompt": step?.prompt ?? "Setup prompts are unavailable in this build.", "selectedServices": progress.services, "readiness": readiness(), "actionRequested": actionRequested, "permissionGrantedByTool": false, "externalActionExecuted": false]
    }
    func context() -> String { (definition?.instruction ?? "") + "\nCurrent setup: " + String(data: (try? JSONSerialization.data(withJSONObject: status(), options: [.sortedKeys])) ?? Data(), encoding: .utf8)! }
    @discardableResult func choose(_ action: String) -> [String: Any] { tool(["action": action, "step": step?.id ?? ""]) }
    func restart() { _ = tool(["action": "restart"]) }
    @discardableResult func tool(_ args: [String: Any]) -> [String: Any] {
        do {
            func require(_ value: Bool, _ message: String) throws { if !value { throw NSError(domain: "OrbitSetup", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) } }
            try require(owner != nil && definition != nil, "This setup workspace has closed.")
            guard let definition, let action = args["action"] as? String else { throw NSError(domain: "OrbitSetup", code: 1) }
            try require(Set(args.keys).isSubset(of: ["action", "step", "services", "target"]), "Unsupported setup fields.")
            if ["status", "restart"].contains(action) {
                try require(Set(args.keys) == ["action"], "This action takes only action.")
                if action == "restart" { var row = progress; row.active = true; row.index = 0; actionRequested = false; save(row) }
                return status()
            }
            try require(progress.active && args["step"] as? String == step?.id, "The setup question changed. Read setup status before answering.")
            try require(["services", "connect"].contains(action) || args["services"] == nil, "Only services/connect can select Google apps.")
            try require(action == "navigate" || args["target"] == nil, "Only navigate takes a target.")
            var row = progress
            switch action {
            case "navigate":
                guard let target = args["target"] as? String, let index = definition.steps.firstIndex(where: { $0.id == target }) else { throw NSError(domain: "OrbitSetup", code: 1, userInfo: [NSLocalizedDescriptionKey: "Choose a supported onboarding step."]) }
                row.index = index; actionRequested = false; save(row)
            case "services", "connect":
                guard let selected = args["services"] as? [String] ?? (action == "connect" && args["services"] == nil ? row.services : nil) else { throw NSError(domain: "OrbitSetup", code: 1, userInfo: [NSLocalizedDescriptionKey: "Choose Google service IDs."]) }
                try require((action == "connect" || ["welcome", "google"].contains(step?.id ?? "")) && selected.count <= definition.services.count && selected.allSatisfy(definition.services.contains) && Set(selected).count == selected.count, "Choose only Gmail, Chat, Calendar, Docs, or Sheets once each.")
                row.index = definition.steps.firstIndex(where: { $0.id == "google" })!; row.services = selected; actionRequested = false; save(row)
                if action == "connect" {
                    var result = status()
                    if selected.isEmpty { result["status"] = "needs_details"; result["missing"] = ["services"]; result["message"] = "Which Google apps would you like to connect: Gmail, Chat, Calendar, Docs, or Sheets?" }
                    else if readiness()["googleConfigured"] as? Bool != true { result["status"] = "unavailable"; result["message"] = "Google connection setup is not available on this host yet. You can set up another integration or skip for now." }
                    else { actionRequested = true; result = status(); result["status"] = "connect_requested"; result["services"] = selected }
                    return result
                }
            case "prepare":
                try require(step?.id != "done", "Choose Finish setup or go back.")
                try require(step?.id != "google" || !row.services.isEmpty && readiness()["googleConfigured"] as? Bool == true, "Select Google apps and wait for the host to configure Google services. You can skip for now.")
                actionRequested = true; save(row)
                var result = status(); result["status"] = "requires_tap"; result["message"] = "Press \(step?.button ?? "the action button") in the setup card. Voice cannot grant permissions or consent."; return result
            case "back": row.index = max(0, row.index - 1); actionRequested = false; save(row)
            case "dismiss": row.active = false; actionRequested = false; save(row)
            case "next", "skip":
                let id = step?.id ?? ""
                try require(action == "skip" || canContinue(), "This step is not ready. Finish its user controls or say Skip for now.")
                row.index = min(definition.steps.count - 1, row.index + 1); row.active = id != "done"; actionRequested = false; save(row)
            default: try require(false, "Unsupported setup action. This tool cannot approve external services.")
            }
            return status()
        } catch { self.error = error.localizedDescription; var value = status(); value["status"] = "error"; value["error"] = error.localizedDescription; return value }
    }
}
