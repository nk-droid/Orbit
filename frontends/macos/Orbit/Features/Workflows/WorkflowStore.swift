import Combine
import Foundation
import FirebaseAILogic

struct WorkflowTool {
    let model: WorkflowModel
    static func load() throws -> WorkflowTool { WorkflowTool(model: try .bundled()) }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: model.name, description: model.description, parameters: [
            "operation": .enumeration(values: WorkflowModel.operations), "workflow": .string(), "name": .string(), "draftId": .string(), "changesJson": .string(),
            "paramsJson": .string(), "runId": .string(), "path": .string(), "outputJson": .string(), "param": .string(), "value": .string(), "ref": .string(),
        ], optionalParameters: Array(WorkflowModel.modelFields.dropFirst()))
    }
}

private final class WorkflowNetworkDelegate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) { completionHandler(nil) }
}

private struct WorkflowFailure: LocalizedError, @unchecked Sendable { let message: String; let detail: [String: Any]?; var errorDescription: String? { message } }

/// Client for /api/workflows. The assistant drafts and runs; saving, approving, choosing and private values exist only on the cards.
@MainActor final class WorkflowStore: ObservableObject {
    @Published private(set) var workflows: [[String: Any]] = []
    @Published private(set) var drafts: [String: [String: Any]] = [:]
    @Published private(set) var runs: [String: [String: Any]] = [:]
    /// Per run: the batch (id and digest) when the form is reviewed as one, and the actions to show.
    @Published private(set) var reviews: [String: (batch: [String: Any]?, actions: [[String: Any]])] = [:]
    @Published private(set) var documents: [[String: Any]] = []
    /// Names of drafts saved in this session, for their cards.
    @Published private(set) var saved: [String: String] = [:]
    @Published private(set) var busy = false
    @Published private(set) var error = ""
    let model: WorkflowModel?
    private weak var account: AccountStore?
    private weak var cards: TaskCardStore?
    private var owner = ""
    private var generation = 0
    private var watcher: Task<Void, Never>?
    private var polling = false
    private var devicePaths: Set<String> = []
    private var shownCards: Set<String> = []
    private let network = URLSession(configuration: .ephemeral, delegate: WorkflowNetworkDelegate(), delegateQueue: nil)

    /// The shared approval group and the browser store that decides a run's browser approvals, set by the app.
    var group: ApprovalGroup?
    weak var browser: BrowserSessionStore?
    /// Saving a draft takes a spoken or typed yes (Save) or no (Discard); the card's buttons send `card`.
    private(set) lazy var groupActions = MemberActions(
        approve: { [weak self] member, via in try await self?.save(member.id, via: via) },
        reject: { [weak self] member, _ in try await self?.discard(member.id) })
    init() { model = try? .bundled() }

