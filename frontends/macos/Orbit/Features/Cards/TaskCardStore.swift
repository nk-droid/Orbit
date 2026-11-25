import Combine
import Foundation
import FirebaseAILogic

struct CardTool: Decodable {
    let name: String; let description: String; let instruction: String; let maxCards: Int
    let manageCards: ManageCards
    struct ManageCards: Decodable {
        let name: String; let description: String; let instruction: String; let actions: [String]; let maxItem: Int
        let reasons: [String: String]; let attention: [String: CardRules.Rule]
    }
    static func load() throws -> CardTool {
        guard let url = Bundle.main.url(forResource: "CardTool", withExtension: "json") else { throw VoiceSession.SetupError.message("Task cards are missing. Rebuild Orbit.") }
        return try JSONDecoder().decode(Self.self, from: Data(contentsOf: url))
    }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: name, description: description, parameters: [
            "kind": .enumeration(values: ["note", "checklist", "chart"]), "title": .string(), "body": .string(), "items": .array(items: .string()),
            "chart": .object(properties: ["type": .enumeration(values: ["line", "bar", "area", "pie", "donut"]), "dataKind": .enumeration(values: ["illustrative", "provided", "calculated", "sourced"]), "labels": .array(items: .string()), "series": .array(items: .object(properties: ["name": .string(), "values": .array(items: .double(nullable: true))])), "xLabel": .string(), "yLabel": .string(), "unit": .string(), "source": .string()], optionalProperties: ["xLabel", "yLabel", "unit", "source"]),
        ], optionalParameters: ["items", "chart"])
    }
    var manageDeclaration: FunctionDeclaration {
        FunctionDeclaration(name: manageCards.name, description: manageCards.description, parameters: ["action": .enumeration(values: manageCards.actions), "cardId": .string(), "item": .integer(description: "Checklist item number, counting from 1, for check and uncheck")], optionalParameters: ["cardId", "item"])
    }
}
struct OrbitTaskCard: Identifiable {
    var id: String; var kind: String; var title: String; var body = ""
    var items: [String] = []; var checked: Set<Int> = []; var reminderIds: [String] = []
    var chart: OrbitChart?
    var minimized = false
    var workspace: [String: Any]?
    var notion: [String: Any]?
    var github: [String: Any]?
    var status: String?; var nextOffset: Int?; var includeHistory = false
    var workflowRef: String?
    var taskRef: String?
    var data: [String: Any]?
}
/// What the deck UI needs besides the cards: the pending undo and the last notice.
struct DeckNotice: Equatable { var undoTitle: String?; var undoCount = 0; var text = "" }

@MainActor final class TaskCardStore: ObservableObject {
    @Published private(set) var cards: [OrbitTaskCard] = []
    @Published private(set) var maximizedId: String?
    @Published private(set) var notice = DeckNotice()
    private var deck = CardDeck()
    private var layout = CardLayout()
    /// Where each visible card sits on the stage (spec: card-layout).
    @Published private(set) var layoutState = CardLayout().state()
    private var payloads: [String: OrbitTaskCard] = [:]
    /// Opaque per-workspace IDs for the assistant, so it never sees or guesses internal card IDs.
    private var handles: [String: String] = [:]
    private var undoExpiry: Task<Void, Never>?
    private let tool = try? CardTool.load()
    var visible: [OrbitTaskCard] { cards.filter { !$0.minimized } }

