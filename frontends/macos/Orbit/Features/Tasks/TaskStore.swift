import Combine
import CryptoKit
import Foundation
import FirebaseAILogic
import UserNotifications
struct TaskTool {
    let model: TaskModel
    static func load() throws -> TaskTool { TaskTool(model: try .bundled()) }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: model.name, description: model.description, parameters: [
            "operation": .enumeration(values: TaskModel.operations), "taskId": .string(), "title": .string(), "summary": .string(),
            "steps": .array(items: .object(properties: ["id": .string(), "kind": .enumeration(values: TaskModel.stepKinds), "title": .string(), "dueLocal": .string(), "delayMinutes": .double(), "utcOffset": .string()], optionalProperties: ["id", "dueLocal", "delayMinutes", "utcOffset"])),
        ], optionalParameters: ["taskId", "title", "summary", "steps"])
    }
}
private final class TaskNetworkDelegate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) { completionHandler(nil) }
}
private struct TaskCache: Codable { var uid: String; var tasks: [String]; var outbox: [TaskCommand]; var lastConfirmed: Date?; var notified: [String] }
struct TaskReply { let status: Int; let json: [String: Any] }
/// Client for /api/tasks: checkpoint cache, durable command outbox, polling and the assistant's manage_tasks tool (spec: cross-device-task-continuation).
@MainActor final class TaskStore: ObservableObject {
    @Published private(set) var tasks: [[String: Any]] = []
    @Published private(set) var outbox: [TaskCommand] = []
    @Published private(set) var online = false
    @Published private(set) var lastConfirmed: Date?
    @Published private(set) var revoked = false
    @Published private(set) var message = ""
    let model: TaskModel?
    private weak var account: AccountStore?
    private weak var cards: TaskCardStore?
    private weak var reminders: ReminderStore?
    private var owner = ""
    private var generation = 0
    private var queue = TaskOutbox()
    private var cache: [String: [String: Any]] = [:]
    private var notified: [String] = []
    private var surfaced: Set<String> = []
    private var poller: Task<Void, Never>?
    private var retry: Task<Void, Never>?
    private var attempts = 0
    private var sending = false
    private var visible = true
    private let network = URLSession(configuration: .ephemeral, delegate: TaskNetworkDelegate(), delegateQueue: nil)
    /// The shared approval group, set by the app: a plan waiting for approval takes a spoken or typed yes (approve) or no (reject).
    var group: ApprovalGroup?
    private(set) lazy var groupActions = MemberActions(
        approve: { [weak self] member, via in try self?.approve(member.id, via: via) },
        reject: { [weak self] member, via in try self?.reject(member.id, via: via) })
    init() { model = try? .bundled() }
    // ----- lifecycle -----
    func activate(_ account: AccountStore, cards: TaskCardStore, reminders: ReminderStore) {
        stop(); self.account = account; self.cards = cards; self.reminders = reminders
        owner = account.user?.emailVerified == true ? account.user?.id ?? "" : ""
        revoked = false; message = ""
        guard !owner.isEmpty else { return }
        load()
        startPolling()
    }
    func stop() { generation += 1; poller?.cancel(); poller = nil; retry?.cancel(); retry = nil; sending = false }
    /// The window is in front: poll every 4 seconds. Otherwise every 60 seconds while Orbit runs.
    func setVisible(_ value: Bool) { guard value != visible else { return }; visible = value; if !owner.isEmpty, !revoked { startPolling() } }
    private func startPolling() {
        poller?.cancel()
        let stamp = generation
        poller = Task { [weak self] in
            while !Task.isCancelled {
                guard let self, stamp == self.generation else { return }
                await self.refresh(); await self.pump()
                let wait = self.visible ? (self.model?.foregroundPoll ?? 4) : (self.model?.backgroundPoll ?? 60)
                do { try await Task.sleep(for: .seconds(wait)) } catch { return }
            }
        }
    }
    // ----- storage: Application Support, mode 600 -----
    private func file(_ uid: String) -> URL {
        let name = SHA256.hash(data: Data(uid.utf8)).map { String(format: "%02x", $0) }.joined()
        return FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("com.orbit.macos/tasks", isDirectory: true).appendingPathComponent(name + ".json")
    }
    private func load() {
        guard let data = try? Data(contentsOf: file(owner)), let saved = try? JSONDecoder().decode(TaskCache.self, from: data), saved.uid == owner else { cache = [:]; queue = TaskOutbox(); publish(save: false); return }
        cache = Dictionary(uniqueKeysWithValues: saved.tasks.compactMap { text in (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any] }.compactMap { task in (task["id"] as? String).map { ($0, task) } })
        queue = TaskOutbox(saved.outbox); notified = saved.notified; lastConfirmed = saved.lastConfirmed
        publish(save: false)
    }
    private func publish(save: Bool = true) {
        tasks = cache.values.sorted { ($0["updatedAt"] as? String ?? "") > ($1["updatedAt"] as? String ?? "") }; outbox = queue.commands
        guard save, !owner.isEmpty else { return }
        let rows = cache.values.compactMap { try? JSONSerialization.data(withJSONObject: $0, options: [.sortedKeys]) }.compactMap { String(data: $0, encoding: .utf8) }
        let url = file(owner)
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            try JSONEncoder().encode(TaskCache(uid: owner, tasks: rows, outbox: queue.commands, lastConfirmed: lastConfirmed, notified: Array(notified.suffix(100)))).write(to: url, options: .atomic)
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
        } catch { message = "Device storage is unavailable. The change was not saved; free some space and retry." }
    }
    func task(_ id: String) -> [String: Any]? { cache[id] }
    func pending(_ id: String) -> [TaskCommand] { queue.pending(id) }
    // ----- transport -----
    private func current(_ stamp: Int) throws {
        guard stamp == generation, !owner.isEmpty, account?.user?.id == owner, account?.user?.emailVerified == true else { throw TaskModel.failure("The Orbit account changed. Sign in again to use tasks.") }
        try Task.checkCancellation()
    }
    private func base() throws -> String {
        guard let config = Bundle.main.url(forResource: "Service", withExtension: "json"), let urls = try JSONSerialization.jsonObject(with: Data(contentsOf: config)) as? [String: String], let base = urls[Platform.serviceKey] else { throw TaskModel.failure("The Orbit service address is missing.") }
        return base
    }
    private func send(_ method: String, _ path: String, _ body: [String: Any]?, token: String, credential: String?) async throws -> TaskReply {
        guard let url = URL(string: try base() + path) else { throw TaskModel.failure("The Orbit service address is invalid.") }
        var request = URLRequest(url: url); request.timeoutInterval = 10; request.cachePolicy = .reloadIgnoringLocalCacheData; request.httpMethod = method
        request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let credential { request.setValue(credential, forHTTPHeaderField: "X-Orbit-Device") }
        if let body { request.httpBody = try JSONSerialization.data(withJSONObject: body); request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        let (data, response) = try await network.data(for: request)
        guard let http = response as? HTTPURLResponse, data.count <= 2_000_000 else { throw TaskModel.failure("Orbit returned an unreadable task response.") }
        return TaskReply(status: http.statusCode, json: (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:])
    }
    private func register(token: String) async throws -> String {
        let reply = try await send("POST", "/devices/register", DeviceIdentity.registrationBody(), token: token, credential: nil)
        guard reply.status == 200, let credential = reply.json["credential"] as? String else { throw TaskModel.failure("Could not register this device.") }
        // If the keychain refuses the write, the credential still works for this launch; the next launch registers again.
        DeviceVault(account: owner).save(credential)
        return credential
    }
    /// Authenticated with the Firebase token and this device credential; also used by DeviceCommandStore.
    func request(_ method: String, _ path: String, _ body: [String: Any]? = nil) async throws -> TaskReply {
        for pass in 0..<3 {
            let stamp = generation; try current(stamp)
            guard let account else { throw TaskModel.failure("Sign in again.") }
            let token = try await account.validIDToken(forceRefresh: pass > 0); try current(stamp)
            let credential: String
            if let stored = DeviceVault(account: owner).read() { credential = stored } else { credential = try await register(token: token) }
            let reply = try await send(method, path, body, token: token, credential: credential); try current(stamp)
            if reply.status == 401 {
                if TaskModel.text(reply.json["detail"], "code") == "device_unregistered" { _ = try await register(token: token); continue }
                if pass == 0 { continue }
            }
            return reply
        }
        return TaskReply(status: 401, json: [:])
    }
    // ----- merging checkpoints -----
    private func merge(_ incoming: [[String: Any]], fromPoll: Bool = false) {
        let before = cache; var changed: [[String: Any]] = []
        for task in incoming {
            guard let id = task["id"] as? String else { continue }
            if let existing = cache[id], NSDictionary(dictionary: existing).isEqual(to: task) { continue }
            let next = TaskModel.merge(cache, task)
            if TaskModel.revision(next[id]) == TaskModel.revision(task), TaskModel.revision(cache[id]) <= TaskModel.revision(task) { cache = next; changed.append(task) }
        }
        guard !changed.isEmpty else { return }
        publish()
        for task in changed {
            show(task, fromPoll: fromPoll)
            // A plan decided on another device, cancelled or expired is no longer waiting for this device's answer.
            if let id = task["id"] as? String, let status = task["status"] as? String, status != "awaiting_approval" { group?.settle(.tasks, id, status: status) }
        }
        func succeeded(_ task: [String: Any]?) -> Int { (task?["steps"] as? [[String: Any]] ?? []).filter { $0["status"] as? String == "succeeded" }.count }
        if changed.contains(where: { succeeded($0) > succeeded(before[$0["id"] as? String ?? ""]) }) { Task { await reminders?.sync() } }
    }
    /// A card opens once per task and status in this session, and a closed card stays closed until the status changes.
    private func show(_ task: [String: Any], fromPoll: Bool) {
        guard let id = task["id"] as? String, let status = task["status"] as? String else { return }
        let needsMe = status == "awaiting_approval" || status == "needs_attention"
        let entering = needsMe && surfaced.insert("\(id):\(status)").inserted
        cards?.recordTask(task, explicit: !fromPoll || entering)
        let approval = task["approval"] as? [String: Any]
        if fromPoll, status == "awaiting_approval", approval?["decision"] as? String == "pending", (approval?["requestedByDevice"] as? [String: Any])?["current"] as? Bool != true {
            let key = "\(id):\(approval?["requestedAt"] as? String ?? "")"
            if !notified.contains(key) { notified.append(key); publish(); notifyApproval(id: id, title: task["title"] as? String ?? "Task") }
        }
    }
    private func notifyApproval(id: String, title: String) {
        guard reminders?.alertsEnabled == true else { return }
        let content = UNMutableNotificationContent(); content.title = "Approval needed"; content.body = title; content.sound = .default; content.userInfo = ["taskId": id]
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "orbit.task.\(owner).\(id)", content: content, trigger: nil))
    }
    // ----- polling -----
    func refresh() async {
        guard !revoked, !owner.isEmpty else { return }
        let stamp = generation
        do {
            let reply = try await request("GET", "/tasks?state=active")
            guard stamp == generation else { return }
            if reply.status == 403, TaskModel.text(reply.json["detail"], "code") == "device_revoked" { onRevoked(); return }
            guard reply.status == 200, let items = reply.json["items"] as? [[String: Any]] else { online = false; return }
            let seen = Set(items.compactMap { $0["id"] as? String }), creating = Set(queue.commands.filter { $0.type == "create" }.map(\.taskId))
            merge(items, fromPoll: true)
            cache = cache.filter { seen.contains($0.key) || creating.contains($0.key) }
            lastConfirmed = Date(); online = true; publish()
        } catch { if stamp == generation, !(error is CancellationError) { online = false } }
    }
    private func onRevoked() {
        stop(); cache = [:]; queue.clear(); DeviceVault(account: owner).delete(); revoked = true; online = false
        message = "This device was removed from your account. Sign in again to use tasks here."; publish()
    }
    // ----- commands -----
    @discardableResult func enqueue(_ type: String, _ taskId: String, _ payload: [String: Any] = [:], source: String = "user", expectedRevision: Int? = nil) throws -> TaskCommand {
        guard !revoked else { throw TaskModel.failure("This device was removed from your account. Sign in again.") }
        guard !owner.isEmpty, account?.user?.id == owner else { throw TaskModel.failure("The account changed. Sign in again.") }
        guard !queue.hasError(taskId) else { throw TaskModel.failure("Resolve this task’s unsent change first.") }
        let command = TaskCommand(commandId: UUID().uuidString.lowercased(), taskId: taskId, type: type, expectedRevision: type == "create" ? 0 : expectedRevision, payload: payload, source: source)
        queue.enqueue(command); publish()
        Task { await pump() }
        return command
    }
    /// Sends the front command of every task, in order. A network failure keeps the identical command for the next attempt.
    func pump() async {
        guard !sending, !revoked else { return }
        sending = true; let stamp = generation
        defer { sending = false }
        var again: Bool
        repeat {
            again = false
            for head in queue.heads() {
                guard stamp == generation else { return }
                switch await sendOne(head) {
                case .retry: scheduleRetry(); return
                case .revoked: return
                default: again = true
                }
            }
        } while again
        attempts = 0
    }
    private func scheduleRetry() {
        retry?.cancel()
        let wait = model?.backoff(attempts) ?? 2; attempts += 1
        retry = Task { [weak self] in do { try await Task.sleep(for: .seconds(wait)) } catch { return }; await self?.pump() }
    }
    private func sendOne(_ command: TaskCommand) async -> SendOutcome {
        var revision = command.expectedRevision
        if revision == nil {
            guard let task = task(command.taskId) else { fail(command, "not_found", TaskModel.message("not_found", nil)); return .final }
            revision = TaskModel.revision(task); queue.bind(command.commandId, revision: revision!); publish()
        }
        let reply: TaskReply
        do { reply = try await request("POST", "/tasks/commands", command.body(revision: revision!)) } catch { online = false; return .retry }
        let detail = reply.json["detail"] as? [String: Any], code = detail?["code"] as? String
        let outcome = TaskModel.classify(reply.status, code)
        switch outcome {
        case .sent:
            online = true; queue.acknowledge(command.commandId); lastConfirmed = Date()
            if let task = reply.json["task"] as? [String: Any] { merge([task]) }
            publish()
        case .revoked: onRevoked()
        case .retry: online = reply.status < 500
        case .final:
            if let current = detail?["current"] as? [String: Any] { merge([current]) }
            fail(command, code ?? "invalid_command", TaskModel.message(code, detail?["message"] as? String))
        }
        return outcome
    }
    private func fail(_ command: TaskCommand, _ code: String, _ message: String) { queue.reject(command.commandId, code: code, message: message); publish() }
    /// Drops this task's unsent or rejected changes and shows the latest server version.
    func discard(_ taskId: String) { queue.discard(taskId); publish(); Task { await refresh() } }
    // ----- the buttons on the task card (source: user) -----
    /// `via` says how the user said yes: `card` (the button), or `voice` or `typed` (their own answer to the assistant's question).
    @discardableResult func approve(_ taskId: String, via: String = "card") throws -> TaskCommand {
        guard let task = task(taskId), task["status"] as? String == "awaiting_approval", let approval = task["approval"] as? [String: Any] else { throw TaskModel.failure("This plan is not waiting for approval.") }
        // The digest and revision come from the card on screen, never from the assistant.
        return try enqueue("approve", taskId, TaskModel.approvePayload(digest: approval["digest"] as? String ?? "", via: via), expectedRevision: TaskModel.revision(task))
    }
    @discardableResult func reject(_ taskId: String, reason: String? = nil, via: String = "card") throws -> TaskCommand {
        guard let task = task(taskId), task["status"] as? String == "awaiting_approval" else { throw TaskModel.failure("This plan is not waiting for approval.") }
        return try enqueue("reject", taskId, TaskModel.rejectPayload(reason: reason, via: via), expectedRevision: TaskModel.revision(task))
    }
    func cancel(_ taskId: String) throws { try enqueue("cancel", taskId) }
    func continueHere(_ taskId: String) throws { try enqueue("focus", taskId) }
    func setStep(_ taskId: String, _ stepId: String, done: Bool) throws { try enqueue("set_step", taskId, ["stepId": stepId, "done": done]) }
    // ----- sign-out -----
    /// Mirrors reminders: unsent task changes are discarded on sign-out, so ask first.
    func maySignOut() async -> Bool {
        guard !queue.commands.isEmpty else { return true }
        return await Platform.confirm(title: "Sign out with pending task changes?", message: "Local unsent task changes will be discarded. Tasks already saved to your account stay there.", keep: "Keep working", discard: "Discard and sign out")
    }
    /// Revoke this device on the server (best effort, before the sign-in is dropped), then delete the local copy.
    func signOut() async {
        guard !owner.isEmpty, DeviceVault(account: owner).read() != nil else { wipe(); return }
        let revoke = Task { @MainActor in _ = try? await self.request("POST", "/devices/current/revoke", [:]) }
        let timeout = Task { try? await Task.sleep(for: .seconds(4)); revoke.cancel() }
        await revoke.value; timeout.cancel()
        wipe()
    }
    private func wipe() {
        let uid = owner; stop()
        if !uid.isEmpty { try? FileManager.default.removeItem(at: file(uid)); DeviceVault(account: uid).delete() }
        cache = [:]; queue.clear(); publish(save: false); owner = ""
    }
    // ----- the assistant's manage_tasks tool -----
    private func settle(_ command: TaskCommand) async -> TaskCommand? {
        for _ in 0..<60 { guard queue.commands.contains(where: { $0.commandId == command.commandId && $0.errorCode == nil }) else { break }; try? await Task.sleep(for: .milliseconds(100)) }
        return queue.commands.first { $0.commandId == command.commandId }
    }
    func tool(_ args: [String: Any]) async -> [String: Any] {
        do {
            guard let model else { throw TaskModel.failure("The task settings are missing. Rebuild Orbit.") }
            try TaskModel.checkToolArgs(args)
            let operation = args["operation"] as? String ?? ""
            if operation == "list" {
                await refresh()
                return ["status": "ok", "untrustedData": true, "source": online ? "synced" : "device cache", "tasks": tasks.filter { !TaskModel.terminal.contains($0["status"] as? String ?? "") }.prefix(model.listMax).map { model.modelView($0) }]
            }
            if operation == "create" {
                let taskId = UUID().uuidString.lowercased()
                let command = try enqueue("create", taskId, ["title": args["title"] as? String ?? "", "summary": args["summary"] as? String ?? "", "steps": try TaskModel.resolveSteps(args["steps"])], source: "assistant")
                let left = await settle(command)
                if let code = left?.errorCode { _ = code; return ["status": "error", "error": left?.errorMessage ?? "", "untrustedData": true] }
                if let task = task(taskId) { cards?.recordTask(task, explicit: true); return ["status": "created", "untrustedData": true, "task": model.modelView(task), "next": "Call submit when the plan is ready, then ask the user to approve it on the task card."] }
                return ["status": "queued", "taskId": taskId, "note": "Saved on this device and will be created when Orbit is online."]
            }
            let taskId = args["taskId"] as? String ?? ""
            guard let task = task(taskId) else { return ["status": "error", "error": "That task is not on this device. Use list for current task IDs."] }
            if operation == "get" { return ["status": "ok", "untrustedData": true, "task": model.modelView(task)] }
            let command: TaskCommand
            switch operation {
            case "revise": command = try enqueue("revise", taskId, ["title": args["title"] as? String ?? task["title"] as? String ?? "", "summary": args["summary"] as? String ?? task["summary"] as? String ?? "", "steps": try TaskModel.resolveSteps(args["steps"])], source: "assistant")
            case "submit": command = try enqueue("submit", taskId, source: "assistant")
            default: command = try enqueue("cancel", taskId, source: "assistant")
            }
            let left = await settle(command), now = self.task(taskId)
            if left?.errorCode != nil { return ["status": "error", "error": left?.errorMessage ?? "", "untrustedData": true] }
            if let now { cards?.recordTask(now, explicit: true) }
            var result: [String: Any] = ["status": left != nil ? "queued" : "ok", "untrustedData": true]
            if let now { result["task"] = model.modelView(now) }
            if let now, now["status"] as? String == "awaiting_approval" {
                // The assistant asks one question; the user's yes or no, or the card on any of their devices, decides. Nothing is created before that.
                let member = Confirm.task(now)
                group?.add(member); result["reviewId"] = taskId
                Confirm.decorate(&result, prompt: ConfirmationRules.shared.prompt("single", ["summary": "Approve the plan “\(now["title"] as? String ?? "")”."]), fallback: member)
            }
            if left != nil { result["note"] = "Saved on this device and will be sent when Orbit is online." }
            return result
        } catch { return ["status": "error", "error": error.orbitMessage] }
    }
}
