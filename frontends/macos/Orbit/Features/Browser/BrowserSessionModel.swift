import Foundation

/// Pure browse_web rules shared by the store, card and scripts/check-browser-session.swift.
struct BrowserSessionModel {
    let settings: [String: Any]
    static let modelFields = ["operation", "url", "ref", "element", "text", "submit", "values", "key", "tabAction", "index", "seconds", "direction", "accept"]
    static let activeStatuses: Set<String> = ["starting", "ready", "busy"]

    init(settings: [String: Any]) { self.settings = settings }
    init(contentsOf url: URL) throws {
        guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { throw Self.failure("The Orbit browser settings are unreadable. Rebuild Orbit.") }
        settings = value
    }
    static func bundled() throws -> BrowserSessionModel {
        guard let url = Bundle.main.url(forResource: "BrowserAutomation", withExtension: "json") else { throw failure("The Orbit browser settings are missing. Rebuild Orbit.") }
        return try BrowserSessionModel(contentsOf: url)
    }
    static func failure(_ message: String) -> NSError { NSError(domain: "OrbitBrowserSession", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }

    var name: String { settings["name"] as? String ?? "browse_web" }
    var description: String { settings["description"] as? String ?? "" }
    var instruction: String { settings["instruction"] as? String ?? "" }
    var notice: String { settings["cloudNotice"] as? String ?? "" }
    var operations: [String] { ((settings["operations"] as? [String: Any]) ?? [:]).keys.sorted() }
    var labels: [String: String] { settings["labels"] as? [String: String] ?? [:] }
    var scrollDirections: [String] { settings["scrollDirections"] as? [String] ?? ["down", "up", "top", "bottom"] }

    /// Builds the backend body for a model call. Approval, grants and closing are card controls only.
    func requestBody(_ args: [String: Any], operationID: String) throws -> [String: Any] {
        guard Set(args.keys).isSubset(of: Self.modelFields) else { throw Self.failure("Unsupported browser field. Approval is only available on the Orbit browser card.") }
        guard let operation = args["operation"] as? String, operations.contains(operation) else { throw Self.failure("Unsupported browser operation.") }
        var body: [String: Any] = ["operationId": operationID]
        for key in Self.modelFields { if let value = args[key], !(value is NSNull), (value as? String) != "" { body[key] = value } }
        return body
    }

    func label(_ status: String?) -> String {
        let key = status == "failed" ? "failed_action" : status == "expired" ? "expired_action" : status ?? ""
        return labels[key] ?? status ?? ""
    }

    static func describe(_ action: [String: Any]) -> String {
        let target = (action["element"] as? String) ?? (action["requestedElement"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "the page"
        switch action["tool"] as? String {
        case "type": return "Type “\(action["text"] as? String ?? "")” into \(target)" + (action["submit"] as? Bool == true ? " and submit" : "")
        case "select": return "Select \((action["values"] as? [String] ?? []).map { "“\($0)”" }.joined(separator: ", ")) in \(target)"
        case "press": return "Press \(action["key"] as? String ?? "")"
        case "attach": return "Attach your file “\(action["fileName"] as? String ?? action["text"] as? String ?? "")” with \(target)"
        case "dialog":
            let message = (action["element"] as? String ?? "").replacingOccurrences(of: #"^\w+ dialog: "#, with: "", options: .regularExpression)
            return "The page asks: " + message + ((action["text"] as? String).map { " · answer “\($0)”" } ?? "")
        default: return "Click \(target)"
        }
    }

    /// The approval body for an action or a workflow batch: the digest the card displayed and how the user said yes. The 10-minute site grant has no `via`.
    static func approvalBody(_ row: [String: Any], via: String) -> [String: Any] { ["digest": row["digest"] as? String ?? "", "via": via] }
    static func rejectBody(via: String) -> [String: Any] { ["via": via] }
    /// Letting the model see the browser's screenshots for this session (or stopping): `allow` and how the user said it.
    static func screenshotBody(allow: Bool, via: String) -> [String: Any] { ["allow": allow, "via": via] }
    static func safeWebURL(_ raw: String?) -> URL? {
        raw.flatMap(OrbitURL.validate)
    }

    static func session(_ state: [String: Any]) -> [String: Any]? { (state["session"] as? [String: Any]).flatMap { $0["status"] is String ? $0 : nil } }
    static func actions(_ state: [String: Any]) -> [[String: Any]] { state["actions"] as? [[String: Any]] ?? [] }
    static func pending(_ state: [String: Any]) -> [[String: Any]] { actions(state).filter { $0["status"] as? String == "pending_approval" } }
    static func needsFastPolling(_ state: [String: Any]) -> Bool {
        session(state)?["status"] as? String == "busy" || actions(state).contains { ["pending_approval", "executing"].contains($0["status"] as? String ?? "") }
    }
}
