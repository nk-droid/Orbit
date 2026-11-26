import Combine
import Foundation
import FirebaseAILogic

struct MemoryTool {
    let model: MemoryModel
    static func load() throws -> MemoryTool { MemoryTool(model: try .bundled()) }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: model.name, description: model.description, parameters: [
            "operation": .enumeration(values: model.operations), "text": .string(), "kind": .enumeration(values: model.kinds), "query": .string(),
        ], optionalParameters: ["text", "kind", "query"])
    }
}

/// Session memory (record, continue on another device) and long-term memory (the `memory` tool, cards, Settings, automatic learning)
/// on macOS. Same behaviour as web `lib/memory.ts` and Android `MemoryStore.kt`. The resumption handle stays in this process only.
@MainActor final class MemoryStore: ObservableObject {
    @Published private(set) var available = false
    @Published private(set) var enabled = false
    @Published private(set) var learn = true
    @Published private(set) var offered = false
    @Published private(set) var loaded = false
    @Published private(set) var conversation: [String: Any]?
    @Published private(set) var offer: [String: Any]?
    @Published private(set) var notice = ""
    @Published private(set) var recording = false
    @Published private(set) var items: [[String: Any]] = []
    @Published var filter = ""
    var on: Bool { available && enabled }
    let model = try? MemoryModel.bundled()
    /// The shared approval group, set by the app: a suggestion Orbit asked about is saved by a spoken or typed yes and dismissed by a no.
    var group: ApprovalGroup?
    private(set) lazy var groupActions = MemberActions(
        approve: { [weak self] member, via in try await self?.confirm(member.id, via: via) },
        reject: { [weak self] member, via in try await self?.dismiss(member.id, via: via) })
    private weak var tasks: TaskStore?
    private weak var cards: TaskCardStore?
    private var seq = 0
    private var uploaded = 0
    private var queue: [[String: Any]] = []
    private var pending: [SessionRecord.Entry] = []
    private var handle: (value: String, conversation: String, at: Date)?
    private var sending: Task<Void, Never>?
    private var extracting = false
    func activate(tasks: TaskStore, cards: TaskCardStore) {
        self.tasks = tasks; self.cards = cards
        conversation = nil; offer = nil; notice = ""; recording = false; items = []; queue = []; pending = []; handle = nil; loaded = false
        Task { await load() }
    }
    private func call(_ method: String, _ path: String, _ body: [String: Any]? = nil) async throws -> TaskReply {
        guard let tasks else { throw MemoryModel.failure("Sign in to use memory.") }
        return try await tasks.request(method, path, body)
    }
    private func message(_ json: [String: Any], _ fallback: String) -> String { (json["detail"] as? [String: Any])?["message"] as? String ?? fallback }
    private func code(_ json: [String: Any]) -> String { (json["detail"] as? [String: Any])?["code"] as? String ?? "" }
    private func enc(_ value: String) -> String { value.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? value }
    private func id(_ value: Any?) -> String? { (value as? [String: Any])?["id"] as? String }

    // ----- settings ------------------------------------------------------------------------------------------------
    func load() async {
        if let reply = try? await call("GET", "/memory/settings"), reply.status == 200 { apply(reply.json) }
        loaded = true
        if available, !enabled, !offered { cards?.recordMemory(key: "offer", title: "Remember across your devices?", data: [:]) }
        if on { Task { await showLearned() }; Task { await learnPending() } }
    }
    private func apply(_ json: [String: Any]) { available = json["available"] as? Bool ?? true; enabled = json["enabled"] as? Bool ?? false; learn = json["learn"] as? Bool ?? true; offered = json["offered"] as? Bool ?? false }
    func configure(enabled: Bool? = nil, learn: Bool? = nil, offered: Bool? = nil) async throws {
        var body: [String: Any] = [:]; if let enabled { body["enabled"] = enabled }; if let learn { body["learn"] = learn }; if let offered { body["offered"] = offered }
        let reply = try await call("POST", "/memory/settings", body)
        guard reply.status == 200 else { throw MemoryModel.failure(message(reply.json, "Orbit could not change memory settings.")) }
        apply(reply.json)
        if !self.enabled { recording = false; queue = []; handle = nil }
        cards?.resolveMemory(key: "offer", outcome: self.enabled ? "Memory is on. Change it any time in Settings → Memory." : "Memory stays off. Turn it on any time in Settings → Memory.")
    }

