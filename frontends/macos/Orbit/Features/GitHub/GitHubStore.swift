import Combine
import Foundation
import FirebaseAILogic

/// The `github` Live tool. Fields match shared/config/github-tool.json `modelFields`; there is no approve or confirmation field.
struct GitHubTool {
    let model: GitHubModel
    static func load() throws -> GitHubTool { GitHubTool(model: try .bundled()) }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: model.name, description: model.description, parameters: [
            "operation": .enumeration(values: model.operations), "connectionId": .string(), "intent": .enumeration(values: model.intentNames),
            "paramsJson": .string(), "toolName": .string(), "argumentsJson": .string(), "taskId": .string(),
        ], optionalParameters: ["connectionId", "intent", "paramsJson", "toolName", "argumentsJson", "taskId"])
    }
}
private final class GitHubNetworkDelegate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) { completionHandler(nil) }
}
/// GitHub through Orbit's backend on macOS. Same behaviour as web `lib/github.ts`: polling while active, late responses dropped after sign-out
/// or an account switch, allowlist checks before any request, and approval only as a card control.
@MainActor final class GitHubStore: ObservableObject {
    @Published private(set) var status: [String: Any] = [:]
    #if DEBUG
    /// Debug renders only (`--check-stage` with ORBIT_STAGE_SAMPLE): a fixed status, no network.
    func previewStatus(_ value: [String: Any]) { status = value }
    #endif
    @Published private(set) var actions: [[String: Any]] = []
    @Published private(set) var busy = false
    @Published private(set) var error = ""
    @Published var selected = ""
    @Published private(set) var authorizationURL: URL?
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
    /// Card-free decisions for the group. A yes or no decides an ordinary change; a high-tier change takes only its typed repository name.
    private(set) lazy var groupActions = MemberActions(
        approve: { [weak self] member, via in
            guard let self, let row = self.reviews[member.id] else { throw GitHubModel.failure("This review is no longer on this device.") }
            self.receive(try await self.request("/actions/\(member.id)/approve", try GitHubModel.groupApprovalBody(row, via: via)))
        },
        reject: { [weak self] member, via in
            guard let self else { return }
            self.receive(try await self.request("/actions/\(member.id)/cancel", GitHubModel.cancelBody(via: via)))
        })
    private let network = URLSession(configuration: .ephemeral, delegate: GitHubNetworkDelegate(), delegateQueue: nil)
    var connections: [[String: Any]] { status["connections"] as? [[String: Any]] ?? [] }
    var configured: Bool { status["configured"] as? Bool == true }
    var disclosure: [String: Any]? { status["disclosure"] as? [String: Any] }
    func activate(_ account: AccountStore, cards: TaskCardStore) {
        stop(); self.account = account; self.cards = cards; owner = account.user?.id ?? ""
        watcher = Task { [weak self] in
            while !Task.isCancelled {
                guard let self else { return }; await self.refresh()
                do { try await Task.sleep(for: .seconds(4)) } catch { return }
            }
        }
    }
    func stop() { generation += 1; watcher?.cancel(); watcher = nil; watched = []; reviews = [:]; authorizationURL = nil }
    private func current(_ stamp: Int) throws {
        guard stamp == generation, !owner.isEmpty, account?.user?.id == owner, account?.user?.emailVerified == true else { throw GitHubModel.failure("The Orbit account changed. Open the task again after signing in.") }
        try Task.checkCancellation()
    }
    private func request(_ path: String, _ body: [String: Any]? = nil, retry: Bool = true) async throws -> [String: Any] {
        let stamp = generation; try current(stamp)
        guard let account, let config = Bundle.main.url(forResource: "Service", withExtension: "json"),
              let urls = try JSONSerialization.jsonObject(with: Data(contentsOf: config)) as? [String: String], let base = urls[Platform.serviceKey], let url = URL(string: base + "/github" + path) else { throw GitHubModel.failure("The Orbit service address is missing.") }
        let token = try await account.validIDToken(forceRefresh: !retry); try current(stamp)
        var request = URLRequest(url: url); request.timeoutInterval = 25; request.cachePolicy = .reloadIgnoringLocalCacheData
        request.httpMethod = body == nil ? "GET" : "POST"; request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let body { request.httpBody = try JSONSerialization.data(withJSONObject: body); request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        let (data, response) = try await network.data(for: request); try current(stamp)
        guard let http = response as? HTTPURLResponse, let value = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw GitHubModel.failure("Orbit returned an unreadable GitHub task status.") }
        let detail = value["detail"] as? [String: Any]
        if http.statusCode == 401, retry, detail?["code"] == nil { return try await self.request(path, body, retry: false) }
        guard (200..<300).contains(http.statusCode) else { throw GitHubModel.failure(detail?["message"] as? String ?? "This GitHub task could not be completed. Refresh its status before trying again.", code: detail?["code"] as? String) }
        return value
    }
    func select(_ id: String) { if connections.contains(where: { $0["id"] as? String == id }) { selected = id } }
    /// Status and the pending reviews; `show` puts the accounts card on screen. Reviews are visible on every signed-in device.
    func refresh(show: Bool = false) async {
        if show { cards?.recordGitHub(["connections": connections], explicit: true) }
        if refreshing { return }
        refreshing = true; let stamp = generation
        defer { refreshing = false }
        do {
            let result = try await request(show ? "/status?installations=true" : "/status"); try current(stamp); status = show ? result : GitHubModel.carryInstallations(status, result); error = ""
            let live = connections.filter { $0["status"] as? String == "connected" }
            if !live.contains(where: { $0["id"] as? String == selected }) { selected = live.count == 1 ? live[0]["id"] as? String ?? "" : "" }
            guard configured else { return }
            let pending = try await request("/actions"); try current(stamp)
            var rows: [String: [String: Any]] = [:]
            for row in pending["actions"] as? [[String: Any]] ?? [] { if let id = row["id"] as? String { rows[id] = row } }
            for id in watched where rows[id] == nil {
                do { rows[id] = try await request("/actions/" + id)["action"] as? [String: Any] } catch { watched.remove(id) }
            }
            try current(stamp)
            actions = Array(rows.values)
            for row in rows.values { receive(["action": row], explicit: false) }
        } catch { if show, stamp == generation { self.error = error.orbitMessage } }
    }
    private func receive(_ result: [String: Any], explicit: Bool = true) {
        if let row = result["action"] as? [String: Any], let id = row["id"] as? String {
            if row["status"] as? String == "executing" || (row["status"] as? String == "pending" && reviews[id] != nil) { watched.insert(id) } else { watched.remove(id) }
            if row["readOnly"] as? Bool != true { if reviews[id] != nil { reviews[id] = row }; group?.settle(.github, id, status: row["status"] as? String ?? ""); group?.outcomes.update(.github, id, status: row["status"] as? String ?? "", summary: GitHubModel.groupMember(row).summary, message: (row["result"] as? [String: Any])?["message"] as? String) }
        }
        cards?.recordGitHub(result, explicit: explicit)
    }
    /// The model's `github` tool. Unknown fields, operations and intents never reach the network.
    func tool(_ args: [String: Any]) async -> [String: Any] {
        do {
            let model = try GitHubModel.bundled()
            let request = try model.checkModelArgs(args)
            var value = try await self.request("/tool", GitHubModel.toolBody(request, selected: selected, operationId: UUID().uuidString.lowercased()))
            if value["connections"] != nil { status = value; value["selectedConnectionId"] = selected }
            receive(value)
            if let action = value["action"] as? [String: Any], action["readOnly"] as? Bool != true, action["status"] as? String == "pending", let id = action["id"] as? String { reviews[id] = action; watched.insert(id); group?.outcomes.track(.github, id); group?.add(GitHubModel.groupMember(action)) }
            return GitHubModel.modelResult(value)
        } catch { return GitHubModel.errorResult(error) }
    }
    private func perform(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }; busy = true; error = ""; let stamp = generation
        Task {
            defer { if stamp == generation { busy = false } }
            do { try current(stamp); try await operation() } catch { if stamp == generation { self.error = error.orbitMessage } }
        }
    }
    // ----- card controls (never model tools) -----
    func acceptDisclosure() { guard let version = disclosure?["version"] as? String else { return }; perform { self.status = try await self.request("/disclosure", ["version": version]) } }
    /// Keeps the authorization link only when it is GitHub's own authorization page (the card's Continue button opens it); otherwise shows an error.
    func connect(connectionId: String? = nil, label: String? = nil, readOnly: Bool? = nil) {
        perform {
            self.authorizationURL = nil
            var body: [String: Any] = [:]
            if let connectionId { body["connectionId"] = connectionId }; if let label { body["label"] = label }; if let readOnly { body["readOnly"] = readOnly }
            let result = try await self.request("/connect", body)
            guard let url = GitHubModel.safeAuthorizationURL(result["authorizationUrl"]) else { throw GitHubModel.failure("GitHub returned an unsupported authorization link.") }
            self.authorizationURL = url
        }
    }
    func disconnect(_ id: String) { perform { _ = try await self.request("/connections/\(id)/disconnect", [:]); await self.refresh(show: true) } }
    func rename(_ id: String, label: String) { perform { self.status = try await self.request("/connections/\(id)/label", ["label": label]) } }
    func setReadOnly(_ id: String, _ readOnly: Bool) { perform { self.status = try await self.request("/connections/\(id)/read-only", ["readOnly": readOnly]) } }
    /// Approve sends the digest the card displayed and, for high-tier actions, what the user typed.
    func approve(_ row: [String: Any], typed: String? = nil) {
        guard let id = row["id"] as? String else { return }
        perform { self.receive(try await self.request("/actions/\(id)/approve", GitHubModel.approvalBody(row, typed: typed, via: "card"))) }
    }
    func cancel(_ row: [String: Any]) { guard let id = row["id"] as? String else { return }; perform { self.receive(try await self.request("/actions/\(id)/cancel", GitHubModel.cancelBody(via: "card"))) } }
    func check(_ row: [String: Any]) { guard let id = row["id"] as? String else { return }; perform { self.receive(try await self.request("/actions/\(id)/check", [:])) } }
}
