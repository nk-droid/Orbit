import Foundation

/// A model request that passed `NotionModel.checkModelArgs`.
struct NotionRequest {
    var operation: String
    var connectionId: String?
    var intent: String?
    var params: [String: Any]
    var toolName: String?
    var arguments: [String: Any]
    var taskId: String?
}

/// Pure Notion rules shared by NotionStore, the cards and scripts/check-notion.swift (spec: .kiro/specs/notion-integration).
/// Mirrors frontends/web/src/lib/notion.ts. The model can only prepare; approval is a card control.
struct NotionModel: @unchecked Sendable {
    let tool: [String: Any]
    let intents: [String: Any]
    let policy: [String: Any]
    init(tool: [String: Any], intents: [String: Any], policy: [String: Any]) { self.tool = tool; self.intents = intents; self.policy = policy }
    init(toolURL: URL, intentsURL: URL, policyURL: URL) throws {
        func read(_ url: URL) throws -> [String: Any] {
            guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { throw NotionModel.failure("The Notion settings are unreadable. Rebuild Orbit.") }
            return value
        }
        self.init(tool: try read(toolURL), intents: try read(intentsURL), policy: try read(policyURL))
    }
    static func bundled() throws -> NotionModel {
        guard let t = Bundle.main.url(forResource: "NotionTool", withExtension: "json"), let i = Bundle.main.url(forResource: "NotionIntents", withExtension: "json"),
              let p = Bundle.main.url(forResource: "NotionTools", withExtension: "json") else { throw failure("The Notion settings are missing. Rebuild Orbit.") }
        return try NotionModel(toolURL: t, intentsURL: i, policyURL: p)
    }
    /// `code` is the backend's machine-readable refusal code (for example `read_only_connection`), when there is one.
    static func failure(_ message: String, code: String? = nil) -> NSError {
        var info: [String: Any] = [NSLocalizedDescriptionKey: message]; if let code { info["code"] = code }
        return NSError(domain: "OrbitNotion", code: 1, userInfo: info)
    }
    var name: String { tool["name"] as? String ?? "notion" }
    var description: String { tool["description"] as? String ?? "" }
    var instruction: String { tool["instruction"] as? String ?? "" }
    var operations: [String] { tool["operations"] as? [String] ?? [] }
    var modelFields: [String] { tool["modelFields"] as? [String] ?? [] }
    var intentNames: [String] { Array((intents["intents"] as? [String: Any] ?? [:]).keys).sorted() }
    var allowedHosts: [String] { policy["allowedHosts"] as? [String] ?? [] }
    var labels: [String: Any] { intents["labels"] as? [String: Any] ?? [:] }
    /// Card wording always comes from notion-intents.json `labels`, so every client shows the same words.
    func label(_ key: String) -> String { labels[key] as? String ?? key }
    private func nested(_ group: String, _ key: String) -> String? { (labels[group] as? [String: Any])?[key] as? String }
    func tierLabel(_ tier: String) -> String { nested("tiers", tier) ?? tier }
    func statusLabel(_ status: String) -> String { nested("status", status) ?? status.replacingOccurrences(of: "_", with: " ") }
    func locationLabel(_ location: String?) -> String { nested("locations", location ?? "unknown") ?? location ?? "" }
    /// "Approved on the card / by voice / by typed reply" from `labels.approvedVia`.
    func approvedViaLabel(_ via: String) -> String { nested("approvedVia", via) ?? via }
    /// The shared yes/no rule, read from `voiceApproval` in notion-intents.json (same file the web client imports).
    var voiceApproval: VoiceApproval { VoiceApproval(intents["voiceApproval"] as? [String: Any] ?? [:]) }

    // ----- URLs -----
    /// Only https links on Notion's own hosts that the backend returned; anything else isn't opened.
    func safeNotionURL(_ raw: Any?) -> URL? {
        guard let raw = raw as? String, raw.count <= 2000, let url = URL(string: raw), url.scheme == "https", let host = url.host?.lowercased(), allowedHosts.contains(host),
              url.user == nil, url.password == nil, url.port == nil || url.port == 443 else { return nil }
        return url
    }
    /// The authorization page lives on the issuer Notion's metadata names; Orbit only opens https links on notion.com hosts.
    static func safeAuthorizationURL(_ raw: Any?) -> URL? {
        guard let raw = raw as? String, let url = URL(string: raw), url.scheme == "https", let host = url.host?.lowercased(),
              host == "mcp.notion.com" || host.hasSuffix(".notion.com"), url.user == nil, url.password == nil else { return nil }
        return url
    }