    // ----- session memory ------------------------------------------------------------------------------------------
    func prepare() async -> MemoryPlan {
        if !loaded { await load() }
        guard on else { return MemoryPlan() }
        let digest = await self.digest()
        do {
            let current = try await call("GET", "/conversations/current").json["conversation"] as? [String: Any]
            if let current, let held = handle, held.conversation == id(current), (current["leaseHere"] as? Bool == true || (current["lastDevice"] as? [String: Any])?["current"] as? Bool == true), Date().timeIntervalSince(held.at) < (model?.handleSeconds ?? 6600) {
                if try await begin(id(current)) != nil { return MemoryPlan(digest: digest, handle: held.value) }
            }
            if let current, current["autoContinue"] as? Bool == true, let continued = try await begin(id(current)) {
                return MemoryPlan(digest: digest, replay: continued["replay"] as? String ?? "", turns: continued["turns"] as? [[String: Any]] ?? [], from: MemoryModel.continuedLine(current))
            }
            if let current { offer = current; cards?.recordMemory(key: "continue", title: "Continue the conversation?", data: ["conversation": current]); return MemoryPlan(digest: digest) }
            _ = try await begin(nil)
        } catch { notice = "Orbit could not reach your saved conversation. This one is not being remembered yet." }
        return MemoryPlan(digest: digest)
    }
    func choose(_ continueIt: Bool) async -> MemoryPlan? {
        guard let current = offer else { return nil }
        cards?.resolveMemory(key: "continue", outcome: continueIt ? "Continued here." : "Started a new conversation."); offer = nil
        let result = try? await begin(continueIt ? id(current) : nil)
        await flush()
        guard continueIt, let result else { return nil }
        return MemoryPlan(replay: result["replay"] as? String ?? "", turns: result["turns"] as? [[String: Any]] ?? [], from: MemoryModel.continuedLine(current))
    }
    private func begin(_ continueId: String?) async throws -> [String: Any]? {
        var body: [String: Any] = ["operationId": UUID().uuidString.lowercased()]; if let continueId { body["continue"] = continueId }
        let reply = try await call("POST", "/conversations", body)
        guard reply.status == 200, let started = reply.json["conversation"] as? [String: Any] else { notice = message(reply.json, "This conversation is not being remembered."); return nil }
        seq = started["nextSeq"] as? Int ?? 0; recording = true; conversation = started; notice = ""
        return reply.json
    }
    /// Finalised Conversation-panel entries at each turn end, tracked by entry id.
    func record(_ entries: [SessionRecord.Entry]) {
        guard on else { return }
        let fresh = entries.filter { $0.id > uploaded && $0.role != "divider" && !$0.replayed }
        uploaded = max(uploaded, entries.map(\.id).max() ?? 0)
        guard !fresh.isEmpty else { return }
        if !recording, offer != nil { pending += fresh; return }
        guard recording else { return }
        fresh.forEach(enqueue)
        if queue.count > (model?.limit("offlineTurns") ?? 50) { queue.removeFirst(queue.count - (model?.limit("offlineTurns") ?? 50)) }
        Task { await flush() }
    }
    private func enqueue(_ entry: SessionRecord.Entry) {
        let text = String(entry.text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(model?.limit("turnText") ?? 2000))
        if !text.isEmpty { queue.append(["seq": seq, "role": entry.role, "text": text]); seq += 1 }
    }
    func flush() async {
        if let sending { await sending.value; return }
        let job = Task { [weak self] in
            guard let self else { return }
            if !self.pending.isEmpty, self.recording { self.pending.forEach(self.enqueue); self.pending = [] }
            while self.recording, !self.queue.isEmpty, let conversationId = self.id(self.conversation) {
                let batch = Array(self.queue.prefix(self.model?.limit("uploadBatch") ?? 20))
                guard let reply = try? await self.call("POST", "/conversations/\(self.enc(conversationId))/turns", ["turns": batch]) else { return }
                if reply.status == 200 { self.queue.removeFirst(batch.count); self.conversation = reply.json["conversation"] as? [String: Any] ?? self.conversation; continue }
                if self.code(reply.json) == "conversation_moved" { self.stopRecording("This conversation continued on \(((reply.json["detail"] as? [String: Any])?["device"] as? [String: Any])?["displayName"] as? String ?? "another device")."); return }
                if [403, 404, 409].contains(reply.status) { self.stopRecording(self.message(reply.json, "This conversation is no longer being remembered.")); return }
                return
            }
        }
        sending = job; await job.value; sending = nil
    }
    private func stopRecording(_ text: String) { recording = false; queue = []; handle = nil; notice = text }
    func rememberHandle(_ value: String) { if let conversationId = id(conversation), recording { handle = (value, conversationId, Date()) } }
    func dropHandle() { handle = nil }
    /// The voice session ended: upload what's left, pause, and let learning run.
    func end(_ entries: [SessionRecord.Entry]) {
        record(entries)
        let current = id(conversation)
        Task {
            if offer != nil, !pending.isEmpty { _ = await choose(false) }
            await flush()
            if let current, recording { _ = try? await call("POST", "/conversations/\(enc(current))/pause"); Task { await learnPending() } }
            recording = false
        }
    }
    func forgetConversation() async throws {
        let current = id(conversation)
        recording = false; queue = []; pending = []; handle = nil
        if let current { let reply = try await call("POST", "/conversations/\(enc(current))/forget"); guard reply.status == 200 else { throw MemoryModel.failure(message(reply.json, "Orbit could not forget this conversation.")) } }
        conversation = nil; notice = "This conversation is not being remembered. What was saved is deleted."
    }
    func startFresh() async {
        let current = id(conversation)
        handle = nil; cards?.resolveMemory(key: "continue", outcome: "Started a new conversation."); offer = nil
        if let current { _ = try? await call("POST", "/conversations/\(enc(current))/close") }
        _ = try? await begin(nil)
    }
    /// The last few turns of a conversation the user may continue, for the continue card's title. Shown only on this device.
    func peek(_ conversationId: String) async -> [[String: Any]] {
        guard let reply = try? await call("GET", "/conversations/\(enc(conversationId))/peek"), reply.status == 200 else { return [] }
        return reply.json["turns"] as? [[String: Any]] ?? []
    }
    func forgetAllConversations() async throws {
        let reply = try await call("POST", "/conversations/forget-all")
        guard reply.status == 200 else { throw MemoryModel.failure(message(reply.json, "Orbit could not delete conversation history.")) }
        recording = false; queue = []; handle = nil; conversation = nil
    }

