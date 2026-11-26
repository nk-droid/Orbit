import Foundation
/// What a send attempt means for a queued command.
enum SendOutcome { case sent, retry, final, revoked }
/// One command waiting to be sent. `expectedRevision` stays nil until the command is at the front of its task's queue, then it is frozen so retries send identical bodies.
struct TaskCommand: Codable, Equatable {
    var commandId: String; var taskId: String; var type: String; var expectedRevision: Int?
    var payloadJSON: String; var source: String
    var errorCode: String?; var errorMessage: String?
    var payload: [String: Any] { (try? JSONSerialization.jsonObject(with: Data(payloadJSON.utf8))) as? [String: Any] ?? [:] }
    init(commandId: String, taskId: String, type: String, expectedRevision: Int?, payload: [String: Any], source: String) {
        self.commandId = commandId; self.taskId = taskId; self.type = type; self.expectedRevision = expectedRevision; self.source = source
        payloadJSON = (try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
    }
    func body(revision: Int) -> [String: Any] { ["commandId": commandId, "taskId": taskId, "type": type, "expectedRevision": revision, "payload": payload, "source": source] }
}
extension TaskModel {
    /// The approve command's payload: the digest on the card and how the user said yes (`card`, `voice` or `typed`).
    static func approvePayload(digest: String, via: String) -> [String: Any] { ["digest": digest, "via": via] }
    static func rejectPayload(reason: String?, via: String) -> [String: Any] { var body: [String: Any] = ["via": via]; if let reason { body["reason"] = reason }; return body }
}
/// The durable outbox rules, free of UI and network so scripts/check-tasks.swift can drive them. Commands go out in order per task; tasks are independent.
struct TaskOutbox {
    private(set) var commands: [TaskCommand] = []
    init(_ commands: [TaskCommand] = []) { self.commands = commands }
    mutating func enqueue(_ command: TaskCommand) { commands.append(command) }
    func pending(_ taskId: String) -> [TaskCommand] { commands.filter { $0.taskId == taskId } }
    func hasError(_ taskId: String) -> Bool { pending(taskId).contains { $0.errorCode != nil } }
    /// The next command to send for each task: the first one, unless it was rejected (then that task waits for the user to discard it).
    func heads() -> [TaskCommand] {
        var seen = Set<String>(), result: [TaskCommand] = []
        for command in commands where seen.insert(command.taskId).inserted && command.errorCode == nil { result.append(command) }
        return result
    }
    mutating func bind(_ commandId: String, revision: Int) { for index in commands.indices where commands[index].commandId == commandId && commands[index].expectedRevision == nil { commands[index].expectedRevision = revision } }
    mutating func acknowledge(_ commandId: String) { commands.removeAll { $0.commandId == commandId } }
    mutating func reject(_ commandId: String, code: String, message: String) { for index in commands.indices where commands[index].commandId == commandId { commands[index].errorCode = code; commands[index].errorMessage = message } }
    mutating func discard(_ taskId: String) { commands.removeAll { $0.taskId == taskId } }
    mutating func clear() { commands = [] }
    /// True when an earlier command for the same task was rejected.
    func blocked(_ command: TaskCommand) -> Bool {
        let queue = pending(command.taskId)
        guard let index = queue.firstIndex(where: { $0.commandId == command.commandId }) else { return false }
        return queue[..<index].contains { $0.errorCode != nil }
    }
}
/// Pure cross-device task rules shared by the store, the card and scripts/check-tasks.swift (spec: cross-device-task-continuation).
struct TaskModel {
    let settings: [String: Any]
    init(settings: [String: Any]) { self.settings = settings }
    init(contentsOf url: URL) throws {
        guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { throw Self.failure("The task settings are unreadable. Rebuild Orbit.") }
        settings = value
    }
    static func bundled() throws -> TaskModel {
        guard let url = Bundle.main.url(forResource: "TaskTool", withExtension: "json") else { throw failure("The task settings are missing. Rebuild Orbit.") }
        return try TaskModel(contentsOf: url)
    }
    static func failure(_ message: String) -> NSError { NSError(domain: "OrbitTasks", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }
    var name: String { settings["name"] as? String ?? "manage_tasks" }
    var description: String { settings["description"] as? String ?? "" }
    var instruction: String { settings["instruction"] as? String ?? "" }
    static let operations = ["create", "revise", "submit", "list", "get", "cancel"]
    static let stepKinds = ["checklist", "reminder.create"]
    static let terminal: Set<String> = ["completed", "cancelled", "expired"]
    var statusLabels: [String: String] { settings["statusLabels"] as? [String: String] ?? [:] }
    func label(_ status: String?) -> String { statusLabels[status ?? ""] ?? status ?? "" }
    var listMax: Int { (settings["limits"] as? [String: Any])?["listMax"] as? Int ?? 10 }
    var foregroundPoll: Double { Double((settings["pollSeconds"] as? [String: Any])?["foreground"] as? Int ?? 4) }
    var backgroundPoll: Double { Double((settings["pollSeconds"] as? [String: Any])?["background"] as? Int ?? 60) }
    func backoff(_ attempt: Int) -> Double {
        let range = settings["backoffSeconds"] as? [String: Any]
        return min(Double(range?["max"] as? Int ?? 60), Double(range?["min"] as? Int ?? 2) * pow(2, Double(min(attempt, 10))))
    }
    func isFinal(code: String) -> Bool { ((settings["errorCodes"] as? [String: Any])?[code] as? [String: Any])?["final"] as? Bool ?? true }
    private static let messages = [
        "revision_conflict": "Changed on another device. Review the latest version.", "approval_stale": "The plan changed on another device. Review the latest version, then approve again.",
        "invalid_transition": "That is no longer possible for this task. Review the latest version.", "command_reused": "This change was already used for something else.",
        "user_action_required": "This needs you. Use the buttons on the task card.", "step_locked": "A step that is already done or applied can’t be changed.", "not_found": "This task is no longer available."]
    static func message(_ code: String?, _ fallback: String?) -> String { code.flatMap { messages[$0] } ?? fallback ?? "The change was rejected. Review the latest version." }
    static func text(_ value: Any?, _ key: String) -> String? { (value as? [String: Any])?[key] as? String }
    /// 200 is acknowledged; device_revoked ends task use; task_busy, 401, 429 and 5xx are retried; other 4xx are final (requirement 6.3).
    static func classify(_ status: Int, _ code: String?) -> SendOutcome {
        if status == 200 { return .sent }
        if code == "device_revoked" { return .revoked }
        if status >= 500 || status == 429 || status == 401 || code == "task_busy" { return .retry }
        return [400, 403, 404, 409, 422].contains(status) ? .final : .retry
    }
    static func revision(_ task: [String: Any]?) -> Int { task?["revision"] as? Int ?? 0 }
    /// Keeps the checkpoint with the highest revision, so out-of-order responses can't move a task backwards.
    static func merge(_ existing: [String: [String: Any]], _ incoming: [String: Any]) -> [String: [String: Any]] {
        guard let id = incoming["id"] as? String else { return existing }
        if revision(existing[id]) > revision(incoming) { return existing }
        var next = existing; next[id] = incoming; return next
    }
    static func deviceLabel(_ ref: [String: Any]) -> String { (ref["displayName"] as? String ?? "Unknown device") + (ref["removed"] as? Bool == true ? " (removed)" : "") }
    struct Indicators: Equatable { var label: String; var origin: String; var focus: String?; var approval: String? }
    /// The indicator lines every client shows (design §8). shared/fixtures/task-contract.json records the expected text.
    func indicators(_ task: [String: Any]) -> Indicators {
        let origin = task["originDevice"] as? [String: Any] ?? [:], focus = task["focusDevice"] as? [String: Any], approval = task["approval"] as? [String: Any]
        let decision = approval?["decision"] as? String
        return Indicators(label: label(task["status"] as? String), origin: "Started on " + Self.deviceLabel(origin) + (origin["current"] as? Bool == true ? " (this device)" : ""),
            focus: focus.map { "Continuing on " + Self.deviceLabel($0) + ($0["online"] as? Bool == true ? " · online" : "") },
            approval: decision == "granted" || decision == "rejected" ? (decision == "granted" ? "Approved on " : "Rejected on ") + Self.deviceLabel(approval?["decidedByDevice"] as? [String: Any] ?? [:]) : nil)
    }
    /// A reminder step's time in this device's zone, naming the stored zone when it differs.
    static func stepTime(_ step: [String: Any], zone: TimeZone = .autoupdatingCurrent) -> String {
        guard let detail = step["detail"] as? [String: Any], let due = detail["dueAt"] as? String, let date = DeviceTime.parse(due) else { return "" }
        let format = DateFormatter(); format.dateStyle = .medium; format.timeStyle = .short; format.timeZone = zone
        let stored = detail["timezone"] as? String
        return "\(format.string(from: date)) · \(zone.identifier)" + (stored != nil && stored != zone.identifier ? " (set in \(stored!))" : "")
    }
    /// Resolves a model's steps with the device clock rules; due times are sent as UTC plus the device zone.
    static func resolveSteps(_ value: Any?, now: Date = Date(), zone: TimeZone = .autoupdatingCurrent) throws -> [[String: Any]] {
        guard let steps = value as? [[String: Any]] else { throw failure("Pass the steps as a list.") }
        return try steps.map { item in
            guard Set(item.keys).isSubset(of: ["id", "kind", "title", "dueLocal", "delayMinutes", "utcOffset"]) else { throw failure("Unsupported step field.") }
            guard let kind = item["kind"] as? String, stepKinds.contains(kind) else { throw failure("Use kind checklist or reminder.create.") }
            var step: [String: Any] = ["kind": kind, "title": item["title"] as? String ?? ""]
            if let id = item["id"] as? String { step["id"] = id }
            if kind == "reminder.create" {
                guard let due = try DeviceTime.schedule(item.filter { ["dueLocal", "delayMinutes", "utcOffset"].contains($0.key) }, now: now, zone: zone) else { throw failure("A reminder step needs a local date and time or a number of minutes.") }
                step["dueAt"] = DeviceTime.canonical(due); step["timezone"] = zone.identifier
            } else if item["dueLocal"] != nil || item["delayMinutes"] != nil { throw failure("A checklist step has no due time.") }
            return step
        }
    }
    /// What the assistant is told about a task: never the approval digest, always marked as data.
    func modelView(_ task: [String: Any]) -> [String: Any] {
        let steps = (task["steps"] as? [[String: Any]] ?? []).map { step -> [String: Any] in
            var row: [String: Any] = ["stepId": step["id"] as? String ?? "", "kind": step["kind"] as? String ?? "", "title": step["title"] as? String ?? "", "status": step["status"] as? String ?? ""]
            if step["detail"] != nil { row["due"] = Self.stepTime(step) }
            if let error = (step["result"] as? [String: Any])?["error"] as? String { row["error"] = error }
            return row
        }
        let status = task["status"] as? String ?? ""
        return ["taskId": task["id"] as? String ?? "", "title": task["title"] as? String ?? "", "summary": task["summary"] as? String ?? "", "status": status, "statusLabel": label(status),
                "revision": Self.revision(task), "steps": steps, "waitingForUser": status == "awaiting_approval" || status == "needs_attention"]
    }
    /// The assistant may only create, revise, submit, cancel, get and list. Approval, rejection, ticking and focus are card buttons.
    static func checkToolArgs(_ args: [String: Any]) throws {
        guard Set(args.keys).isSubset(of: ["operation", "taskId", "title", "summary", "steps"]), let operation = args["operation"] as? String, operations.contains(operation) else { throw failure("Unsupported task operation or field.") }
    }
}
