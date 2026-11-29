import Foundation

/// A model request that passed `GitHubModel.checkModelArgs`.
struct GitHubRequest {
    var operation: String
    var connectionId: String?
    var intent: String?
    var params: [String: Any]
    var toolName: String?
    var arguments: [String: Any]
    var taskId: String?
}

/// Pure GitHub rules shared by GitHubStore, the cards and scripts/check-github.swift (spec: .kiro/specs/github-integration).
/// Mirrors frontends/web/src/lib/github.ts. The model can only prepare; approval is a card control.
struct GitHubModel: @unchecked Sendable {
    let tool: [String: Any]
    let intents: [String: Any]
    let policy: [String: Any]
    init(tool: [String: Any], intents: [String: Any], policy: [String: Any]) { self.tool = tool; self.intents = intents; self.policy = policy }
    init(toolURL: URL, intentsURL: URL, policyURL: URL) throws {
        func read(_ url: URL) throws -> [String: Any] {
            guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { throw GitHubModel.failure("The GitHub settings are unreadable. Rebuild Orbit.") }
            return value
        }
        self.init(tool: try read(toolURL), intents: try read(intentsURL), policy: try read(policyURL))
    }
    static func bundled() throws -> GitHubModel {
        guard let t = Bundle.main.url(forResource: "GitHubTool", withExtension: "json"), let i = Bundle.main.url(forResource: "GitHubIntents", withExtension: "json"),
              let p = Bundle.main.url(forResource: "GitHubTools", withExtension: "json") else { throw failure("The GitHub settings are missing. Rebuild Orbit.") }
        return try GitHubModel(toolURL: t, intentsURL: i, policyURL: p)
    }
    /// `code` is the backend's machine-readable refusal code (for example `read_only_connection`), when there is one.
    static func failure(_ message: String, code: String? = nil) -> NSError {
        var info: [String: Any] = [NSLocalizedDescriptionKey: message]; if let code { info["code"] = code }
        return NSError(domain: "OrbitGitHub", code: 1, userInfo: info)
    }
    var name: String { tool["name"] as? String ?? "github" }
    var description: String { tool["description"] as? String ?? "" }
    var instruction: String { tool["instruction"] as? String ?? "" }
    var operations: [String] { tool["operations"] as? [String] ?? [] }
    var modelFields: [String] { tool["modelFields"] as? [String] ?? [] }
    var intentNames: [String] { Array((intents["intents"] as? [String: Any] ?? [:]).keys).sorted() }
    var allowedHosts: [String] { policy["allowedHosts"] as? [String] ?? [] }
    var labels: [String: Any] { intents["labels"] as? [String: Any] ?? [:] }
    /// Card wording always comes from github-intents.json `labels`, so every client shows the same words.
    func label(_ key: String) -> String { labels[key] as? String ?? key }
    private func nested(_ group: String, _ key: String) -> String? { (labels[group] as? [String: Any])?[key] as? String }
    func tierLabel(_ tier: String) -> String { nested("tiers", tier) ?? tier }
    func statusLabel(_ status: String) -> String { nested("status", status) ?? status.replacingOccurrences(of: "_", with: " ") }
    func visibilityLabel(_ value: String?) -> String { nested("visibility", value ?? "unknown") ?? value ?? nested("visibility", "unknown") ?? "" }
    func typedPrompt(_ text: String) -> String { label("typedPrompt").replacingOccurrences(of: "{text}", with: text) }

    // ----- URLs -----
    /// Only https links on github.com that the backend returned; anything else isn't opened.
    func safeGitHubURL(_ raw: Any?) -> URL? {
        guard let raw = raw as? String, raw.count <= 2000, let url = URL(string: raw), url.scheme == "https", let host = url.host?.lowercased(), allowedHosts.contains(host),
              url.user == nil, url.password == nil, url.port == nil || url.port == 443 else { return nil }
        return url
    }
    /// GitHub's authorization page; only https://github.com/login/oauth/authorize is opened.
    /// Polling asks for status without installations; keep the last installation list per connection so the card doesn't lose it.
    static func carryInstallations(_ previous: [String: Any], _ fresh: [String: Any]) -> [String: Any] {
        var old: [String: Any] = [:]
        for row in previous["connections"] as? [[String: Any]] ?? [] { if let id = row["id"] as? String, let value = row["installations"] { old[id] = value } }
        var merged = fresh
        merged["connections"] = (fresh["connections"] as? [[String: Any]] ?? []).map { row -> [String: Any] in
            guard row["installations"] == nil, let id = row["id"] as? String, let kept = old[id] else { return row }
            var copy = row; copy["installations"] = kept; return copy
        }
        return merged
    }
    static func safeAuthorizationURL(_ raw: Any?) -> URL? {
        guard let raw = raw as? String, let url = URL(string: raw), url.scheme == "https", url.host?.lowercased() == "github.com", url.path == "/login/oauth/authorize",
              url.user == nil, url.password == nil, url.port == nil || url.port == 443 else { return nil }
        return url
    }

