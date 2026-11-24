import Foundation
/// Pure rules for device-targeted commands, from shared/config/device-tool.json. Shared by the store, the card and scripts/check-device-commands.swift.
struct DeviceCommandModel {
    let config: [String: Any]
    init(config: [String: Any]) { self.config = config }
    init(url: URL) throws {
        guard let config = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { throw Self.failure("The device settings are unreadable. Rebuild Orbit.") }
        self.config = config
    }
    static func bundled() throws -> DeviceCommandModel {
        guard let url = Bundle.main.url(forResource: "DeviceTool", withExtension: "json") else { throw failure("The device settings are missing. Rebuild Orbit.") }
        return try DeviceCommandModel(url: url)
    }
    static func failure(_ message: String) -> NSError { NSError(domain: "OrbitDevices", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }
    static let cardFields = ["kind", "title", "body", "items", "chart"]
    static let argFields = ["operation", "device", "action", "commandId", "url"] + cardFields
    var name: String { config["name"] as? String ?? "use_device" }
    var description: String { config["description"] as? String ?? "" }
    var instruction: String { config["instruction"] as? String ?? "" }
    var operations: [String] { config["operations"] as? [String] ?? [] }
    var actions: [String] { ["show_card", "open_url"].filter { ((config["actions"] as? [String: Any]) ?? [:])[$0] != nil } }
    var terminal: Set<String> { Set(config["terminalStatuses"] as? [String] ?? []) }
    private var poll: [String: Double] { config["pollSeconds"] as? [String: Double] ?? [:] }
    var foregroundPoll: Double { poll["foreground"] ?? 4 }
    var backgroundPoll: Double { poll["background"] ?? 10 }
    var waitSeconds: Double { config["waitSeconds"] as? Double ?? 8 }
    var messageLimit: Int { (config["limits"] as? [String: Int])?["message"] ?? 300 }
    private var ttlMinutes: Int { Int((config["ttlSeconds"] as? Double ?? 300) / 60) }
    /// The assistant's arguments: only known fields and operations. There is no approve, tap or open-here operation.
    func checkArgs(_ args: [String: Any]) throws {
        guard Set(args.keys).isSubset(of: Self.argFields), let operation = args["operation"] as? String, operations.contains(operation) else { throw Self.failure("Unsupported device operation or field.") }
    }
    /// The card fields a remote show_card may carry. The local present() validates them fully.
    static func cardArgs(_ args: [String: Any]) -> [String: Any] { args.filter { cardFields.contains($0.key) } }
    /// What the assistant and the sender's note say about an outcome. Mirrors the web and Android wording.
    func outcome(_ command: [String: Any]) -> String {
        let target = command["target"] as? [String: Any], where_ = target?["displayName"] as? String ?? "the other device"
        let message = command["message"] as? String ?? "", open = command["action"] as? String == "open_url"
        switch command["status"] as? String ?? "" {
        case "done": return open ? "Opened in Chrome on \(where_)." : "Shown on \(where_)."
        case "needs_tap": return "Waiting for you to tap Open on \(where_)."
        case "declined": return "Dismissed on \(where_)."
        case "failed": return "\(where_) couldn’t do it" + (message.isEmpty ? "." : ": \(message)")
        case "expired": return "\(where_) didn’t pick this up in time. Nothing happened there."
        case "delivered": return "Delivered to \(where_). Waiting for it to finish."
        default: return target?["online"] as? Bool == true ? "Sent to \(where_). Waiting for it to pick this up." : "\(where_) isn’t open right now. It will show this if Orbit opens there within \(ttlMinutes) minutes."
        }
    }
    /// The Mac's own handling of a received command, before any tap: cards are shown, pages wait for the user.
    enum Plan: Equatable { case showCard, askToOpen(String), refuse(String) }
    static func plan(_ command: [String: Any]) -> Plan {
        let args = command["args"] as? [String: Any] ?? [:]
        switch command["action"] as? String {
        case "show_card": return .showCard
        case "open_url":
            guard let url = args["url"] as? String, let parsed = URL(string: url), ["http", "https"].contains(parsed.scheme ?? ""), parsed.host?.isEmpty == false, parsed.user == nil, parsed.password == nil else { return .refuse("That isn’t a web address Orbit can open.") }
            return .askToOpen(url)
        default: return .refuse("Orbit on this device doesn’t support that action.")
        }
    }
}
