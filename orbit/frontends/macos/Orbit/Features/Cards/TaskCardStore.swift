import Combine
import Foundation
import FirebaseAILogic

struct CardTool: Decodable {
    let name: String; let description: String; let instruction: String; let maxCards: Int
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
}
struct OrbitTaskCard: Identifiable {
    var id: String; var kind: String; var title: String; var body = ""
    var items: [String] = []; var checked: Set<Int> = []; var reminderIds: [String] = []
    var chart: OrbitChart?
    var minimized = false
    var workspace: [String: Any]?
    var status: String?; var nextOffset: Int?; var includeHistory = false
}
@MainActor final class TaskCardStore: ObservableObject {
    @Published private(set) var cards: [OrbitTaskCard] = []
    private var dismissed: Set<String> = []
    private func upsert(_ card: OrbitTaskCard) {
        var card = card; card.minimized = cards.first(where: { $0.id == card.id })?.minimized ?? card.minimized
        cards = Array((cards.filter { $0.id != card.id } + [card]).suffix(8))
    }
    func minimize(_ id: String) { if let index = cards.firstIndex(where: { $0.id == id }) { cards[index].minimized = true } }
    func restore(_ id: String) { guard var card = cards.first(where: { $0.id == id }) else { return }; card.minimized = false; cards = cards.filter { $0.id != id } + [card] }
    var visible: [OrbitTaskCard] { cards.filter { !$0.minimized } }
    func dismiss(_ id: String) { dismissed.insert(id); cards.removeAll { $0.id == id } }
    func clear() { cards.forEach { dismissed.insert($0.id) }; cards = [] }
    func toggle(_ id: String, _ index: Int) {
        guard let row = cards.firstIndex(where: { $0.id == id && $0.kind == "checklist" }), cards[row].items.indices.contains(index) else { return }
        if cards[row].checked.contains(index) { cards[row].checked.remove(index) } else { cards[row].checked.insert(index) }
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
            upsert(OrbitTaskCard(id: id, kind: kind, title: title, body: body, items: items, chart: chart))
            return ["status": "displayed", "cardId": id, "localOnly": true, "externalActionExecuted": false]
        } catch { return ["status": "error", "error": error.localizedDescription] }
    }
    private func failure(_ message: String) -> NSError { NSError(domain: "OrbitTaskCards", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }
    func recordWorkspace(_ result: [String: Any], explicit: Bool = true) {
        if result["connections"] != nil {
            let id = "google-accounts"
            guard explicit || (!dismissed.contains(id) && cards.contains(where: { $0.id == id })) else { return }
            dismissed.remove(id); if explicit { restore(id) }; upsert(OrbitTaskCard(id: id, kind: "google_accounts", title: "Google accounts")); return
        }
        guard let row = result["action"] as? [String: Any], let id = row["id"] as? String, row["digest"] is String else { return }
        let cardID = "workspace:" + id
        guard explicit || !dismissed.contains(cardID) else { return }
        dismissed.remove(cardID)
        if explicit { restore(cardID) }
        upsert(OrbitTaskCard(id: cardID, kind: "workspace", title: row["readOnly"] as? Bool == true ? "Google result" : "Google task", workspace: row))
    }
    func recordReminder(_ args: [String: Any], _ result: [String: Any], _ reminders: ReminderStore, explicit: Bool = true) {
        if args["action"] as? String == "clock" { return }
        let status = result["status"] as? String
        if explicit {
            if status == "error" || status == "conflict" { restore("reminder-error") }
            else if args["action"] as? String == "list" { restore("reminder-list") }
            else if let reminder = result["reminder"] as? [String: Any], let id = reminder["id"] as? String { restore("reminder:" + id) }
        }
        if status == "error" || status == "conflict" {
            upsert(OrbitTaskCard(id: "reminder-error", kind: "result", title: "Reminder needs attention", body: result["error"] as? String ?? "Review the saved reminder before retrying.", status: status)); return
        }
        let owned = Set(reminders.items.map(\.id))
        if args["action"] as? String == "list", let values = result["items"] as? [[String: Any]] {
            let ids = values.compactMap { $0["id"] as? String }.filter { owned.contains($0) }
            let complete = result["complete"] as? Bool == true
            let history = args["includeHistory"] as? Bool == true
            let next = result["nextOffset"] as? Int
            upsert(OrbitTaskCard(id: "reminder-list", kind: "reminder_list", title: history ? "Your reminders" : "Upcoming reminders",
                body: ids.isEmpty ? complete ? "No reminders on this page." : "No reminders in this cached page." : "\(ids.count) reminder(s) on this page",
                reminderIds: ids, status: complete ? "synced" : "cache", nextOffset: next.flatMap { $0 >= 0 ? $0 : nil }, includeHistory: history))
        } else if let reminder = result["reminder"] as? [String: Any], let id = reminder["id"] as? String, owned.contains(id) {
            dismiss("reminder-error")
            upsert(OrbitTaskCard(id: "reminder:\(id)", kind: "reminder", title: "Reminder", reminderIds: [id], status: status))
        }
    }
}