    // ----- the model's tool -----
    /// Refuses anything outside the shared allowlist before a request is made (spec Requirement 7.1).
    func checkModelArgs(_ args: [String: Any]) throws -> GitHubRequest {
        let extra = args.keys.filter { !modelFields.contains($0) }.sorted()
        guard extra.isEmpty else { throw Self.failure("Unsupported GitHub fields: \(extra.joined(separator: ", ")). Approval is available only on the review card.") }
        guard let operation = args["operation"] as? String, operations.contains(operation) else { throw Self.failure("Unsupported GitHub operation. Approval is available only on the review card.") }
        if operation == "intent" {
            guard let name = args["intent"] as? String, intentNames.contains(name) else { throw Self.failure("Unknown GitHub intent. Use one of: " + intentNames.joined(separator: ", ")) }
        }
        func object(_ value: Any?, _ name: String, _ limit: Int) throws -> [String: Any] {
            guard let value else { return [:] }
            guard let text = value as? String, text.utf8.count <= limit else { throw Self.failure("\(name) must be a JSON object string.") }
            guard let data = text.data(using: .utf8), let parsed = try? JSONSerialization.jsonObject(with: data) else { throw Self.failure("\(name) must be valid JSON.") }
            guard let dictionary = parsed as? [String: Any] else { throw Self.failure("\(name) must be a JSON object.") }
            return dictionary
        }
        for key in ["connectionId", "toolName", "taskId", "intent"] where args[key] != nil && !(args[key] is String) { throw Self.failure("\(key) must be text.") }
        return GitHubRequest(operation: operation, connectionId: args["connectionId"] as? String, intent: args["intent"] as? String, params: try object(args["paramsJson"], "paramsJson", 160000),
                             toolName: args["toolName"] as? String, arguments: try object(args["argumentsJson"], "argumentsJson", 64000), taskId: args["taskId"] as? String)
    }
    /// The POST /api/github/tool body. An explicit connectionId wins, then the selected account; every request carries a fresh operationId.
    static func toolBody(_ request: GitHubRequest, selected: String, operationId: String) -> [String: Any] {
        var body: [String: Any] = ["operation": request.operation, "params": request.params, "arguments": request.arguments, "operationId": operationId]
        if let id = request.connectionId, !id.isEmpty { body["connectionId"] = id } else if !selected.isEmpty { body["connectionId"] = selected }
        if let intent = request.intent, !intent.isEmpty { body["intent"] = intent }
        if let name = request.toolName, !name.isEmpty { body["toolName"] = name }
        if let task = request.taskId, !task.isEmpty { body["taskId"] = task }
        return body
    }
    /// What the model hears. A pending write is `review_required` (never a success); the digest and approval stay on the card.
    static func modelResult(_ value: [String: Any]) -> [String: Any] {
        guard let action = value["action"] as? [String: Any], action["readOnly"] as? Bool != true else { return value }
        let status = action["status"] as? String ?? ""
        var out: [String: Any] = ["status": status == "pending" ? "review_required" : status, "taskId": action["id"] as Any, "tier": action["tier"] as Any]
        if let summary = (action["preview"] as? [String: Any])?["summary"] { out["summary"] = summary }
        if status == "pending" { Confirm.decorate(&out, prompt: action["approvalPrompt"] as? String, fallback: groupMember(action)) }
        return out
    }
    static func errorResult(_ error: Error) -> [String: Any] {
        var out: [String: Any] = ["status": "error", "error": error.orbitMessage.isEmpty ? "GitHub task failed. Check its status before retrying." : error.orbitMessage]
        if let code = (error as NSError).userInfo["code"] as? String { out["code"] = code }
        return out
    }

