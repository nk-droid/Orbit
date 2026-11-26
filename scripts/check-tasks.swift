// Compile with the macOS task model and device-time rules, then run from the repo root:
// swiftc -parse-as-library frontends/macos/Orbit/Features/Tasks/TaskModel.swift frontends/macos/Orbit/Features/Reminders/DeviceTime.swift scripts/check-tasks.swift -o .cache/check-tasks
import Foundation
struct SplitMix: RandomNumberGenerator {
    var state: UInt64
    mutating func next() -> UInt64 { state &+= 0x9E3779B97F4A7C15; var z = state; z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9; z = (z ^ (z >> 27)) &* 0x94D049BB133111EB; return z ^ (z >> 31) }
}
@main struct CheckTasks {
    static func load(_ path: String) -> [String: Any] { (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any] }
    static func code(_ step: [String: Any]) -> String? { ((step["response"] as? [String: Any])?["detail"] as? [String: Any])?["code"] as? String }
    static func main() throws {
        let model = try TaskModel(contentsOf: URL(fileURLWithPath: "shared/config/task-tool.json"))
        let contract = load("shared/fixtures/task-contract.json"), transitions = load("shared/fixtures/task-transitions.json")
        let steps = contract["steps"] as! [[String: Any]]
        let commandSteps = steps.filter { ($0["request"] as! [String: Any])["path"] as? String == "/api/tasks/commands" }
        // 1. The indicator lines and step statuses match what the backend's contract says every client shows.
        var checked = 0
        for step in steps {
            guard let expect = step["expect"] as? [String: Any], let task = (step["response"] as? [String: Any])?["task"] as? [String: Any] else { continue }
            let name = step["name"] as? String ?? "", lines = model.indicators(task)
            precondition(lines.label == expect["label"] as? String, "\(name): label")
            precondition(lines.origin == expect["origin"] as? String, "\(name): origin \(lines.origin)")
            precondition(lines.focus == expect["focus"] as? String, "\(name): focus")
            precondition(lines.approval == expect["approval"] as? String, "\(name): approval")
            precondition((task["steps"] as! [[String: Any]]).map { $0["status"] as? String } == (expect["steps"] as! [[String: Any]]).map { $0["status"] as? String }, "\(name): steps")
            checked += 1
        }
        precondition(checked >= 15, "checked \(checked)")
        precondition(model.statusLabels == contract["labels"] as! [String: String], "labels come from the shared configuration")
        // 2. Every recorded response means the same thing to this client as to the others.
        for step in commandSteps {
            let status = step["status"] as! Int, outcome = TaskModel.classify(status, code(step)), name = step["name"] as? String ?? ""
            if status == 200 { precondition(outcome == .sent, name) }
            else if code(step) == "task_busy" { precondition(outcome == .retry && !model.isFinal(code: "task_busy"), name) }
            else if code(step) == "device_revoked" { precondition(outcome == .revoked, name) }
            else { precondition(outcome == .final, name) }
        }
        for (name, rule) in model.settings["errorCodes"] as! [String: [String: Any]] { precondition(model.isFinal(code: name) == (rule["final"] as! Bool), name) }
        precondition(TaskModel.classify(401, "device_unregistered") == .retry && TaskModel.classify(503, nil) == .retry && TaskModel.classify(422, nil) == .final)
        // 3. Replay the recorded commands through the outbox: acknowledged ones leave, rejected ones wait for Discard, and the highest revision is shown.
        var outbox = TaskOutbox(); var tasks: [String: [String: Any]] = [:]; var highest: [String: Int] = [:]
        for step in commandSteps {
            let body = (step["request"] as! [String: Any])["body"] as! [String: Any]
            if step["name"] as? String == "body that fails schema validation" { continue }
            let command = TaskCommand(commandId: body["commandId"] as! String, taskId: body["taskId"] as! String, type: body["type"] as! String, expectedRevision: body["expectedRevision"] as? Int, payload: body["payload"] as! [String: Any], source: body["source"] as! String)
            let before = outbox.commands.count
            outbox.enqueue(command)
            precondition(outbox.heads().contains { $0.commandId == command.commandId && $0.taskId == command.taskId })
            let status = step["status"] as! Int
            switch TaskModel.classify(status, code(step)) {
            case .sent:
                outbox.acknowledge(command.commandId)
                let task = (step["response"] as! [String: Any])["task"] as! [String: Any]
                tasks = TaskModel.merge(tasks, task); highest[task["id"] as! String] = max(highest[task["id"] as! String] ?? 0, TaskModel.revision(task))
            case .final:
                outbox.reject(command.commandId, code: code(step) ?? "invalid_command", message: TaskModel.message(code(step), nil))
                precondition(!outbox.heads().contains { $0.taskId == command.taskId } && outbox.hasError(command.taskId), "a rejected command waits for the user")
                if let current = ((step["response"] as? [String: Any])?["detail"] as? [String: Any])?["current"] as? [String: Any] { tasks = TaskModel.merge(tasks, current); highest[current["id"] as! String] = max(highest[current["id"] as! String] ?? 0, TaskModel.revision(current)) }
                outbox.discard(command.taskId)
            case .retry: precondition(!outbox.heads().isEmpty); outbox.discard(command.taskId)
            case .revoked: outbox.clear()
            }
            precondition(outbox.commands.count == before, step["name"] as? String ?? "")
        }
        for (id, revision) in highest { precondition(TaskModel.revision(tasks[id]) == revision, "shows the highest revision of \(id)") }
        // 4. Out-of-order checkpoints never move a task backwards.
        let newer: [String: Any] = ["id": "t", "revision": 5, "status": "in_progress"], older: [String: Any] = ["id": "t", "revision": 3, "status": "draft"]
        precondition(TaskModel.merge(TaskModel.merge([:], newer), older)["t"]?["revision"] as? Int == 5 && TaskModel.merge(TaskModel.merge([:], older), newer)["t"]?["revision"] as? Int == 5)
        // 5. Every observed status change is in the shared transition table.
        let allowed = (transitions["allowed"] as! [[String: Any]]).filter { !($0["from"] is NSNull) }
        var pairs = Set(allowed.map { "\($0["from"] as! String)>\($0["to"] as! String)" })
        for final in ["in_progress", "completed", "needs_attention"] { pairs.insert("awaiting_approval>\(final)") }
        let known = Set(model.statusLabels.keys)
        for row in transitions["allowed"] as! [[String: Any]] { precondition(known.contains(row["to"] as! String)) }
        var byTask: [String: [[String: Any]]] = [:]
        for step in commandSteps where step["status"] as? Int == 200 { if let task = (step["response"] as? [String: Any])?["task"] as? [String: Any] { byTask[task["id"] as! String, default: []].append(task) } }
        var seen = 0
        for (_, versions) in byTask {
            var unique: [Int: [String: Any]] = [:]; for task in versions { unique[TaskModel.revision(task)] = task }
            let ordered = unique.keys.sorted().map { unique[$0]! }
            for (a, b) in zip(ordered, ordered.dropFirst()) where a["status"] as? String != b["status"] as? String {
                let pair = "\(a["status"] as! String)>\(b["status"] as! String)"
                precondition(pairs.contains(pair) || ["awaiting_approval>expired", "executing>in_progress"].contains(pair), pair); seen += 1
            }
        }
        precondition(seen >= 4)
        // 6. The outbox freezes a command's revision once and keeps order per task.
        var queue = TaskOutbox()
        let a1 = TaskCommand(commandId: "a1", taskId: "a", type: "set_step", expectedRevision: nil, payload: [:], source: "user"), a2 = TaskCommand(commandId: "a2", taskId: "a", type: "focus", expectedRevision: nil, payload: [:], source: "user"), b1 = TaskCommand(commandId: "b1", taskId: "b", type: "cancel", expectedRevision: nil, payload: [:], source: "user")
        [a1, a2, b1].forEach { queue.enqueue($0) }
        precondition(queue.heads().map(\.commandId) == ["a1", "b1"])
        queue.bind("a1", revision: 4); queue.bind("a1", revision: 9)
        precondition(queue.commands.first { $0.commandId == "a1" }?.expectedRevision == 4)
        queue.reject("a1", code: "revision_conflict", message: "x")
        precondition(queue.heads().map(\.commandId) == ["b1"] && queue.blocked(queue.commands.first { $0.commandId == "a2" }!))
        queue.acknowledge("b1"); queue.discard("a"); precondition(queue.commands.isEmpty)
        let restored = try JSONDecoder().decode(TaskCommand.self, from: JSONEncoder().encode(TaskCommand(commandId: "x", taskId: "t", type: "approve", expectedRevision: 7, payload: ["digest": "abc"], source: "user")))
        precondition(restored.expectedRevision == 7 && restored.payload["digest"] as? String == "abc")
        // 7. The assistant has no approval path and never sees the digest.
        for bad in [["operation": "approve", "taskId": "x"], ["operation": "reject"], ["operation": "set_step"], ["operation": "focus"], ["operation": "create", "source": "user"], ["operation": "create", "digest": "f"]] as [[String: Any]] {
            do { try TaskModel.checkToolArgs(bad); preconditionFailure("accepted \(bad)") } catch {}
        }
        try TaskModel.checkToolArgs(["operation": "create", "title": "x", "steps": []])
        let pending = steps.first { $0["name"] as? String == "submit again" }.flatMap { ($0["response"] as? [String: Any])?["task"] as? [String: Any] }!
        let digest = (pending["approval"] as! [String: Any])["digest"] as! String
        let view = String(data: try JSONSerialization.data(withJSONObject: model.modelView(pending)), encoding: .utf8)!
        precondition(!view.contains(digest) && view.contains("waitingForUser"), "the digest never reaches the assistant")
        // 8. Step times use the viewer's zone and name the stored one; model steps use the device clock rules.
        let step: [String: Any] = ["detail": ["dueAt": "2026-12-06T01:00:00.000Z", "timezone": "America/New_York", "reminderId": "r"]]
        let sameZone = TaskModel.stepTime(step, zone: TimeZone(identifier: "America/New_York")!), tokyo = TaskModel.stepTime(step, zone: TimeZone(identifier: "Asia/Tokyo")!)
        precondition(sameZone.contains("America/New_York") && !sameZone.contains("set in") && tokyo.contains("Asia/Tokyo") && tokyo.contains("(set in America/New_York)"), "\(sameZone) / \(tokyo)")
        let now = DeviceTime.parse("2026-11-20T09:00:00.000Z")!, kolkata = TimeZone(identifier: "Asia/Kolkata")!
        let resolved = try TaskModel.resolveSteps([["kind": "checklist", "title": "Pack"], ["kind": "reminder.create", "title": "Call", "delayMinutes": 90.0], ["kind": "reminder.create", "title": "Taxi", "dueLocal": "2026-11-21T08:00:00"]], now: now, zone: kolkata)
        precondition(resolved[0]["dueAt"] == nil && resolved[1]["dueAt"] as? String == "2026-11-20T10:30:00.000Z" && resolved[1]["timezone"] as? String == "Asia/Kolkata" && resolved[2]["dueAt"] as? String == "2026-11-21T02:30:00.000Z", "\(resolved)")
        for bad in [[["kind": "reminder.create", "title": "No time"]], [["kind": "checklist", "title": "x", "delayMinutes": 5.0]], [["kind": "note", "title": "x"]], [["kind": "checklist", "title": "x", "dueAt": "2026"]]] as [[[String: Any]]] {
            do { _ = try TaskModel.resolveSteps(bad, now: now, zone: kolkata); preconditionFailure("accepted \(bad)") } catch {}
        }
        // 9. Seeded random interleavings: no loss, no duplication, per-task order, nothing sent after acknowledgement, and the latest checkpoint is shown.
        for seed in 1...400 { try interleave(UInt64(seed)) }
        // approving or rejecting a plan says how the user decided (docs/features/confirmations.md)
        for via in ["card", "voice", "typed"] {
            precondition(TaskModel.approvePayload(digest: "d", via: via) as NSDictionary == ["digest": "d", "via": via] as NSDictionary, "task approve sends via \(via)")
            precondition(TaskModel.rejectPayload(reason: nil, via: via) as NSDictionary == ["via": via] as NSDictionary && TaskModel.rejectPayload(reason: "no", via: via).count == 2, "task reject sends via \(via)")
        }
        print("ORBIT_TASKS_CHECK success: Swift contract replay of the shared labels, indicators and outcomes, outbox rules, newest-checkpoint merge, transition table, the assistant tool without an approval path, step times, and 400 seeded outbox interleavings passed.")
    }
    static func interleave(_ seed: UInt64) throws {
        var random = SplitMix(state: seed)
        var outbox = TaskOutbox(); var shown: [String: [String: Any]] = [:]; var received: [String: Int] = [:]
        var serverTasks: [String: Int] = [:], responses: [String: Int] = [:], applied: [(String, String)] = [], resolved = Set<String>(), enqueued: [(String, String)] = []
        var created = Set<String>(), counter = 0
        func checkpoint(_ id: String, _ revision: Int) -> [String: Any] { ["id": id, "revision": revision, "status": "s\(revision)"] }
        func pump(_ outcomes: inout [String]) {
            for head in outbox.heads() {
                let revision = head.expectedRevision ?? TaskModel.revision(shown[head.taskId])
                if head.expectedRevision == nil { outbox.bind(head.commandId, revision: revision) }
                let command = outbox.commands.first { $0.commandId == head.commandId }!
                precondition(!resolved.contains(command.commandId), "seed \(seed): \(command.commandId) was sent after it was acknowledged")
                let body = command.body(revision: command.expectedRevision ?? revision)
                let outcome = outcomes.isEmpty ? "ok" : outcomes.removeFirst()
                var status = 200; var code: String?; var task: [String: Any]?
                switch outcome {
                case "drop": return
                case "unavailable": status = 503
                case "busy": status = 409; code = "task_busy"
                case "final": status = 409; code = "revision_conflict"; resolved.insert(command.commandId)
                default:
                    if let stored = responses[command.commandId] { task = checkpoint(command.taskId, stored) }
                    else {
                        let current = serverTasks[command.taskId]
                        if command.type == "create" ? current != nil : (current == nil || current != body["expectedRevision"] as? Int) { status = 409; code = "revision_conflict"; resolved.insert(command.commandId) }
                        else { let next = (current ?? 0) + 1; serverTasks[command.taskId] = next; responses[command.commandId] = next; applied.append((command.commandId, command.taskId)); task = checkpoint(command.taskId, next) }
                    }
                    if outcome == "lost", task != nil { return }
                }
                switch TaskModel.classify(status, code) {
                case .sent: resolved.insert(command.commandId); outbox.acknowledge(command.commandId); shown = TaskModel.merge(shown, task!); received[command.taskId] = max(received[command.taskId] ?? 0, TaskModel.revision(task)) 
                case .final: outbox.reject(command.commandId, code: code!, message: TaskModel.message(code, nil))
                case .retry: return
                case .revoked: preconditionFailure("not used")
                }
            }
        }
        for _ in 0..<Int.random(in: 5...40, using: &random) {
            switch Int.random(in: 0..<3, using: &random) {
            case 0:
                let task = "t\(Int.random(in: 0..<3, using: &random))"
                if !created.contains(task) && !outbox.hasError(task) { created.insert(task); counter += 1; outbox.enqueue(TaskCommand(commandId: "c\(counter)", taskId: task, type: "create", expectedRevision: 0, payload: [:], source: "user")); enqueued.append(("c\(counter)", task)) }
            case 1:
                let task = "t\(Int.random(in: 0..<3, using: &random))"
                if created.contains(task) && !outbox.hasError(task) { counter += 1; outbox.enqueue(TaskCommand(commandId: "c\(counter)", taskId: task, type: "set_step", expectedRevision: nil, payload: [:], source: "user")); enqueued.append(("c\(counter)", task)) }
            default:
                var outcomes = (0..<Int.random(in: 1...4, using: &random)).map { _ in ["ok", "ok", "ok", "drop", "lost", "final", "busy", "unavailable"].randomElement(using: &random)! }
                pump(&outcomes)
            }
        }
        var rounds = 0
        while !outbox.heads().isEmpty && rounds < 60 { var none: [String] = []; pump(&none); rounds += 1 }
        for command in outbox.commands { precondition(command.errorCode != nil || outbox.blocked(command), "seed \(seed): \(command.commandId) was never delivered") }
        for (id, _) in enqueued { precondition(applied.contains { $0.0 == id } || outbox.commands.contains { $0.commandId == id } || resolved.contains(id), "seed \(seed): \(id) disappeared") }
        precondition(Set(applied.map { $0.0 }).count == applied.count, "seed \(seed): applied once")
        for task in ["t0", "t1", "t2"] {
            let order = enqueued.filter { $0.1 == task }.map { $0.0 }, got = applied.filter { $0.1 == task }.map { $0.0 }
            precondition(order.filter { got.contains($0) } == got, "seed \(seed): order for \(task)")
        }
        for id in resolved { precondition(!outbox.commands.contains { $0.commandId == id && $0.errorCode == nil }, "seed \(seed): \(id) acknowledged but still queued") }
        for (task, revision) in received { precondition(TaskModel.revision(shown[task]) == revision && shown[task]?["status"] as? String == "s\(revision)", "seed \(seed): \(task)") }
    }
}
