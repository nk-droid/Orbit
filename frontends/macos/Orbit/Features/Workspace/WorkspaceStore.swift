import Combine
import Foundation
import FirebaseAILogic

struct WorkspaceTool: Decodable {
    let name: String; let description: String; let instruction: String
    static func load() throws -> Self {
        guard let url = Bundle.main.url(forResource: "WorkspaceTool", withExtension: "json") else { throw VoiceSession.SetupError.message("Google tools are missing. Rebuild Orbit.") }
        return try JSONDecoder().decode(Self.self, from: Data(contentsOf: url))
    }
    var intentNames: [String] { ((try? GoogleModel.bundled())?.intentNames) ?? [] }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: name, description: description, parameters: [
            "operation": .enumeration(values: ["status", "connections", "tools", "call", "task", "intent"]),
            "service": .enumeration(values: ["gmail", "chat", "calendar", "docs", "sheets", "drive"]),
            "connectionId": .string(), "toolName": .string(), "argumentsJson": .string(), "taskId": .string(),
            "intent": .enumeration(values: intentNames), "paramsJson": .string(),
        ], optionalParameters: ["service", "connectionId", "toolName", "argumentsJson", "taskId", "intent", "paramsJson"])
    }
}
let googleServiceLabels = ["gmail": "Gmail", "chat": "Google Chat", "calendar": "Google Calendar", "docs": "Google Docs", "sheets": "Google Sheets", "drive": "Google Drive"]
func workspaceJSON(_ value: Any) -> String {
    guard let data = try? JSONSerialization.data(withJSONObject: value, options: [.prettyPrinted, .sortedKeys, .fragmentsAllowed]), let text = String(data: data, encoding: .utf8) else { return "" }
    return text
}
func safeGoogleURL(_ raw: String, authorization: Bool = false) -> URL? {
    guard let url = URL(string: raw), url.scheme == "https", url.port == nil || url.port == 443, url.user == nil, url.password == nil,
          (authorization ? ["accounts.google.com"] : ["accounts.google.com", "myaccount.google.com", "workspace.google.com", "console.cloud.google.com"]).contains(url.host ?? "") else { return nil }
    return url
}
private final class WorkspaceNetworkDelegate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) { completionHandler(nil) }
}
@MainActor final class WorkspaceStore: ObservableObject {
    @Published private(set) var status: [String: Any] = [:]
    #if DEBUG
    /// Debug renders only (`--check-stage` with ORBIT_STAGE_SAMPLE): a fixed status, no network.
    func previewStatus(_ value: [String: Any]) { status = value }
    #endif
    @Published private(set) var busy = false
    @Published private(set) var error = ""
    @Published var selected = ""
    @Published private(set) var authorizationURL: URL?
    @Published private(set) var authorizationServices: [String] = []
    private weak var account: AccountStore?
    private weak var cards: TaskCardStore?
    private var owner = ""
    private var generation = 0
    private var watcher: Task<Void, Never>?
    private var watched: Set<String> = []
    private var refreshing = false
    /// Reviews this store returned to the model, by ID, so a group decision sends the digest the card shows.
    private var reviews: [String: [String: Any]] = [:]
    /// The shared approval group (spec: parallel-tools §4.5), set by the app.
    var group: ApprovalGroup?
    /// Card-free decisions for the group: a spoken or typed yes or no for every Google write, a Gmail send only when it was asked on its own, and a
    /// Google confirmation question without fields. Each decision carries how the user said it.
    private(set) lazy var groupActions = MemberActions(
        approve: { [weak self] member, via in
            guard let self, let row = self.reviews[member.id] else { throw NSError(domain: "OrbitWorkspace", code: 1, userInfo: [NSLocalizedDescriptionKey: "This review is no longer on this device."]) }
            if row["status"] as? String == "confirmation_required" { self.receive(try await self.request("/workspace/actions/\(member.id)/confirm", try self.confirmBody(row, choice: "accept", content: [:], via: via))); return }
            if row["tool"] as? String == "gmail.send", via == "card" { throw self.failure("Approve this change on its own card.") }
            self.receive(try await self.request("/workspace/actions/\(member.id)/approve", GoogleModel.approvalBody(row, via: via)))
        },
        reject: { [weak self] member, via in
            guard let self else { return }
            if let row = self.reviews[member.id], row["status"] as? String == "confirmation_required" { self.receive(try await self.request("/workspace/actions/\(member.id)/confirm", try self.confirmBody(row, choice: "decline", content: [:], via: via))); return }
            self.receive(try await self.request("/workspace/actions/\(member.id)/cancel", Confirm.withVia([:], via)))
        })
    private func confirmBody(_ row: [String: Any], choice: String, content: [String: Any], via: String) throws -> [String: Any] {
        guard let challenge = (row["confirmation"] as? [String: Any])?["challengeId"] as? String else { throw failure("This Google confirmation is no longer waiting.") }
        return Confirm.withVia(["challengeId": challenge, "choice": choice, "content": content], via)
    }
    private let network = URLSession(configuration: .ephemeral, delegate: WorkspaceNetworkDelegate(), delegateQueue: nil)
    var connections: [[String: Any]] { status["connections"] as? [[String: Any]] ?? [] }
    var configured: Bool { status["configured"] as? Bool == true }
    func activate(_ account: AccountStore, cards: TaskCardStore) {
        stop(); Self.active = self; self.account = account; self.cards = cards; owner = account.user?.id ?? ""
        watcher = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }; await self.refresh()
                do { try await Task.sleep(for: .seconds(4)) } catch { return }
            }
        }
    }
    /// Starts a preview for a Drive file or Gmail attachment. Only a user tap or a Drive `file` view calls this; there is no model tool.
    func previewFile(_ body: [String: Any]) async throws -> GoogleModel.FilePreview {
        let value = try await request("/files/preview", body)
        guard let preview = GoogleModel.filePreview(value["preview"]) else { throw failure("Orbit couldn't preview this file.") }
        return preview
    }
    enum PreviewContent { case bytes(Data, contentType: String), doc([String: Any]) }
    /// The preview's content with the same ID token. Kept in memory for rendering only.
    func previewContent(_ previewId: String) async throws -> PreviewContent {
        guard !previewId.isEmpty, previewId.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "-" || $0 == "_" }) else { throw failure("Orbit couldn't preview this file.") }
        var (data, http, _) = try await send("/files/preview/" + previewId, nil, retry: true)
        if http.statusCode == 401 { (data, http, _) = try await send("/files/preview/" + previewId, nil, retry: false) }
        let type = (http.value(forHTTPHeaderField: "Content-Type") ?? "").split(separator: ";").first.map { $0.trimmingCharacters(in: .whitespaces).lowercased() } ?? ""
        guard (200..<300).contains(http.statusCode) else { throw failure(GoogleModel.previewError(status: http.statusCode, body: try? JSONSerialization.jsonObject(with: data))) }
        if type == "application/json" {
            guard let value = try JSONSerialization.jsonObject(with: data) as? [String: Any], value["kind"] as? String == "doc" else { throw failure("Orbit couldn't preview this file.") }
            return .doc(value)
        }
        return .bytes(data, contentType: type)
    }
    func stop() { if Self.active === self { Self.active = nil }; generation += 1; watcher?.cancel(); watcher = nil; watched = []; reviews = [:]; authorizationURL = nil }
    private func current(_ stamp: Int) throws {
        guard stamp == generation, !owner.isEmpty, account?.user?.id == owner, account?.user?.emailVerified == true else { throw failure("The Orbit account changed. Open the task again after signing in.") }
        try Task.checkCancellation()
    }
    private func failure(_ message: String) -> NSError { NSError(domain: "OrbitWorkspace", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }
    /// The store the signed-in session uses; file previews on cards reach the backend through it.
    static weak var active: WorkspaceStore?
    private func send(_ path: String, _ body: [String: Any]?, retry: Bool) async throws -> (Data, HTTPURLResponse, Int) {
        let stamp = generation; try current(stamp)
        guard let account, let config = Bundle.main.url(forResource: "Service", withExtension: "json"),
              let urls = try JSONSerialization.jsonObject(with: Data(contentsOf: config)) as? [String: String], let base = urls[Platform.serviceKey], let url = URL(string: base + path) else { throw failure("The Orbit service address is missing.") }
        let token = try await account.validIDToken(forceRefresh: !retry); try current(stamp)
        var request = URLRequest(url: url); request.timeoutInterval = 25; request.cachePolicy = .reloadIgnoringLocalCacheData
        request.httpMethod = body == nil ? "GET" : "POST"; request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let body { request.httpBody = try JSONSerialization.data(withJSONObject: body); request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        let (data, response) = try await network.data(for: request); try current(stamp)
        guard let http = response as? HTTPURLResponse else { throw failure("Orbit returned an unreadable response.") }
        return (data, http, stamp)
    }
    private func request(_ path: String, _ body: [String: Any]? = nil, retry: Bool = true) async throws -> [String: Any] {
        let (data, http, _) = try await send(path, body, retry: retry)
        guard let value = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw failure("Orbit returned an unreadable Google task status.") }
        let detail = value["detail"] as? [String: Any]
        if http.statusCode == 401, retry, detail?["code"] == nil { return try await self.request(path, body, retry: false) }
        guard (200..<300).contains(http.statusCode) else { throw failure(detail?["message"] as? String ?? value["detail"] as? String ?? "This Google task could not be completed. Refresh its status before trying again.") }
        return value
    }
    func refresh(show: Bool = false, reportErrors: Bool = false) async {
        if show { cards?.recordWorkspace(status.isEmpty ? ["connections": []] : status, explicit: true) }
        if refreshing { if show, !status.isEmpty { cards?.recordWorkspace(status, explicit: true) }; return }
        refreshing = true; let stamp = generation
        defer { refreshing = false }
        do {
            let result = try await request("/workspace/status"); try current(stamp); status = result; error = ""
            if !connections.contains(where: { $0["id"] as? String == selected }) { selected = connections.count == 1 ? connections.first?["id"] as? String ?? "" : "" }
            if show { cards?.recordWorkspace(result, explicit: true) }
            guard configured else { return }
            let tasks = try await request("/workspace/actions"); var rows: [String: [String: Any]] = [:]
            for row in tasks["actions"] as? [[String: Any]] ?? [] { if let id = row["id"] as? String { rows[id] = row } }
            for id in watched where rows[id] == nil {
                do { rows[id] = try await request("/workspace/actions/" + id)["action"] as? [String: Any] } catch { watched.remove(id) }
            }
            try current(stamp)
            for row in rows.values { receive(["action": row], explicit: show) }
        } catch { if (show || reportErrors), stamp == generation { self.error = error.orbitMessage } }
    }
    private func receive(_ result: [String: Any], explicit: Bool = true) {
        if let row = result["action"] as? [String: Any], let id = row["id"] as? String {
            if ["executing", "confirmation_required", "sending_scheduled", "sending"].contains(row["status"] as? String ?? "") || (row["status"] as? String == "pending" && reviews[id] != nil) { watched.insert(id) } else { watched.remove(id) }
            if row["readOnly"] as? Bool != true { if reviews[id] != nil { reviews[id] = row }; if row["status"] as? String != "confirmation_required" { group?.settle(.google, id, status: row["status"] as? String ?? ""); group?.outcomes.update(.google, id, status: row["status"] as? String ?? "", summary: Confirm.google(row).summary, message: (row["result"] as? [String: Any])?["message"] as? String) } } // a Google question is its own member, asked by the assistant
        }
        cards?.recordWorkspace(result, explicit: explicit)
        if explicit, let card = result["card"] as? [String: Any], let kind = card["kind"] as? String {
            switch kind {
            case "mail_list": cards?.recordGoogle(kind: kind, title: "Mail · \(result["account"] as? String ?? "Gmail")", data: card)
            case "mail_thread": cards?.recordGoogle(kind: kind, title: ((card["messages"] as? [[String: Any]])?.first?["subject"] as? String) ?? "Email", data: card)
            case "chat_messages": cards?.recordGoogle(kind: kind, title: "Chat messages", data: card)
            default: break
            }
        }
    }
    func tool(_ args: [String: Any]) async -> [String: Any] {
        do {
            try GoogleModel.bundled().checkWorkspaceArgs(args)
            let operation = args["operation"] as? String ?? ""
            var arguments: [String: Any] = [:]
            if let raw = args["argumentsJson"] {
                guard let text = raw as? String, text.utf8.count <= 64000, let data = text.data(using: .utf8), let value = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw failure("Use a JSON object matching the discovered Google tool schema.") }; arguments = value
            }
            var body: [String: Any] = ["operation": operation, "arguments": arguments, "operationId": UUID().uuidString.lowercased()]
            for key in ["service", "connectionId", "toolName", "taskId"] { if let value = args[key] { body[key] = value } }
            if body["connectionId"] == nil, !selected.isEmpty { body["connectionId"] = selected }
            if operation == "intent" {
                body["intent"] = args["intent"]
                var params = (args["paramsJson"] as? String).flatMap { $0.data(using: .utf8) }.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } ?? [:]
                if let id = body["connectionId"], params["connectionId"] == nil { params["connectionId"] = id }
                body["params"] = params
            }
            var result = try await request("/workspace/tool", body)
            if result["connections"] != nil { status = result; result["selectedConnectionId"] = selected }
            var asked: GroupMember?
            if let action = result["action"] as? [String: Any], action["readOnly"] as? Bool != true, let id = action["id"] as? String {
                // A pending write, or a Google confirmation question the user can answer with a yes or no.
                let member = Confirm.google(action)
                if action["status"] as? String == "pending" || (action["status"] as? String == "confirmation_required" && member.voice) { reviews[id] = action; if action["status"] as? String == "pending" { watched.insert(id); group?.outcomes.track(.google, id) }; group?.add(member); asked = member }
            }
            receive(result)
            var output = GoogleModel.withoutView(result)
            if let asked, let action = result["action"] as? [String: Any] { Confirm.decorate(&output, prompt: (action["preview"] as? [String: Any])?["approvalPrompt"] as? String ?? action["approvalPrompt"] as? String, fallback: asked) }
            return output
        } catch { return ["status": "error", "error": error.orbitMessage] }
    }
    func perform(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }; busy = true; error = ""; let stamp = generation
        Task {
            defer { if stamp == generation { busy = false } }
            do { try current(stamp); try await operation() } catch { if stamp == generation { self.error = error.orbitMessage } }
        }
    }
    func connect(_ services: [String], id: String? = nil) {
        guard !busy else { return }
        perform { try await self.prepareConnection(services, id: id) }
    }
    private func prepareConnection(_ services: [String], id: String? = nil) async throws {
        authorizationURL = nil; authorizationServices = services
        var body: [String: Any] = ["services": services]; if let id { body["connectionId"] = id }
        let result = try await request("/google/connect", body)
        guard let raw = result["authorizationUrl"] as? String, let url = safeGoogleURL(raw, authorization: true) else { throw failure("Google returned an unsupported authorization link.") }
        authorizationURL = url
    }
    func connectForSetup(_ services: [String]) async -> [String: Any] {
        guard !busy else { return ["status": "busy", "message": "A Google account operation is already running. Wait for its result."] }
        busy = true; error = ""; let stamp = generation
        defer { if stamp == generation { busy = false } }
        do {
            try current(stamp); try await prepareConnection(services)
            return ["status": "awaiting_google_consent", "consentGranted": false, "message": "The Google connection is ready. Use Continue with Google, choose your account, grant access, then return here. Orbit checks the actual connection status."]
        } catch {
            if stamp == generation { self.error = error.orbitMessage }
            return ["status": "error", "error": error.orbitMessage]
        }
    }
    func acceptDisclosure() { guard let version = (status["disclosure"] as? [String: Any])?["version"] as? String else { return }; perform { self.status = try await self.request("/google/disclosure", ["version": version]) } }
    func checkSend(_ row: [String: Any]) { guard let id = row["id"] as? String else { return }; perform { self.receive(try await self.request("/workspace/actions/\(id)/check", [:])) } }
    func disconnect(_ id: String) { perform { _ = try await self.request("/google/connections/\(id)/disconnect", [:]); await self.refresh(show: true) } }
    func rename(_ id: String, label: String) { perform { _ = try await self.request("/google/connections/\(id)/label", ["label": label]); await self.refresh(show: true) } }
    /// A card action, never a model tool: prepare a new review with the rewritten text (new operation ID and digest), then cancel the old one.
    func rewrite(_ row: [String: Any], text: String) async throws {
        guard let target = GoogleModel.rewriteTarget(row), row["status"] as? String == "pending", let id = row["id"] as? String else { throw failure("Only a draft that is still waiting for review can be rewritten.") }
        let stamp = generation; try current(stamp)
        var params = target.params(text); if let connection = row["connectionId"] as? String { params["connectionId"] = connection }
        let result = try await request("/workspace/tool", ["operation": "intent", "intent": target.intent, "operationId": UUID().uuidString.lowercased(), "params": params])
        receive(result)
        if let fresh = (result["action"] as? [String: Any])?["id"] as? String, fresh != id { receive(try await request("/workspace/actions/\(id)/cancel", [:])) }
    }
    /// The card's Approve and Cancel buttons (`via` is `card`).
    func action(_ row: [String: Any], _ operation: String) {
        guard let id = row["id"] as? String, row["digest"] is String, ["approve", "cancel"].contains(operation) else { return }
        perform { self.receive(try await self.request("/workspace/actions/\(id)/\(operation)", operation == "approve" ? GoogleModel.approvalBody(row, via: "card") : Confirm.withVia([:], "card"))) }
    }
    func confirm(_ row: [String: Any], choice: String, content: [String: Any] = [:]) {
        guard let id = row["id"] as? String else { return }
        perform { self.receive(try await self.request("/workspace/actions/\(id)/confirm", try self.confirmBody(row, choice: choice, content: content, via: "card"))) }
    }
}