    func needsAttention(_ card: OrbitTaskCard) -> Bool {
        CardRules.needsAttention(tool?.manageCards.attention ?? [:], kind: card.kind, status: card.workspace?["status"] as? String ?? card.status, submitted: false)
    }
    private func entry(_ card: OrbitTaskCard) -> DeckCard { DeckCard(id: card.id, attention: needsAttention(card), trusted: !["note", "checklist", "chart"].contains(card.kind)) }
    /// Keeps the layout in step with the deck: minimized and closed cards leave the stage, restored cards come back as the newest.
    private func syncLayout() {
        let visible = cards.filter { !$0.minimized }
        let ids = Set(visible.map(\.id))
        for id in layout.ids() where !ids.contains(id) { layout.remove(id) }
        for card in visible { if layout.has(card.id) { layout.setAttention(card.id, needsAttention(card)) } else { layout.add(card.id, attention: needsAttention(card)) } }
        layout.maximize(deck.maximized)
        layoutState = layout.state()
    }
    /// Called by the stage when its size changes (points).
    func setStage(width: Int, height: Int) { guard width != layout.w || height != layout.h else { return }; layout.resize(width, height); layoutState = layout.state() }
    /// Pressing a card brings it to the front (no-op when it already is).
    func raise(_ id: String) { guard layout.has(id), layoutState.placements.last?.id != id else { return }; layout.raise(id); layoutState = layout.state() }
    /// The user dropped a card dragged by its header at stage position (x, y): it stays there and comes to the front.
    func move(_ id: String, x: Double, y: Double) { guard layout.has(id) else { return }; layout.move(id, x: x, y: y); layoutState = layout.state() }
    private func publish(_ text: String? = nil) {
        cards = deck.items.compactMap { item in payloads[item.id].map { var card = $0; card.minimized = item.minimized; return card } }
        syncLayout()
        maximizedId = deck.maximized
        let undo = deck.undoEntry
        notice = DeckNotice(undoTitle: undo?.entries.first.flatMap { payloads[$0.card.id]?.title }, undoCount: undo?.entries.count ?? 0, text: text ?? notice.text)
    }
    @discardableResult private func upsert(_ card: OrbitTaskCard, explicit: Bool = false) -> DeckResult {
        payloads[card.id] = card
        let known = deck.items.contains { $0.id == card.id }
        let result = deck.add(entry(card), explicit: explicit)
        if known, explicit, layout.has(card.id) { layout.raise(card.id) } // an explicit show brings a visible card forward
        if result.result == "full" || result.result == "suppressed" { payloads[card.id] = nil }
        publish()
        return result
    }
    private func armUndo() {
        undoExpiry?.cancel(); undoExpiry = nil
        guard deck.undoEntry != nil else { return }
        undoExpiry = Task { [weak self] in
            do { try await Task.sleep(for: .seconds(CardRules.undoSeconds)) } catch { return }
            _ = self?.deck.expireUndo(); self?.publish()
        }
    }
    private func guarded(_ id: String, _ explicit: Bool) -> Bool { !explicit && (deck.suppressed.contains(id) || !cards.contains { $0.id == id }) }