    func activate(_ account: AccountStore, cards: TaskCardStore) {
        stop(); self.account = account; self.cards = cards; owner = account.user?.id ?? ""
        watcher = Task { [weak self] in
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(2)) } catch { return }
                await self?.poll()
            }
        }
    }
    func stop() { generation += 1; watcher?.cancel(); watcher = nil; drafts = [:]; runs = [:]; reviews = [:]; saved = [:]; workflows = []; devicePaths = []; shownCards = [] }
    private func current(_ stamp: Int) throws {
        guard stamp == generation, !owner.isEmpty, account?.user?.id == owner, account?.user?.emailVerified == true else { throw WorkflowModel.failure("The Orbit account changed. Sign in again to use workflows.") }
        try Task.checkCancellation()
    }
    private func request(_ path: String, _ body: [String: Any]? = nil, prefix: String = "/workflows", retry: Bool = true) async throws -> [String: Any] {
        let stamp = generation; try current(stamp)
        guard let account, let config = Bundle.main.url(forResource: "Service", withExtension: "json"),
              let urls = try JSONSerialization.jsonObject(with: Data(contentsOf: config)) as? [String: String], let base = urls[Platform.serviceKey], let url = URL(string: base + prefix + path) else { throw WorkflowModel.failure("The Orbit service address is missing.") }
        let token = try await account.validIDToken(forceRefresh: !retry); try current(stamp)
        var request = URLRequest(url: url); request.timeoutInterval = 60; request.cachePolicy = .reloadIgnoringLocalCacheData
        request.httpMethod = body == nil ? "GET" : "POST"; request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let body { request.httpBody = try JSONSerialization.data(withJSONObject: body); request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        let (data, response) = try await network.data(for: request); try current(stamp)
        guard let http = response as? HTTPURLResponse, let value = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw WorkflowModel.failure("Orbit returned an unreadable workflow response.") }
        if http.statusCode == 401, retry { return try await self.request(path, body, prefix: prefix, retry: false) }
        guard (200..<300).contains(http.statusCode) else {
            let detail = value["detail"] as? [String: Any]
            throw WorkflowFailure(message: detail?["message"] as? String ?? "The workflow request failed. Check the card before retrying.", detail: detail)
        }
        return value
    }

    // ----- trusted card projection -----
    private func keepDraft(_ value: [String: Any], show: Bool = true) async throws {
        guard let id = value["id"] as? String else { return }
        let view = value["digest"] != nil ? value : try await request("/drafts/\(id)")
        drafts[id] = view
        let name = (view["definition"] as? [String: Any])?["name"] as? String ?? "workflow"
        if show { cards?.recordWorkflow(type: "draft", ref: id, title: "Save workflow: \(name)", status: (view["errors"] as? [Any] ?? []).isEmpty ? "ready" : "needs_review") }
    }
    private func keepRun(_ run: [String: Any], show: Bool = true) async {
        guard let id = run["id"] as? String else { return }
        runs[id] = run
        cards?.recordWorkflow(type: "run", ref: id, title: run["workflow"] as? String ?? "Workflow", status: run["status"] as? String ?? "", explicit: show)
        for card in run["cards"] as? [[String: Any]] ?? [] {
            let key = "\(id):\(card["path"] as? String ?? "")"
            if shownCards.insert(key).inserted { _ = cards?.present(card.filter { ["kind", "title", "body", "items", "chart"].contains($0.key) }) }
        }
        guard let waiting = run["waiting"] as? [String: Any], waiting["status"] as? String == "waiting_approval" else {
            if let batch = reviews[id]?.batch?["id"] as? String { browser?.settleBatch(batch) }
            return
        }
        do {
            if let batch = waiting["batch"] as? String {
                let value = try await request("/batches/\(batch)", prefix: "/browser")
                reviews[id] = (value, value["actions"] as? [[String: Any]] ?? [])
            } else {
                var actions: [[String: Any]] = []
                for action in waiting["actions"] as? [String] ?? [] { if let row = try await request("/actions/\(action)", prefix: "/browser")["action"] as? [String: Any] { actions.append(row) } }
                reviews[id] = (nil, actions)
            }
        } catch {}
    }
    /// A run waiting for approval of browser actions: the assistant asks about the batch (or the first action); a yes decides them like the card's Approve.
    private func askAboutRun(_ run: [String: Any], into result: inout [String: Any]) {
        guard let id = run["id"] as? String, let review = reviews[id], let browser else { return }
        let members: [GroupMember] = review.batch.map { [browser.ask(batch: $0, actions: review.actions)] } ?? review.actions.map { browser.ask(action: $0) }
        guard let first = members.first else { return }
        result["reviewId"] = first.id
        Confirm.decorate(&result, prompt: nil, fallback: first)
    }
    private func poll() async {
        guard !polling, runs.values.contains(where: { WorkflowModel.activeStatuses.contains($0["status"] as? String ?? "") }) else { return }
        polling = true; defer { polling = false }
        do {
            for run in try await request("/runs")["runs"] as? [[String: Any]] ?? [] { await keepRun(run, show: false) }
            try await runDeviceSteps()
        } catch {}
    }
    /// Device steps launch Chrome directly (no spoken reply to wait for) and are never reported as new activity.
    private func runDeviceSteps() async throws {
        for step in try await request("/device-steps")["steps"] as? [[String: Any]] ?? [] {
            guard let runId = step["runId"] as? String, let path = step["path"] as? String, let call = step["request"] as? [String: Any], call["tool"] as? String == "open_chrome",
                  devicePaths.insert("\(runId):\(path)").inserted else { continue }
            var status = "ok", detail = ""
            do { try ChromeActions.shared.launch(ChromeRequest(call["args"] as? [String: Any] ?? [:])) } catch { status = "failed"; detail = error.orbitMessage }
            await keepRun(try await request("/runs/\(runId)/device-result", ["path": path, "status": status, "detail": String(detail.prefix(300))]))
        }
    }

    /// Called after each assistant tool call so saved workflows can learn from local actions.
    func report(_ name: String, _ args: [String: Any], _ result: [String: Any]) {
        guard let event = WorkflowModel.traceEvent(name, args, result) else { return }
        Task { _ = try? await request("/trace", event) }
    }

    // ----- the assistant's tool -----
    func tool(_ args: [String: Any]) async -> [String: Any] {
        // A yes saves the draft before the model's next call reaches here. Asking about that draft answers with the fact, not "not available".
        if let name = [args["draftId"], args["runId"]].compactMap({ $0 as? String }).compactMap({ saved[$0] }).first { return WorkflowModel.savedResult(name) }
        do {
            var revision: Int?
            if let id = args["draftId"] as? String {
                var known = drafts[id]
                if known == nil { known = try? await request("/drafts/\(id)") }
                revision = known?["revision"] as? Int
            }
            let call = try WorkflowModel.request(args, operationID: UUID().uuidString.lowercased(), timezone: TimeZone.current.identifier, revision: revision)
            let value: [String: Any]
            do { value = try await request(call.path, call.body) }
            catch let failure as WorkflowFailure {
                if failure.detail?["code"] as? String == "revision_conflict", let latest = failure.detail?["current"] as? [String: Any] { try await keepDraft(latest) }
                throw failure
            }
            switch args["operation"] as? String {
            case "list": workflows = value["workflows"] as? [[String: Any]] ?? []; return value
            case "draft_from_session", "update_draft":
                try await keepDraft(value)
                var result: [String: Any] = ["status": "draft", "draft": WorkflowModel.modelView(value)]
                // A draft that can be saved: the assistant asks "Save this as the workflow …?" and the user's yes saves it. A draft with problems isn't asked about.
                if let id = value["id"] as? String, (value["errors"] as? [Any] ?? []).isEmpty {
                    let member = Confirm.workflowDraft(id: id, name: (value["definition"] as? [String: Any])?["name"] as? String ?? "")
                    group?.add(member); group?.outcomes.track(.workflow, id); result["reviewId"] = id
                    Confirm.decorate(&result, prompt: ConfirmationRules.shared.prompt("workflowSave", ["name": member.targets.first ?? "workflow"]), fallback: member)
                } else { result["message"] = "Ask the user to fix the problems on the draft card, then save it there. It is not saved yet." }
                return result
            case "run": var result = value; if let run = value["run"] as? [String: Any] { await keepRun(run); askAboutRun(run, into: &result) }; return result
            case "describe": return ["status": "ok", "workflow": value]
            default: await keepRun(value); var result: [String: Any] = ["status": "ok", "run": value]; askAboutRun(value, into: &result); return result
            }
        } catch let failure as WorkflowFailure {
            var result: [String: Any] = ["status": "error", "error": failure.message]
            if let code = failure.detail?["code"] { result["code"] = code }
            if let candidates = failure.detail?["candidates"] { result["candidates"] = candidates }
            return result
        } catch { return ["status": "error", "error": error.orbitMessage] }
    }

    // ----- card controls -----
    private func perform(_ operation: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }; busy = true; error = ""; let stamp = generation
        Task {
            defer { if stamp == generation { busy = false } }
            do { try current(stamp); try await operation() } catch { if stamp == generation { self.error = error.orbitMessage } }
        }
    }
    func show() {
        perform {
            self.workflows = try await self.request("")["workflows"] as? [[String: Any]] ?? []
            self.documents = try await self.request("/documents")["documents"] as? [[String: Any]] ?? []
            self.cards?.recordWorkflow(type: "list", ref: "all", title: "Saved workflows", status: "ready")
        }
    }
    func editDraft(_ id: String, _ changes: [[String: Any]]) {
        perform { try await self.keepDraft(try await self.request("/drafts/\(id)/edit", ["expectedRevision": self.drafts[id]?["revision"] as? Int ?? 1, "changes": changes])) }
    }
    /// Save binds to the digest of the version this card shows.
    func saveDraft(_ id: String) { perform { try await self.save(id, via: "card") } }
    /// Saves exactly the version the card shows (or the one the assistant just asked about), with how the user said yes.
    func save(_ id: String, via: String) async throws {
        guard let shown = drafts[id], let digest = shown["digest"] as? String else { throw WorkflowModel.failure("Open the draft card first.") }
        guard (shown["errors"] as? [Any] ?? []).isEmpty else { throw WorkflowModel.failure("Fix the listed problems before saving.") }
        do { _ = try await request("/drafts/\(id)/save", WorkflowModel.saveBody(digest: digest, via: via)) }
        catch { try await keepDraft(try await request("/drafts/\(id)")); throw error }
        let name = (shown["definition"] as? [String: Any])?["name"] as? String ?? ""
        drafts[id] = nil; saved[id] = name; cards?.recordWorkflow(type: "draft", ref: id, title: "Workflow saved", status: "saved")
        group?.settle(.workflow, id, status: "done"); group?.outcomes.update(.workflow, id, status: "succeeded", summary: WorkflowModel.savedSummary(name))
        workflows = try await request("")["workflows"] as? [[String: Any]] ?? []
    }
    func discardDraft(_ id: String) { perform { try await self.discard(id) } }
    func discard(_ id: String) async throws {
        let name = (drafts[id]?["definition"] as? [String: Any])?["name"] as? String ?? ""
        _ = try await request("/drafts/\(id)/discard", [:]); drafts[id] = nil; cards?.dismiss("workflow-draft:\(id)"); group?.settle(.workflow, id, status: "cancelled")
        group?.outcomes.update(.workflow, id, status: "rejected", summary: "Save the workflow “\(name)”.")
    }
    func run(_ workflowId: String) {
        perform {
            let value = try await self.request("/runs/start", ["workflow": workflowId, "params": [String: String](), "timezone": TimeZone.current.identifier, "operationId": UUID().uuidString.lowercased()])
            if let run = value["run"] as? [String: Any] { await self.keepRun(run) }
        }
    }
    private func runAction(_ id: String, _ path: String, _ body: [String: Any] = [:]) { perform { await self.keepRun(try await self.request("/runs/\(id)/\(path)", body)) } }
    func values(_ id: String, _ values: [String: String]) { runAction(id, "values", ["values": values]) }
    func choose(_ id: String, _ path: String, _ indices: [Int]) { runAction(id, "choose", ["path": path, "indices": indices]) }
    func resume(_ id: String) { runAction(id, "continue") }
    func skipItem(_ id: String) { runAction(id, "skip-item") }
    func cancel(_ id: String) { runAction(id, "cancel") }
    /// Approves exactly what the card shows: the batch digest, or each action's own digest.
    func approve(_ id: String) {
        perform {
            guard let review = self.reviews[id] else { throw WorkflowModel.failure("Load the review first.") }
            if let batch = review.batch, let batchId = batch["id"] as? String { _ = try await self.request("/batches/\(batchId)/approve", BrowserSessionModel.approvalBody(batch, via: "card"), prefix: "/browser") }
            else { for action in review.actions { _ = try await self.request("/actions/\(action["id"] as? String ?? "")/approve", BrowserSessionModel.approvalBody(action, via: "card"), prefix: "/browser") } }
            self.reviews[id] = nil; await self.keepRun(try await self.request("/runs/\(id)"))
        }
    }
    func reject(_ id: String) {
        perform {
            let review = self.reviews[id]
            if let batch = review?.batch, let batchId = batch["id"] as? String { _ = try await self.request("/batches/\(batchId)/reject", BrowserSessionModel.rejectBody(via: "card"), prefix: "/browser") }
            else { for action in review?.actions ?? [] { _ = try await self.request("/actions/\(action["id"] as? String ?? "")/reject", BrowserSessionModel.rejectBody(via: "card"), prefix: "/browser") } }
            self.reviews[id] = nil; await self.keepRun(try await self.request("/runs/\(id)"))
        }
    }
}
