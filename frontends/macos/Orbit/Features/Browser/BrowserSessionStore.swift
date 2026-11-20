import AppKit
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
              let urls = try JSONSerialization.jsonObject(with: Data(contentsOf: config)) as? [String: String], let base = urls["macos"], let url = URL(string: base + "/browser" + path) else { throw BrowserSessionModel.failure("The Orbit service address is missing.") }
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
            let status = !BrowserSessionModel.pending(value).isEmpty ? "pending" : session?["status"] as? String ?? "closed"
            cards?.recordBrowserSession(title: session?["title"] as? String ?? "", status: status, explicit: show)
        } catch { if show, stamp == generation { self.error = error.localizedDescription } }
    }
    func tool(_ args: [String: Any]) async -> [String: Any] {
        do {
            guard let model else { throw BrowserSessionModel.failure("The Orbit browser settings are missing. Rebuild Orbit.") }
            let result = try await request("/tool", model.requestBody(args, operationID: UUID().uuidString.lowercased()))
            await refresh(show: true)
            return result
        } catch { return ["status": "error", "error": error.localizedDescription] }
    }
    private func perform(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }; busy = true; error = ""; let stamp = generation
        Task {
            defer { if stamp == generation { busy = false } }
            do { try current(stamp); try await operation(); await refresh(show: true) } catch { if stamp == generation { self.error = error.localizedDescription } }
        }
    }
    func approve(_ action: [String: Any]) {
        guard let id = action["id"] as? String, let digest = action["digest"] as? String else { return }
        perform { _ = try await self.request("/actions/\(id)/approve", ["digest": digest]) }
    }
    func reject(_ action: [String: Any]) { guard let id = action["id"] as? String else { return }; perform { _ = try await self.request("/actions/\(id)/reject", [:]) } }
    func grant(_ origin: String) { guard let id = session?["id"] as? String else { return }; perform { _ = try await self.request("/sessions/\(id)/grants", ["origin": origin]) } }
    /// Card-only consent for showing this session's screenshots to the model.
    func allowScreenshots(_ allow: Bool) { guard let id = session?["id"] as? String else { return }; perform { _ = try await self.request("/sessions/\(id)/screenshots", ["allow": allow]) } }
    func close() { guard let id = session?["id"] as? String else { return }; perform { _ = try await self.request("/sessions/\(id)/close", [:]) } }
    /// Best effort before sign-out; the server's idle timeout covers failures.
    func closeForSignOut() async { if let id = session?["id"] as? String { _ = try? await request("/sessions/\(id)/close", [:]) } }
}