    // ----- user controls -----
    func minimize(_ id: String) { _ = deck.minimize(id); publish() }
    func restore(_ id: String) { _ = deck.restore(id); publish() }
    func maximize(_ id: String) { _ = deck.maximize(id); publish() }
    func unmaximize() { _ = deck.unmaximize(); publish() }
    @discardableResult func dismiss(_ id: String, by: CloseBy = .user) -> DeckResult { let result = deck.close(id, by: by); armUndo(); publish(""); return result }
    @discardableResult func closeAll(by: CloseBy = .user) -> DeckResult {
        let result = deck.closeAll(by: by); armUndo()
        publish(result.remaining > 0 ? "\(result.remaining) card\(result.remaining == 1 ? "" : "s") still need\(result.remaining == 1 ? "s" : "") you." : "")
        return result
    }
    func minimizeAll() { _ = deck.minimizeAll(); publish() }
    func restoreAll() { _ = deck.restoreAll(); publish() }
    @discardableResult func undo(by: CloseBy = .user) -> DeckResult { let result = deck.undo(by: by); undoExpiry?.cancel(); publish(""); return result }
    func clearNotice() { publish("") }
    /// Account change or sign-out: forget everything. Trusted cards stay suppressed so late background updates can't resurrect them.
    func clear() { undoExpiry?.cancel(); deck.clearAll(); payloads = [:]; handles = [:]; publish("") }
    func toggle(_ id: String, _ index: Int) {
        guard var card = cards.first(where: { $0.id == id && $0.kind == "checklist" }), card.items.indices.contains(index) else { return }
        if card.checked.contains(index) { card.checked.remove(index) } else { card.checked.insert(index) }
        upsert(card)
    }
    /// Sets one checklist item exactly as tapping it would (manage_cards check/uncheck).
    func setChecked(_ id: String, _ index: Int, _ on: Bool) {
        guard var card = cards.first(where: { $0.id == id && $0.kind == "checklist" }), card.items.indices.contains(index) else { return }
        if on { card.checked.insert(index) } else { card.checked.remove(index) }
        upsert(card)
    }
    func present(_ args: [String: Any]) -> [String: Any] {
        do {
            guard Set(args.keys).isSubset(of: ["kind", "title", "body", "items", "chart"]), let kind = args["kind"] as? String, ["note", "checklist", "chart"].contains(kind) else { throw failure("Choose a note, checklist, or chart with supported fields.") }
            func text(_ value: Any?, _ limit: Int) throws -> String {
                guard let raw = value as? String else { throw failure("Card text is missing.") }
                let value = raw.trimmingCharacters(in: .whitespacesAndNewlines)
                guard !value.isEmpty, value.unicodeScalars.count <= limit else { throw failure("Card text is missing or too long.") }
                return value
            }
            let title = try text(args["title"], 120), body = try text(args["body"], 1200)
            guard args["items"] == nil || args["items"] is [String] else { throw failure("Card items must be text.") }
            let items = try (args["items"] as? [String] ?? []).map { try text($0, 200) }
            guard items.count <= 12, kind == "checklist" ? !items.isEmpty : items.isEmpty else { throw failure("A checklist needs 1-12 items; a note has no checklist items.") }
            guard kind == "chart" || args["chart"] == nil else { throw failure("Only chart cards can include chart data.") }
            let chart = kind == "chart" ? try OrbitChart.parse(args["chart"]) : nil
            let id = UUID().uuidString.lowercased()
            guard upsert(OrbitTaskCard(id: id, kind: kind, title: title, body: body, items: items, chart: chart)).result != "full" else { throw failure("The screen has 16 cards, the most it can show. Tell the user how many cards were shown and ask whether to close some; close cards only if the user asks.") }
            return ["status": "displayed", "cardId": id, "localOnly": true, "externalActionExecuted": false]
        } catch { return ["status": "error", "error": error.localizedDescription] }
    }
    private func failure(_ message: String) -> NSError { NSError(domain: "OrbitTaskCards", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }
    func recordWorkspace(_ result: [String: Any], explicit: Bool = true) {
        if result["connections"] != nil {
            let id = "google-accounts"
            guard !guarded(id, explicit) else { return }
            upsert(OrbitTaskCard(id: id, kind: "google_accounts", title: "Google accounts"), explicit: explicit); return
        }
        guard let row = result["action"] as? [String: Any], let id = row["id"] as? String, row["digest"] is String else { return }
        let cardID = "workspace:" + id
        guard explicit || !deck.suppressed.contains(cardID) else { return }
        upsert(OrbitTaskCard(id: cardID, kind: "workspace", title: row["readOnly"] as? Bool == true ? "Google result" : "Google task", workspace: row), explicit: explicit)
    }
    private var notionCards = 0
    /// Notion cards, projected only from authenticated /api/notion responses; the model can't create these kinds. Pending and unknown reviews need the user.
    func recordNotion(_ result: [String: Any], explicit: Bool = true) {
        if result["connections"] != nil {
            let id = "notion-accounts"
            guard !guarded(id, explicit) else { return }
            upsert(OrbitTaskCard(id: id, kind: "notion_accounts", title: (try? NotionModel.bundled())?.label("accountsTitle") ?? "Notion workspaces"), explicit: explicit); return
        }
        if let row = NotionModel.reviewRow(result), let id = row["id"] as? String {
            let cardID = "notion:" + id
            guard explicit || !deck.suppressed.contains(cardID) else { return }
            upsert(OrbitTaskCard(id: cardID, kind: "notion_review", title: NotionModel.reviewTitle(row), notion: row, status: row["status"] as? String), explicit: explicit); return
        }
        if explicit, let shown = NotionModel.cardPresentation(result) {
            notionCards += 1
            upsert(OrbitTaskCard(id: "notion-card:\(notionCards)", kind: shown.kind, title: shown.title, data: shown.data), explicit: true)
        }
    }
    private var githubCards = 0
    /// GitHub cards, projected only from authenticated /api/github responses; the model can't create these kinds. Pending and unknown reviews need the user.
    func recordGitHub(_ result: [String: Any], explicit: Bool = true) {
        if result["connections"] != nil {
            let id = "github-accounts"
            guard !guarded(id, explicit) else { return }
            upsert(OrbitTaskCard(id: id, kind: "github_accounts", title: (try? GitHubModel.bundled())?.label("accountsTitle") ?? "GitHub accounts"), explicit: explicit); return
        }
        if let row = GitHubModel.reviewRow(result), let id = row["id"] as? String {
            let cardID = "github:" + id
            guard explicit || !deck.suppressed.contains(cardID) else { return }
            upsert(OrbitTaskCard(id: cardID, kind: "github_review", title: GitHubModel.reviewTitle(row), github: row, status: row["status"] as? String), explicit: explicit); return
        }
        if explicit, let shown = GitHubModel.cardPresentation(result) {
            githubCards += 1
            upsert(OrbitTaskCard(id: "github-card:\(githubCards)", kind: shown.kind, title: shown.title, data: shown.data), explicit: true)
        }
    }
    /// The Pending changes card for an approval group of two or more (spec: parallel-tools §4.5). Never created by the model.
    /// It needs the user while any member is pending, so the assistant can't close it and it is never evicted.
    func recordGroup(_ view: GroupView) {
        let id = "group:\(view.id)", known = cards.contains { $0.id == id }
        if view.entries.count < 2 && !known { return }
        if !known && deck.suppressed.contains(id) { return }
        let status = view.entries.contains { $0.state == .pending } ? "pending" : "done"
        upsert(OrbitTaskCard(id: id, kind: "pending_changes", title: ParallelRules.shared.groupTitle, status: status), explicit: !known)
    }
    /// Projected only from authenticated /api/browser state; show_task_card can't create this kind.
    func recordBrowserSession(title: String, status: String, explicit: Bool = false) {
        let id = "browser-session"
        guard !guarded(id, explicit) else { return }
        upsert(OrbitTaskCard(id: id, kind: "browser_session", title: title.isEmpty ? "Orbit browser" : title, status: status), explicit: explicit)
    }
    /// Projected only from authenticated /api/workflows state; show_task_card can't create these kinds.
    func recordWorkflow(type: String, ref: String, title: String, status: String, explicit: Bool = true) {
        let id = type == "list" ? "workflows" : "workflow-\(type):\(ref)"
        guard !guarded(id, explicit) else { return }
        upsert(OrbitTaskCard(id: id, kind: type == "list" ? "workflows" : type == "draft" ? "workflow_draft" : "workflow_run", title: String(title.prefix(120)), status: status, workflowRef: ref), explicit: explicit)
    }
    /// Projected only from authenticated /api/tasks checkpoints; the assistant can't create this kind.
    func recordTask(_ task: [String: Any], explicit: Bool = false) {
        guard let ref = task["id"] as? String else { return }
        let id = "task:\(ref)"
        guard !guarded(id, explicit) else { return }
        upsert(OrbitTaskCard(id: id, kind: "task", title: String((task["title"] as? String ?? "Task").prefix(120)), status: task["status"] as? String, taskRef: ref), explicit: explicit)
    }
    private var googleCards = 0
    /// Typed Google results (Maps, mail, chat). Projected only from authenticated backend responses; the assistant can't create these kinds.
    /// A page another of the user's devices asked this Mac to open. Projected only from this device's authenticated inbox.
    func recordDevice(id: String, title: String, data: [String: Any]) {
        upsert(OrbitTaskCard(id: "device:\(id)", kind: "device_request", title: String(title.prefix(120)), data: data), explicit: true)
    }
    /// Memory cards (offer, continue, saved, suggestion, learned, forgotten). Projected only from authenticated memory responses.
    func recordMemory(key: String, title: String, data: [String: Any]) {
        upsert(OrbitTaskCard(id: "memory:\(key)", kind: "memory", title: String(title.prefix(120)), data: data.merging(["key": key]) { $1 }), explicit: true)
    }
    /// A memory card's buttons were used: show the outcome on the card instead of closing it.
    func resolveMemory(key: String, outcome: String) {
        guard var card = cards.first(where: { $0.id == "memory:\(key)" }) else { return }
        card.data = (card.data ?? [:]).merging(["resolved": outcome]) { $1 }
        upsert(card)
    }
    /// An offline reminder read by Apple's model (hybrid-inference slice 3). Saved only when the user taps Save.
    func recordReminderDraft(_ draft: [String: Any]) {
        upsert(OrbitTaskCard(id: "reminder-draft:\(UUID().uuidString.lowercased())", kind: "reminder_draft", title: "Reminder draft", status: "draft", data: draft), explicit: true)
    }
    func settleReminderDraft(_ id: String, status: String, reminderId: String? = nil) {
        guard var card = cards.first(where: { $0.id == id }) else { return }
        card.status = status; if let reminderId { card.reminderIds = [reminderId] }
        upsert(card)
    }
    func recordGoogle(kind: String, title: String, data: [String: Any]) {
        googleCards += 1
        upsert(OrbitTaskCard(id: "google:\(kind):\(googleCards)", kind: kind, title: String(title.prefix(120)), data: data), explicit: true)
    }
    func recordReminder(_ args: [String: Any], _ result: [String: Any], _ reminders: ReminderStore, explicit: Bool = true) {
        if args["action"] as? String == "clock" { return }
        let status = result["status"] as? String
        if status == "error" || status == "conflict" {
            upsert(OrbitTaskCard(id: "reminder-error", kind: "result", title: "Reminder needs attention", body: result["error"] as? String ?? "Review the saved reminder before retrying.", status: status), explicit: explicit); return
        }
        let owned = Set(reminders.items.map(\.id))
        if args["action"] as? String == "list", let values = result["items"] as? [[String: Any]] {
            let ids = values.compactMap { $0["id"] as? String }.filter { owned.contains($0) }
            let complete = result["complete"] as? Bool == true
            let history = args["includeHistory"] as? Bool == true
            let next = result["nextOffset"] as? Int
            upsert(OrbitTaskCard(id: "reminder-list", kind: "reminder_list", title: history ? "Your reminders" : "Upcoming reminders",
                body: ids.isEmpty ? complete ? "No reminders on this page." : "No reminders in this cached page." : "\(ids.count) reminder(s) on this page",
                reminderIds: ids, status: complete ? "synced" : "cache", nextOffset: next.flatMap { $0 >= 0 ? $0 : nil }, includeHistory: history), explicit: explicit)
        } else if let reminder = result["reminder"] as? [String: Any], let id = reminder["id"] as? String, owned.contains(id) {
            if cards.contains(where: { $0.id == "reminder-error" }) { _ = deck.close("reminder-error", by: .user); _ = deck.expireUndo(); payloads["reminder-error"] = nil }
            upsert(OrbitTaskCard(id: "reminder:\(id)", kind: "reminder", title: "Reminder", reminderIds: [id], status: status), explicit: explicit)
        }
    }

    // ----- the assistant's manage_cards tool -----
    private func handle(_ id: String) -> String {
        if let value = handles[id] { return value }
        let value = "c" + String(UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "").prefix(10)); handles[id] = value; return value
    }
    private func listing() -> [String: Any] {
        ["cards": cards.reversed().map { card in ["cardId": handle(card.id), "kind": card.kind, "title": card.title,
                                                  "view": maximizedId == card.id ? "maximized" : card.minimized ? "minimized" : "normal", "needsAttention": needsAttention(card)] as [String: Any] },
         "maximized": maximizedId.map(handle) as Any? ?? NSNull(), "shelfCount": cards.filter(\.minimized).count]
    }
    func manage(_ args: [String: Any]) -> [String: Any] {
        func done(_ value: [String: Any]) -> [String: Any] { value.merging(["localOnly": true, "externalActionExecuted": false]) { $1 } }
        guard Set(args.keys).isSubset(of: ["action", "cardId", "item"]), let action = args["action"] as? String, tool?.manageCards.actions.contains(action) == true else { return done(["status": "error", "error": "Unsupported card action or field."]) }
        switch action {
        case "list": return done(["status": "ok"].merging(listing()) { $1 })
        case "unmaximize": unmaximize(); return done(["status": "ok"])
        case "minimize_all": minimizeAll(); return done(["status": "ok"].merging(listing()) { $1 })
        case "restore_all": restoreAll(); return done(["status": "ok"].merging(listing()) { $1 })
        case "close_all":
            let result = closeAll(by: .model)
            var value: [String: Any] = ["status": "ok", "closed": result.closed, "remaining": result.remaining]
            if result.remaining > 0 { value["note"] = "Cards that need the user stay until they handle them." }
            return done(value)
        case "undo": return done(["status": undo(by: .model).result == "restored" ? "ok" : "nothing"])
        default: break
        }
        guard let handleValue = args["cardId"] as? String, let id = handles.first(where: { $0.value == handleValue })?.key, let card = cards.first(where: { $0.id == id }) else {
            return done(["status": "not_found", "error": "That card isn’t on screen. Use the current list."].merging(listing()) { $1 })
        }
        if action == "check" || action == "uncheck" {
            guard card.kind == "checklist" else { return done(["status": "error", "error": "That card isn’t a checklist."]) }
            guard let index = ChecklistItem.index(args["item"], count: card.items.count, maxItem: tool?.manageCards.maxItem ?? 50) else { return done(["status": "error", "error": "Give the checklist item number, counting from 1 (this checklist has \(card.items.count))."]) }
            setChecked(card.id, index, action == "check")
            return done(["status": "ok", "cardId": handleValue, "item": index + 1, "checked": action == "check"])
        }
        let attention = needsAttention(card)
        if action == "close" {
            if dismiss(card.id, by: .model).result == "needs_user" { return done(["status": "needs_user", "error": "This card is waiting for the user (\(tool?.manageCards.reasons[card.kind] ?? "an action")). Ask them to handle it on the card; closing it wouldn't cancel or complete anything."]) }
            return done(["status": "ok", "closed": card.title])
        }
        switch action { case "minimize": minimize(card.id); case "restore": restore(card.id); default: maximize(card.id) }
        var value: [String: Any] = ["status": "ok", "cardId": handleValue, "view": action == "maximize" ? "maximized" : action == "minimize" ? "minimized" : "normal", "needsAttention": attention]
        if action == "minimize", attention { value["note"] = "It is still waiting for the user on the In background shelf." }
        return done(value)
    }
}