    // ----- cards -----
    /// The review row of a result: only a write that carries an id and the digest the card will display.
    static func reviewRow(_ result: [String: Any]) -> [String: Any]? {
        guard let row = result["action"] as? [String: Any], row["id"] is String, row["digest"] is String, row["readOnly"] as? Bool != true else { return nil }
        return row
    }
    static func reviewTitle(_ row: [String: Any]) -> String { row["tier"] as? String == "high" ? "GitHub change · confirm" : "GitHub change" }
    /// A read result's card (github_list, github_item or github_code) with the account, or nil.
    static func cardPresentation(_ result: [String: Any]) -> (kind: String, title: String, data: [String: Any])? {
        guard let card = result["card"] as? [String: Any], let kind = card["kind"] as? String, ["github_list", "github_item", "github_code"].contains(kind) else { return nil }
        let title: String
        if kind == "github_list" {
            let intent = card["intent"] as? String
            let fallback = intent == "inbox" ? "GitHub · needs your attention" : intent == "search" ? "GitHub search" : intent == "my_prs" ? "Your pull requests" : "Your issues"
            title = (card["title"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? fallback
        } else if kind == "github_code" {
            title = (card["title"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "GitHub file"
        } else {
            let number = (card["number"] as? NSNumber).flatMap { $0.intValue != 0 ? " #\($0.intValue)" : nil } ?? ""
            title = ((card["repo"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "GitHub") + number
        }
        var data = card
        if let account = (result["action"] as? [String: Any])?["account"] { data["account"] = account }
        return (kind, String(title.prefix(120)), data)
    }
    /// "GitHub · <label> · @<account>", the first line of a review card.
    static func reviewSource(_ row: [String: Any]) -> String { "GitHub · \(row["label"] as? String ?? "") · @\(row["account"] as? String ?? "")" }
    /// "head → base · abc1234 · clean", the pull request line of a review.
    static func pullLine(_ pull: [String: Any]) -> String {
        let state = (pull["mergeableState"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? (pull["mergeable"] as? Bool == false ? "not mergeable" : "mergeable")
        return "\(pull["headRef"] as? String ?? "") → \(pull["baseRef"] as? String ?? "") · \(String((pull["headSha"] as? String ?? "").prefix(7))) · \(state)"
    }
    /// "Checks: 1 passing · 1 failing · 0 pending".
    func checksLine(_ checks: [String: Any]?) -> String {
        func n(_ key: String) -> Int { (checks?[key] as? NSNumber)?.intValue ?? 0 }
        return "\(label("checks")): \(n("passing")) passing · \(n("failing")) failing · \(n("pending")) pending"
    }

    // ----- approval -----
    /// The approval body: the digest the card displayed, how the user said yes (`card`, `voice` or `typed`), and what the user typed only for the high tier. The backend checks both.
    static func approvalBody(_ row: [String: Any], typed: String?, via: String = "card") -> [String: Any] {
        var body: [String: Any] = ["digest": row["digest"] as? String ?? "", "via": via]
        if row["requiresTypedConfirmation"] as? Bool == true { body["typedConfirmation"] = typed ?? "" }
        return body
    }
    /// The reject body: how the user said no.
    static func cancelBody(via: String) -> [String: Any] { ["via": via] }
    /// A GitHub review as an approval-group member: a yes or no for ordinary changes; a change that needs the repository name takes only that name
    /// typed in the message box (`confirmText`), and a no rejects it.
    static func groupMember(_ row: [String: Any]) -> GroupMember {
        let preview = row["preview"] as? [String: Any], repo = row["repo"] as? String ?? ""
        var targets: [String] = []
        if let target = preview?["target"] as? [String: Any] {
            let number = (target["number"] as? NSNumber)?.stringValue ?? "", title = target["title"] as? String ?? ""
            targets = ["\(repo)#\(number) \(title)".trimmingCharacters(in: .whitespacesAndNewlines)]
        } else if !repo.isEmpty { targets = [repo] }
        let summary = (preview?["summary"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "Change on GitHub."
        let typed = row["requiresTypedConfirmation"] as? Bool == true
        let text = (row["confirmationText"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? (preview?["confirmationText"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? (typed && !repo.isEmpty ? repo : nil)
        return GroupMember(source: .github, id: row["id"] as? String ?? "", summary: summary, targets: targets, voice: true, tap: !typed, expiresAt: (row["expiresAt"] as? NSNumber)?.doubleValue, confirmText: typed ? text : nil)
    }
    /// The body of a group approval: the digest and `via`, plus the name the user typed for a change that needs it (only a typed answer reaches here).
    static func groupApprovalBody(_ row: [String: Any], via: String) throws -> [String: Any] {
        if row["requiresTypedConfirmation"] as? Bool == true {
            guard via == "typed" else { throw failure("Type the repository name in the message box, or approve this change on its own card.") }
            return approvalBody(row, typed: row["confirmationText"] as? String, via: via)
        }
        return approvalBody(row, typed: nil, via: via)
    }
    /// High tier: Approve stays disabled until the typed text equals the confirmation text (surrounding whitespace ignored, case and everything else exact).
    static func typedConfirmationMatches(_ row: [String: Any], typed: String) -> Bool {
        guard row["requiresTypedConfirmation"] as? Bool == true else { return true }
        return typed.trimmingCharacters(in: .whitespacesAndNewlines) == (row["confirmationText"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