    // ----- long-term memory ----------------------------------------------------------------------------------------
    func digest() async -> String { (try? await call("GET", "/memory/digest")).flatMap { $0.status == 200 ? $0.json["text"] as? String : nil } ?? "" }
    func refresh(query: String = "") async throws {
        var parts: [String] = []
        if !query.isEmpty { parts.append("query=\(query.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? query)") }
        if !filter.isEmpty { parts.append("filter=\(filter)") }
        let reply = try await call("GET", "/memory" + (parts.isEmpty ? "" : "?" + parts.joined(separator: "&")))
        guard reply.status == 200 else { throw MemoryModel.failure(message(reply.json, "Orbit could not load memories.")) }
        items = reply.json["items"] as? [[String: Any]] ?? []
    }
    @discardableResult private func write(_ path: String, _ body: [String: Any]? = nil) async throws -> [String: Any] {
        let reply = try await call("POST", path, body)
        guard reply.status == 200 else { throw MemoryModel.failure(message(reply.json, "Orbit could not change that memory.")) }
        if !items.isEmpty || path == "/memory/delete-all" { try? await refresh() }
        return reply.json
    }
    func add(_ text: String) async throws { try await write("/memory", ["operationId": UUID().uuidString.lowercased(), "text": text, "kind": "fact", "by": "user"]) }
    func edit(_ memoryId: String, text: String? = nil, pinned: Bool? = nil) async throws { var body: [String: Any] = [:]; if let text { body["text"] = text }; if let pinned { body["pinned"] = pinned }; try await write("/memory/\(enc(memoryId))", body) }
    func remove(_ memoryId: String) async throws { try await write("/memory/\(enc(memoryId))/delete") }
    func removeAll() async throws { try await write("/memory/delete-all") }
    /// `via` says how the user chose Save: the card's button (`card`) or their own spoken or typed yes.
    func confirm(_ memoryId: String, via: String = "card") async throws { try await write("/memory/\(enc(memoryId))/confirm", MemoryModel.decisionBody(via: via)); group?.settle(.memory, memoryId, status: "done"); cards?.resolveMemory(key: "suggestion:\(memoryId)", outcome: "Saved to memory.") }
    func dismiss(_ memoryId: String, via: String = "card") async throws { try await write("/memory/\(enc(memoryId))/dismiss", MemoryModel.decisionBody(via: via)); group?.settle(.memory, memoryId, status: "cancelled"); cards?.resolveMemory(key: "suggestion:\(memoryId)", outcome: "Not saved.") }
    func undo(_ memoryId: String, card: String? = nil) async throws { try await write("/memory/\(enc(memoryId))/undo"); if let card { cards?.resolveMemory(key: card, outcome: "Undone.") } }
    func showLearned() async {
        guard let reply = try? await call("GET", "/memory/learned/notice"), reply.status == 200, let learned = reply.json["items"] as? [[String: Any]], !learned.isEmpty else { return }
        cards?.recordMemory(key: "learned", title: MemoryModel.learnedTitle(learned.count), data: ["items": learned])
        _ = try? await call("POST", "/memory/learned/notice", ["ids": learned.compactMap { $0["id"] as? String }])
    }
    /// The `memory` tool.
    func tool(_ args: [String: Any]) async -> [String: Any] {
        do {
            try MemoryModel.checkArgs(args)
            guard on else { let code = available ? "memory_off" : "memory_unavailable"; return ["status": "error", "code": code, "error": model?.error(code) ?? code] }
            let operation = args["operation"] as? String ?? ""
            switch operation {
            case "remember", "suggest":
                await flush() // the user's words must be on the server for the provenance check
                let kind = (model?.kinds ?? []).contains(args["kind"] as? String ?? "") ? args["kind"] as! String : "fact"
                var body: [String: Any] = ["operationId": UUID().uuidString.lowercased(), "text": args["text"] as? String ?? "", "kind": kind, "by": operation == "remember" ? "assistant" : "suggest"]
                if let conversationId = id(conversation) { body["conversationId"] = conversationId }
                let reply = try await call("POST", "/memory", body)
                guard reply.status == 200, let memory = reply.json["memory"] as? [String: Any], let memoryId = memory["id"] as? String else { return ["status": "error", "code": code(reply.json), "error": message(reply.json, "Orbit could not save that.")] }
                if reply.json["saved"] as? Bool == true { cards?.recordMemory(key: "saved:\(memoryId)", title: "Remembered", data: ["memory": memory]); return ["status": "saved", "text": memory["text"] ?? "", "note": "Saved to memory on all your devices. The user can undo it on the card."] }
                cards?.recordMemory(key: "suggestion:\(memoryId)", title: "Remember this?", data: ["memory": memory])
                // Orbit asks "Should I remember that …?"; the user's yes saves it, their no dismisses it, or they use the card.
                let member = Confirm.memory(memory)
                group?.add(member)
                var result: [String: Any] = ["status": "suggested", "text": memory["text"] ?? "", "reviewId": memoryId]
                Confirm.decorate(&result, prompt: ConfirmationRules.shared.prompt("memory", ["fact": memory["text"] as? String ?? ""]), fallback: member)
                return result
            case "search", "list":
                let reply = operation == "search" ? try await call("GET", "/memory/search?q=\((args["query"] as? String ?? "").addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) ?? "")") : try await call("GET", "/memory")
                guard reply.status == 200 else { return ["status": "error", "error": message(reply.json, "Orbit could not read memory.")] }
                let rows = (reply.json["items"] as? [[String: Any]] ?? []).filter { $0["status"] as? String == "active" }
                return ["status": "ok", "untrustedData": true, "memories": rows.map { ["text": $0["text"] ?? "", "kind": $0["kind"] ?? "", "learned": ($0["source"] as? [String: Any])?["by"] as? String == "learned"] }]
            default:
                let reply = try await call("POST", "/memory/forget", ["query": args["query"] as? String ?? ""])
                guard reply.status == 200, let memory = reply.json["memory"] as? [String: Any] else { return ["status": "error", "error": message(reply.json, "Nothing remembered matches that.")] }
                cards?.recordMemory(key: "forgot:\(memory["id"] as? String ?? "")", title: "Forgotten", data: ["memory": memory])
                return ["status": "forgotten", "text": memory["text"] ?? "", "note": "The user can undo this on the card for a few seconds."]
            }
        } catch { return ["status": "error", "error": error.orbitMessage] }
    }