    // ----- the model's tool -----
    /// Refuses anything outside the shared allowlist before a request is made (spec Requirement 7.1).
    func checkModelArgs(_ args: [String: Any]) throws -> NotionRequest {
        let extra = args.keys.filter { !modelFields.contains($0) }.sorted()
        guard extra.isEmpty else { throw Self.failure("Unsupported Notion fields: \(extra.joined(separator: ", ")). Approval is available only on the review card.") }
        guard let operation = args["operation"] as? String, operations.contains(operation) else { throw Self.failure("Unsupported Notion operation. Approval is available only on the review card.") }
        if operation == "intent" {
            guard let name = args["intent"] as? String, intentNames.contains(name) else { throw Self.failure("Unknown Notion intent. Use one of: " + intentNames.joined(separator: ", ")) }
        }
        func object(_ value: Any?, _ name: String, _ limit: Int) throws -> [String: Any] {
            guard let value else { return [:] }
            guard let text = value as? String, text.utf8.count <= limit else { throw Self.failure("\(name) must be a JSON object string.") }
            guard let data = text.data(using: .utf8), let parsed = try? JSONSerialization.jsonObject(with: data) else { throw Self.failure("\(name) must be valid JSON.") }
            guard let dictionary = parsed as? [String: Any] else { throw Self.failure("\(name) must be a JSON object.") }
            return dictionary
        }
        for key in ["connectionId", "toolName", "taskId", "intent"] where args[key] != nil && !(args[key] is String) { throw Self.failure("\(key) must be text.") }
        return NotionRequest(operation: operation, connectionId: args["connectionId"] as? String, intent: args["intent"] as? String, params: try object(args["paramsJson"], "paramsJson", 160000),
                             toolName: args["toolName"] as? String, arguments: try object(args["argumentsJson"], "argumentsJson", 64000), taskId: args["taskId"] as? String)
    }
    /// The POST /api/notion/tool body. An explicit connectionId wins, then the selected workspace; every request carries a fresh operationId.
    static func toolBody(_ request: NotionRequest, selected: String, operationId: String) -> [String: Any] {
        var body: [String: Any] = ["operation": request.operation, "params": request.params, "arguments": request.arguments, "operationId": operationId]
        if let id = request.connectionId, !id.isEmpty { body["connectionId"] = id } else if !selected.isEmpty { body["connectionId"] = selected }
        if let intent = request.intent, !intent.isEmpty { body["intent"] = intent }
        if let name = request.toolName, !name.isEmpty { body["toolName"] = name }
        if let task = request.taskId, !task.isEmpty { body["taskId"] = task }
        return body
    }
    /// What the model hears. A pending write is `review_required` (never a success); the digest, tier text and approval stay on the card.
    static func modelResult(_ value: [String: Any]) -> [String: Any] {
        guard let action = value["action"] as? [String: Any], action["readOnly"] as? Bool != true else { return value }
        let status = action["status"] as? String ?? ""
        var out: [String: Any] = ["status": status == "pending" ? "review_required" : status, "taskId": action["id"] as Any, "tier": action["tier"] as Any]
        if let summary = (action["preview"] as? [String: Any])?["summary"] { out["summary"] = summary }
        if status == "pending" {
            if let prompt = action["approvalPrompt"] { out["approvalPrompt"] = prompt }
            out["message"] = "Ask the user the approvalPrompt now, then stop. Orbit hears their own yes or no (spoken or typed) and approves or rejects it; the card has buttons too. Nothing changes in Notion before that."
        }
        return out
    }
    static func errorResult(_ error: Error) -> [String: Any] {
        var out: [String: Any] = ["status": "error", "error": error.localizedDescription.isEmpty ? "Notion task failed. Check its status before retrying." : error.localizedDescription]
        if let code = (error as NSError).userInfo["code"] as? String { out["code"] = code }
        return out
    }

    // ----- cards -----
    /// The review row of a result: only a write that carries an id and the digest the card will display.
    static func reviewRow(_ result: [String: Any]) -> [String: Any]? {
        guard let row = result["action"] as? [String: Any], row["id"] is String, row["digest"] is String, row["readOnly"] as? Bool != true else { return nil }
        return row
    }
    static func reviewTitle(_ row: [String: Any]) -> String { row["tier"] as? String == "high" ? "Notion change · confirm" : "Notion change" }
    /// The review the assistant just asked about: a pending write from a tool result (nil for reads and decided actions).
    static func pendingReview(_ result: [String: Any]) -> [String: Any]? {
        guard let row = reviewRow(result), row["status"] as? String == "pending" else { return nil }
        return row
    }
    /// A read result's card (notion_list or notion_page) with the workspace name, or nil.
    static func cardPresentation(_ result: [String: Any]) -> (kind: String, title: String, data: [String: Any])? {
        guard let card = result["card"] as? [String: Any], let kind = card["kind"] as? String, kind == "notion_list" || kind == "notion_page" else { return nil }
        let title = kind == "notion_page" ? (card["title"] as? String ?? "Notion page") : card["intent"] as? String == "recent" ? "Recent Notion pages" : card["intent"] as? String == "query_database" ? "Notion database" : "Notion search"
        var data = card
        if let workspace = (result["action"] as? [String: Any])?["workspace"] { data["workspace"] = workspace }
        return (kind, String(title.prefix(120)), data)
    }
    /// "Notion · <label> · <workspace>", the first line of a review card.
    static func reviewSource(_ row: [String: Any]) -> String { "Notion · \(row["label"] as? String ?? "") · \(row["workspace"] as? String ?? "")" }
    static func pathText(_ value: Any?) -> String { (value as? [String])?.joined(separator: " › ") ?? (value as? String) ?? "" }

