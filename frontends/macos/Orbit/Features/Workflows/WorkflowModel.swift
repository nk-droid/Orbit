import Foundation

/// A backend request the assistant's workflows tool maps to.
struct WorkflowRequest { let method: String; let path: String; let body: [String: Any]? }

/// Pure saved-workflow rules shared by the store, cards and scripts/check-workflows.swift.
struct WorkflowModel {
    let settings: [String: Any]
    /// The assistant's operations. Saving, approving, choosing and private values exist only on the cards.
    static let operations = ["list", "describe", "draft_from_session", "update_draft", "run", "status", "step_done", "answer", "guide", "cancel_run"]
    /// What Orbit is told once a draft is saved (see `Outcomes`). Same words on every client.
    static func savedSummary(_ name: String) -> String { "Save the workflow “\(name)”. They can say “run \(name)” to use it." }
    static func savedResult(_ name: String) -> [String: Any] { ["status": "saved", "workflow": name, "message": "Orbit saved “\(name)” when the user said yes. Tell them in a few words and call nothing else."] }
    static let modelFields = ["operation", "workflow", "name", "draftId", "changesJson", "paramsJson", "runId", "path", "outputJson", "param", "value", "ref"]
    static let activeStatuses: Set<String> = ["running", "waiting_assistant", "waiting_device", "waiting_user", "waiting_approval"]