    // ----- automatic learning --------------------------------------------------------------------------------------
    func learnPending() async {
        guard !extracting, on, learn, let model else { return }
        extracting = true
        defer { extracting = false; Task { await showLearned() } }
        for _ in 0..<3 {
            guard let next = try? await call("GET", "/conversations/extraction/next"), let conversationId = next.json["conversationId"] as? String,
                  let claim = try? await call("POST", "/conversations/\(enc(conversationId))/extraction/claim"), claim.status == 200 else { return }
            let job = claim.json
            guard let (operations, inference) = try? await extract(job, model: model) else { return } // the claim expires and another device can retry
            _ = try? await call("POST", "/memory/learned", ["conversationId": conversationId, "claimId": job["claimId"] as? String ?? "", "operations": operations, "inference": inference])
        }
    }
    /// Apple's on-device model when it's ready and the job fits, otherwise the job's cloud model through Firebase AI Logic
    /// (App Check). JSON output, given only the user's words and existing memories. The server checks every fact either way.
    private func extract(_ job: [String: Any], model: MemoryModel) async throws -> ([[String: Any]], [String: Any]) {
        let schema = Schema.object(properties: ["operations": .array(items: .object(properties: [
            "op": .enumeration(values: ["add", "update"]), "text": .string(), "kind": .enumeration(values: model.kinds),
            "category": .enumeration(values: model.categories), "evidence": .string(), "id": .string()], optionalProperties: ["kind", "id"]))])
        let result = try await HybridTask.run("memory_learning", prompt: MemoryModel.extractionPrompt(job), instruction: job["instruction"] as? String ?? "",
            cloudModel: job["model"] as? String ?? model.extractionModel, schema: schema, choices: ["kinds": model.kinds, "categories": model.categories], validate: { ($0 as? [String: Any])?["operations"] is [Any] })
        let text = String(decoding: try JSONSerialization.data(withJSONObject: result.value), as: UTF8.self)
        return (model.parseOperations(text, limit: (job["limits"] as? [String: Any])?["facts"] as? Int ?? 5), ["source": result.source, "model": result.model])
    }
}