    // ----- approval -----
    /// The approval body: the digest the card displayed and how the user said yes (`card`, `voice` or `typed`). The backend checks the digest.
    static func approvalBody(_ row: [String: Any], via: String) -> [String: Any] { ["digest": row["digest"] as? String ?? "", "via": via] }
}
/// The user's own short yes or no (spec: notion-integration §7.5). Same rule as frontends/web/src/lib/voice-approval.ts and shared/fixtures/voice-approval.json.
struct VoiceApproval {
    let maxWords: Int, yes: [String], no: [String]
    init(_ config: [String: Any]) { maxWords = config["maxWords"] as? Int ?? 6; yes = config["yes"] as? [String] ?? []; no = config["no"] as? [String] ?? [] }
    /// Lowercase, ’ to ', anything but a-z, 0-9 and ' becomes a space, spaces collapse.
    static func normalize(_ raw: String) -> String {
        var out = ""
        for scalar in raw.lowercased().replacingOccurrences(of: "’", with: "'").unicodeScalars {
            let v = scalar.value
            out.unicodeScalars.append((v >= 97 && v <= 122) || (v >= 48 && v <= 57) || v == 39 ? scalar : " ")
        }
        return out.split(separator: " ").joined(separator: " ")
    }
    /// "yes", "no" or nil. Empty or too long decides nothing; phrases match whole words; negation wins.
    func decide(_ raw: String) -> String? {
        let text = Self.normalize(raw)
        if text.isEmpty || text.split(separator: " ").count > maxWords { return nil }
        let padded = " \(text) "
        if no.contains(where: { padded.contains(" \($0) ") }) { return "no" }
        if yes.contains(where: { padded.contains(" \($0) ") }) { return "yes" }
        return nil
    }
}
/// Collects the user's own speech transcript for one turn and hands it over at a boundary (the model starts answering, calls a tool, or the
/// turn ends). Only input transcription and typed messages go in; model output never does.
@MainActor final class UserAnswer {
    private var heard = ""
    private let hear: @MainActor (String, String) async -> Void
    init(_ hear: @escaping @MainActor (String, String) async -> Void) { self.hear = hear }
    func speech(_ chunk: String) { heard += chunk }
    /// The words so far, cleared at once so nothing is heard twice.
    private func take() -> String? { let text = heard.trimmingCharacters(in: .whitespacesAndNewlines); heard = ""; return text.isEmpty ? nil : text }
    func boundary() async { if let text = take() { await hear(text, "voice") } }
    /// Same as `boundary()` without waiting, for the receive loop (audio keeps playing while a decision is sent).
    func flush() { if let text = take() { Task { await hear(text, "voice") } } }
    func typed(_ text: String) async { heard = ""; await hear(text, "typed") }
    func reset() { heard = "" }
}
/// The review the assistant just asked about, and the one place a spoken or typed answer can decide it (web: NotionStore.asked / hearUser).
/// Cleared when that review is decided anywhere (card, another device, expiry), on approve, cancel and stop.
@MainActor final class NotionAnswerGate {
    private(set) var asked: [String: Any]?
    private let rules: () -> VoiceApproval
    private let approve: @MainActor ([String: Any], String) async -> Void
    private let cancel: @MainActor ([String: Any]) async -> Void
    init(rules: @escaping () -> VoiceApproval, approve: @escaping @MainActor ([String: Any], String) async -> Void, cancel: @escaping @MainActor ([String: Any]) async -> Void) { self.rules = rules; self.approve = approve; self.cancel = cancel }
    func ask(_ row: [String: Any]) { asked = row }
    func clear() { asked = nil }
    func clear(ifId id: String) { if asked?["id"] as? String == id { asked = nil } }
    /// A decided (non-pending) action clears `asked` when it is that review.
    func received(_ row: [String: Any]) { if row["status"] as? String != "pending", let id = row["id"] as? String { clear(ifId: id) } }
    @discardableResult func hearUser(_ text: String, via: String, now: Date = Date()) async -> String? {
        guard let row = asked else { return nil }
        if ((row["expiresAt"] as? NSNumber)?.doubleValue ?? 0) * 1000 < now.timeIntervalSince1970 * 1000 { asked = nil; return nil }
        let decision = rules().decide(text)
        if decision == "yes" { asked = nil; await approve(row, via) } else if decision == "no" { asked = nil; await cancel(row) }
        return decision
    }
}
