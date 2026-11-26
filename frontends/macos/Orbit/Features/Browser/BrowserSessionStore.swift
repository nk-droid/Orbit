import Combine
import Foundation
import FirebaseAILogic

struct BrowseTool {
    let model: BrowserSessionModel
    static func load() throws -> BrowseTool { BrowseTool(model: try .bundled()) }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: model.name, description: model.description, parameters: [
            "operation": .enumeration(values: model.operations), "url": .string(), "ref": .string(), "element": .string(),
            "text": .string(), "submit": .boolean(), "values": .array(items: .string()), "key": .string(),
            "tabAction": .enumeration(values: ["list", "select", "close"]), "index": .integer(), "seconds": .double(),
            "direction": .enumeration(values: model.scrollDirections), "accept": .boolean(),
        ], optionalParameters: ["url", "ref", "element", "text", "submit", "values", "key", "tabAction", "index", "seconds", "direction", "accept"])
    }
}

private final class BrowserNetworkDelegate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) { completionHandler(nil) }
}

/// Client for /api/browser. Model calls prepare and read; approvals exist only on the card.
@MainActor final class BrowserSessionStore: ObservableObject {
    @Published private(set) var state: [String: Any] = ["status": "none"]
    @Published private(set) var busy = false
    @Published private(set) var error = ""
    let model: BrowserSessionModel?
    private weak var account: AccountStore?
    private weak var cards: TaskCardStore?
    private var owner = ""
    private var generation = 0
    private var watcher: Task<Void, Never>?
    private var refreshing = false
    private let network = URLSession(configuration: .ephemeral, delegate: BrowserNetworkDelegate(), delegateQueue: nil)
    /// The shared approval group, set by the app. Actions, workflow batches and screenshot access the assistant asked about take a spoken or typed yes or no.
    var group: ApprovalGroup?
    /// Reviews the assistant was told about, by member ID (action rows, workflow batches), so a spoken answer sends the digest the card shows.
    private var reviews: [String: [String: Any]] = [:]
    private(set) lazy var groupActions = MemberActions(
        approve: { [weak self] member, via in try await self?.decide(member, allow: true, via: via) },
        reject: { [weak self] member, via in try await self?.decide(member, allow: false, via: via) })
    private func decide(_ member: GroupMember, allow: Bool, via: String) async throws {
        if member.id.hasPrefix("screenshots:") { _ = try await request("/sessions/\(member.id.dropFirst("screenshots:".count))/screenshots", BrowserSessionModel.screenshotBody(allow: allow, via: via)) }
        else if member.id.hasPrefix("batch:") {
            let id = String(member.id.dropFirst("batch:".count))
            guard let batch = reviews[member.id] else { throw BrowserSessionModel.failure("This review is no longer on this device.") }
            _ = try await request("/batches/\(id)/\(allow ? "approve" : "reject")", allow ? BrowserSessionModel.approvalBody(batch, via: via) : BrowserSessionModel.rejectBody(via: via))
        } else {
            let row = BrowserSessionModel.pending(state).first { $0["id"] as? String == member.id } ?? reviews[member.id]
            guard let row else { throw BrowserSessionModel.failure("This review is no longer on this device.") }
            _ = try await request("/actions/\(member.id)/\(allow ? "approve" : "reject")", allow ? BrowserSessionModel.approvalBody(row, via: via) : BrowserSessionModel.rejectBody(via: via))
        }
        await refresh(show: true)
    }
    /// A workflow run's batch of actions the user is asked to approve as one.
    func ask(batch: [String: Any], actions: [[String: Any]]) -> GroupMember {
        let member = Confirm.browserBatch(batch, actions: actions)
        reviews[member.id] = batch; group?.add(member); return member
    }
    /// A workflow run's single action waiting for approval.
    func ask(action: [String: Any]) -> GroupMember {
        let member = Confirm.browserAction(action, summary: BrowserSessionModel.describe(action))
        reviews[member.id] = action; group?.add(member); return member
    }
    /// The run no longer waits for this batch.
    func settleBatch(_ id: String) { group?.settle(.browser, "batch:" + id, status: "done") }
    var session: [String: Any]? { BrowserSessionModel.session(state) }

    init() { model = try? .bundled() }