    init(settings: [String: Any]) { self.settings = settings }
    init(contentsOf url: URL) throws {
        guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { throw Self.failure("The workflow settings are unreadable. Rebuild Orbit.") }
        settings = value
    }
    static func bundled() throws -> WorkflowModel {
        guard let url = Bundle.main.url(forResource: "Workflows", withExtension: "json") else { throw failure("The workflow settings are missing. Rebuild Orbit.") }
        return try WorkflowModel(contentsOf: url)
    }
    /// The save body: the digest of the version the card shows and how the user said yes (`card`, `voice` or `typed`).
    static func saveBody(digest: String, via: String) -> [String: Any] { ["digest": digest, "via": via] }
    static func failure(_ message: String) -> NSError { NSError(domain: "OrbitWorkflows", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }

    var name: String { settings["name"] as? String ?? "workflows" }
    var description: String { settings["description"] as? String ?? "" }
    var instruction: String { settings["instruction"] as? String ?? "" }
    var statusLabels: [String: String] { settings["statusLabels"] as? [String: String] ?? [:] }
    var effectLabels: [String: String] { settings["effectLabels"] as? [String: String] ?? [:] }
    func label(_ status: String?) -> String { statusLabels[status ?? ""] ?? status ?? "" }

    private static func json(_ raw: Any?, fallback: Any?) throws -> Any? {
        guard let raw = raw as? String, !raw.isEmpty else { return fallback }
        guard raw.count <= 20_000 else { throw failure("Pass JSON text of at most 20,000 characters.") }
        guard let value = try? JSONSerialization.jsonObject(with: Data(raw.utf8), options: [.fragmentsAllowed]) else { throw failure("That JSON could not be read.") }
        return value
    }

    /// Maps one model call to a backend request, or throws before anything reaches the network.
    static func request(_ args: [String: Any], operationID: String, timezone: String, revision: Int? = nil) throws -> WorkflowRequest {
        guard Set(args.keys).isSubset(of: modelFields) else { throw failure("Unsupported workflow field. Saving, approving and choosing happen only on Orbit’s cards.") }
        guard let operation = args["operation"] as? String, operations.contains(operation) else { throw failure("Unsupported workflow operation. Saving, approving and choosing happen only on Orbit’s cards.") }
        func need(_ key: String, _ limit: Int = 200) throws -> String {
            guard let value = (args[key] as? String).map(OrbitText.trimmed), !value.isEmpty, OrbitText.scalarCount(value) <= limit else { throw failure("\(key) is required.") }
            return value
        }
        func id(_ key: String) throws -> String {
            let value = try need(key, 64)
            guard value.range(of: "^[0-9a-fA-F-]{36}$", options: .regularExpression) != nil else { throw failure("\(key) must be an Orbit ID.") }
            return value
        }
        switch operation {
        case "list": return WorkflowRequest(method: "GET", path: "", body: nil)
        case "describe": return WorkflowRequest(method: "GET", path: "/" + (try need("workflow", 120)).addingPercentEncoding(withAllowedCharacters: .alphanumerics)!, body: nil)
        case "draft_from_session": return WorkflowRequest(method: "POST", path: "/drafts", body: ["name": try need("name", 80)])
        case "update_draft":
            guard let changes = try json(args["changesJson"], fallback: nil) as? [Any], !changes.isEmpty else { throw failure("changesJson must be a JSON list of changes.") }
            return WorkflowRequest(method: "POST", path: "/drafts/\(try id("draftId"))/changes", body: ["expectedRevision": revision ?? 1, "changes": changes])
        case "run":
            guard let params = try json(args["paramsJson"], fallback: [String: Any]()) as? [String: Any] else { throw failure("paramsJson must be a JSON object of public values.") }
            return WorkflowRequest(method: "POST", path: "/runs/start", body: ["workflow": try need("workflow", 120), "params": params.mapValues { "\($0)" }, "timezone": timezone, "operationId": operationID])
        case "status": return WorkflowRequest(method: "GET", path: "/runs/\(try id("runId"))", body: nil)
        case "step_done": return WorkflowRequest(method: "POST", path: "/runs/\(try id("runId"))/step-done", body: ["path": try need("path"), "output": try json(args["outputJson"], fallback: NSNull()) ?? NSNull(), "operationId": operationID])
        case "answer": return WorkflowRequest(method: "POST", path: "/runs/\(try id("runId"))/answer", body: ["param": try need("param", 32), "value": String((args["value"] as? String ?? "").prefix(2000))])
        case "guide": return WorkflowRequest(method: "POST", path: "/runs/\(try id("runId"))/guide", body: ["path": try need("path"), "ref": try need("ref", 16)])
        default: return WorkflowRequest(method: "POST", path: "/runs/\(try id("runId"))/cancel", body: [:])
        }
    }

    /// What the assistant sees of a draft: never the review digest.
    static func modelView(_ value: [String: Any]) -> [String: Any] { value.filter { $0.key != "digest" } }

    static func steps(_ value: Any?) -> [[String: Any]] { (value as? [[String: Any]] ?? []).flatMap { [$0] + steps($0["steps"]) } }

    static func describeStep(_ step: [String: Any]) -> String {
        let args = step["args"] as? [String: Any] ?? [:]
        func target(_ value: Any?) -> String { (value as? [String: Any])?["name"].map { "“\($0)”" } ?? "an element" }
        func nested() -> String { (step["steps"] as? [[String: Any]] ?? []).map(describeStep).joined(separator: "; ") }
        switch step["kind"] as? String {
        case "collect": return "Orbit collects \(step["into"] ?? "") (up to \(step["max"] ?? ""))"
        case "assist": return "Orbit writes \(step["into"] ?? "")"
        case "choose": return "You choose: \(step["title"] ?? "")"
        case "ask": return "You provide \(step["param"] ?? "")"
        case "foreach": return "For each \(step["as"] ?? ""): " + nested()
        case "if": return "If \((step["when"] as? [String: Any])?["output"] ?? ""): " + nested()
        default: break
        }
        switch step["capability"] as? String {
        case "browser":
            switch step["op"] as? String {
            case "open": return "Open \(args["url"] ?? "")"
            case "find": return "Find “\(args["text"] ?? "")”"
            case "fill": return "Fill " + (args["fields"] as? [[String: Any]] ?? []).map { target($0["target"]) }.joined(separator: ", ")
            case "attach": return "Attach \(args["document"] ?? "") with \(target(args["target"]))"
            default: return "\(args["action"] as? String ?? "Use") " + (args["action"] as? String == "press" ? "\(args["key"] ?? "")" : target(args["target"]))
            }
        case "reminders": return (step["op"] as? String == "complete" ? "Complete" : step["op"] as? String == "list" ? "List" : "Create") + " reminder" + ((args["title"] as? String).map { " “\($0)”" } ?? "")
        case "cards": return "Show a \(step["op"] ?? "") card “\(args["title"] ?? "")”"
        case "device": return "On your device: open Chrome \(args["url"] as? String ?? args["query"] as? String ?? "")".trimmingCharacters(in: .whitespaces)
        case "google": return "Google \(args["service"] ?? ""): \(args["toolName"] ?? "")"
        default: return "\(step["capability"] ?? "") \(step["op"] ?? "")"
        }
    }

    /// Successful local actions become trace events (metadata only). Anything else returns nil.
    static func traceEvent(_ name: String, _ args: [String: Any], _ result: [String: Any]) -> [String: Any]? {
        let status = result["status"] as? String ?? ""
        if name == "show_task_card", status == "displayed", let kind = args["kind"] as? String, ["note", "checklist"].contains(kind) {
            return ["capability": "cards", "op": kind, "args": args.filter { ["kind", "title", "body", "items"].contains($0.key) }]
        }
        if name == "open_chrome", ["requires_tap", "opening", "opened", "ok"].contains(status), ["open", "search", "new_tab", "new_window", "navigate"].contains(args["action"] as? String ?? "") {
            return ["capability": "device", "op": "open_chrome", "args": args]
        }
        return nil
    }
}