    func activate(_ account: AccountStore, cards: TaskCardStore) {
        stop(); self.account = account; self.cards = cards; owner = account.user?.id ?? ""
        watcher = Task { [weak self] in
            var tick = 0
            await self?.refresh()
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(2)) } catch { return }
                guard let self else { return }
                tick += 1
                let open = BrowserSessionModel.activeStatuses.contains(self.session?["status"] as? String ?? "")
                if open && (BrowserSessionModel.needsFastPolling(self.state) || tick % 5 == 0) { await self.refresh() }
            }
        }
    }
    func stop() { generation += 1; watcher?.cancel(); watcher = nil; state = ["status": "none"] }
    private func current(_ stamp: Int) throws {
        guard stamp == generation, !owner.isEmpty, account?.user?.id == owner, account?.user?.emailVerified == true else { throw BrowserSessionModel.failure("The Orbit account changed. Start the browser again after signing in.") }
        try Task.checkCancellation()
    }
    private func request(_ path: String, _ body: [String: Any]? = nil, retry: Bool = true) async throws -> [String: Any] {
        let stamp = generation; try current(stamp)
        guard let account, let config = Bundle.main.url(forResource: "Service", withExtension: "json"),
              let urls = try JSONSerialization.jsonObject(with: Data(contentsOf: config)) as? [String: String], let base = urls[Platform.serviceKey], let url = URL(string: base + "/browser" + path) else { throw BrowserSessionModel.failure("The Orbit service address is missing.") }
        let token = try await account.validIDToken(forceRefresh: !retry); try current(stamp)
        var request = URLRequest(url: url); request.timeoutInterval = 60; request.cachePolicy = .reloadIgnoringLocalCacheData
        request.httpMethod = body == nil ? "GET" : "POST"; request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let body { request.httpBody = try JSONSerialization.data(withJSONObject: body); request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        let (data, response) = try await network.data(for: request); try current(stamp)
        guard let http = response as? HTTPURLResponse, let value = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw BrowserSessionModel.failure("Orbit returned an unreadable browser status.") }
        if http.statusCode == 401, retry { return try await self.request(path, body, retry: false) }
        guard (200..<300).contains(http.statusCode) else { throw BrowserSessionModel.failure((value["detail"] as? [String: Any])?["message"] as? String ?? value["detail"] as? String ?? "The Orbit browser request failed. Check the card before retrying.") }
        return value
    }
    func refresh(show: Bool = false) async {
        guard !refreshing else { return }
        refreshing = true; let stamp = generation
        defer { refreshing = false }
        do {
            let value = try await request("/sessions/current"); try current(stamp); state = value; error = ""
            settleGroup()
            let status = !BrowserSessionModel.pending(value).isEmpty ? "pending" : session?["status"] as? String ?? "closed"
            cards?.recordBrowserSession(title: session?["title"] as? String ?? "", status: status, explicit: show)
        } catch { if show, stamp == generation { self.error = error.orbitMessage } }
    }
    /// Members the user decided on the card, in another way or on another device, are settled when the state is read.
    private func settleGroup() {
        guard let group else { return }
        let waiting = Set(BrowserSessionModel.pending(state).compactMap { $0["id"] as? String })
        let asking = session?["screenshotRequested"] as? Bool == true && session?["modelScreenshots"] as? Bool != true
        for member in group.pendingMembers(.browser) {
            if member.id.hasPrefix("screenshots:") { if !asking { group.settle(.browser, member.id, status: "done") } }
            else if member.id.hasPrefix("batch:") { continue } // settled by the workflow run
            else if !waiting.contains(member.id) { group.settle(.browser, member.id, status: "done") }
        }
    }
    func tool(_ args: [String: Any]) async -> [String: Any] {
        do {
            guard let model else { throw BrowserSessionModel.failure("The Orbit browser settings are missing. Rebuild Orbit.") }
            var result = try await request("/tool", model.requestBody(args, operationID: UUID().uuidString.lowercased()))
            await refresh(show: true)
            // An action (or page dialog) waiting for approval, or screenshot access the user hasn't allowed: the assistant asks one question.
            if let action = result["action"] as? [String: Any], action["status"] as? String == "pending_approval", let id = action["id"] as? String {
                let member = Confirm.browserAction(action, summary: BrowserSessionModel.describe(action))
                reviews[id] = action; group?.add(member); Confirm.decorate(&result, prompt: result["approvalPrompt"] as? String, fallback: member)
            } else if result["status"] as? String == "permission_required", let sessionId = session?["id"] as? String {
                let member = Confirm.browserScreenshots(["id": sessionId])
                group?.add(member); Confirm.decorate(&result, prompt: result["approvalPrompt"] as? String ?? ConfirmationRules.shared.prompt("browserScreenshots"), fallback: member); result["reviewId"] = member.id
            }
            return result
        } catch { return ["status": "error", "error": error.orbitMessage] }
    }
    private func perform(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }; busy = true; error = ""; let stamp = generation
        Task {
            defer { if stamp == generation { busy = false } }
            do { try current(stamp); try await operation(); await refresh(show: true) } catch { if stamp == generation { self.error = error.orbitMessage } }
        }
    }
    func approve(_ action: [String: Any]) {
        guard let id = action["id"] as? String, action["digest"] is String else { return }
        perform { _ = try await self.request("/actions/\(id)/approve", BrowserSessionModel.approvalBody(action, via: "card")) }
    }
    func reject(_ action: [String: Any]) { guard let id = action["id"] as? String else { return }; perform { _ = try await self.request("/actions/\(id)/reject", BrowserSessionModel.rejectBody(via: "card")) } }
    func grant(_ origin: String) { guard let id = session?["id"] as? String else { return }; perform { _ = try await self.request("/sessions/\(id)/grants", ["origin": origin]) } }
    /// Card-only consent for showing this session's screenshots to the model.
    func allowScreenshots(_ allow: Bool) { guard let id = session?["id"] as? String else { return }; perform { _ = try await self.request("/sessions/\(id)/screenshots", BrowserSessionModel.screenshotBody(allow: allow, via: "card")) } }
    func close() { guard let id = session?["id"] as? String else { return }; perform { _ = try await self.request("/sessions/\(id)/close", [:]) } }
    /// Best effort before sign-out; the server's idle timeout covers failures.
    func closeForSignOut() async { if let id = session?["id"] as? String { _ = try? await request("/sessions/\(id)/close", [:]) } }
}
