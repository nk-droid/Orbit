import Foundation

/// Pure card-deck rules (spec: .kiro/specs/card-controls/design.md §6), replayed from shared/fixtures/card-deck.json by scripts/check-card-deck.swift.
enum CardRules {
    static let hardMax = 16
    static let undoSeconds = 8.0

    /// `manageCards.attention` in card-tool.json: either a list of statuses, "unsaved" or "unsubmitted".
    enum Rule: Decodable, Equatable {
        case statuses([String]), unsaved, unsubmitted
        init(from decoder: Decoder) throws {
            let container = try decoder.singleValueContainer()
            if let list = try? container.decode([String].self) { self = .statuses(list) }
            else { self = try container.decode(String.self) == "unsubmitted" ? .unsubmitted : .unsaved }
        }
    }
    /// Whether a card's underlying task waits on the user. Computed from trusted client state only.
    static func needsAttention(_ rules: [String: Rule], kind: String, status: String?, submitted: Bool) -> Bool {
        switch rules[kind] {
        case .none: return false
        case .unsubmitted: return !submitted
        case .unsaved: return status != "saved"
        case .statuses(let list): return list.contains(status ?? "")
        }
    }
}

enum CloseBy: String, Sendable { case user, model }
struct DeckResult: Equatable { var result: String; var closed = 0; var remaining = 0 }
struct DeckCard: Equatable { var id: String; var attention: Bool; var trusted: Bool; var minimized = false }
struct DeckUndo { var by: CloseBy; var entries: [(card: DeckCard, index: Int)]; var maximized: String? }

/// The deck order and views; card payloads live in the store and are looked up by id.
struct CardDeck {
    private(set) var items: [DeckCard] = []
    private(set) var maximized: String?
    private(set) var suppressed: Set<String> = []
    private(set) var undoEntry: DeckUndo?
    var hardMax = CardRules.hardMax
    private func index(_ id: String) -> Int? { items.firstIndex { $0.id == id } }

    mutating func add(_ next: DeckCard, explicit: Bool = false) -> DeckResult {
        if let at = index(next.id) {
            var updated = next; updated.minimized = items[at].minimized; items[at] = updated
            if explicit { _ = restore(next.id) }
            return DeckResult(result: "updated")
        }
        if suppressed.contains(next.id), !explicit { return DeckResult(result: "suppressed") }
        if items.count >= hardMax, !next.trusted { return DeckResult(result: "full") }
        suppressed.remove(next.id)
        undoEntry = nil // a new card changes positions, so an older close can't be undone
        var added = next; added.minimized = false; items.append(added)
        // No card is ever closed automatically: older cards stay on the stage behind newer ones until the user closes them.
        return DeckResult(result: "added")
    }
    mutating func minimize(_ id: String) -> DeckResult {
        guard let at = index(id) else { return DeckResult(result: "not_found") }
        items[at].minimized = true
        if maximized == id { maximized = nil }
        return DeckResult(result: "ok")
    }
    mutating func restore(_ id: String) -> DeckResult {
        guard let at = index(id) else { return DeckResult(result: "not_found") }
        var card = items.remove(at: at); card.minimized = false; items.append(card)
        return DeckResult(result: "ok")
    }
    mutating func maximize(_ id: String) -> DeckResult {
        guard let at = index(id) else { return DeckResult(result: "not_found") }
        items[at].minimized = false; maximized = id
        return DeckResult(result: "ok")
    }
    mutating func unmaximize() -> DeckResult { maximized = nil; return DeckResult(result: "ok") }
    private mutating func remove(_ ids: [String], by: CloseBy) {
        let wasMaximized = maximized.flatMap { ids.contains($0) ? $0 : nil }
        let entries = ids.compactMap { id in index(id).map { (card: items[$0], index: $0) } }
        for entry in entries {
            items.removeAll { $0.id == entry.card.id }
            if entry.card.trusted { suppressed.insert(entry.card.id) }
            if maximized == entry.card.id { maximized = nil }
        }
        if !entries.isEmpty { undoEntry = DeckUndo(by: by, entries: entries, maximized: wasMaximized) }
    }
    mutating func close(_ id: String, by: CloseBy) -> DeckResult {
        guard let at = index(id) else { return DeckResult(result: "not_found") }
        if by == .model, items[at].attention { return DeckResult(result: "needs_user") }
        remove([id], by: by); return DeckResult(result: "closed")
    }
    mutating func closeAll(by: CloseBy) -> DeckResult {
        let ids = items.filter { !$0.attention }.map(\.id)
        remove(ids, by: by)
        return DeckResult(result: "ok", closed: ids.count, remaining: items.count)
    }
    mutating func minimizeAll() -> DeckResult { for at in items.indices { items[at].minimized = true }; maximized = nil; return DeckResult(result: "ok") }
    mutating func restoreAll() -> DeckResult { for at in items.indices { items[at].minimized = false }; return DeckResult(result: "ok") }
    mutating func undo(by: CloseBy) -> DeckResult {
        guard let entry = undoEntry, !(by == .model && entry.by != .model) else { return DeckResult(result: "nothing") }
        for item in entry.entries.sorted(by: { $0.index < $1.index }) where index(item.card.id) == nil {
            suppressed.remove(item.card.id)
            items.insert(item.card, at: min(item.index, items.count))
        }
        if let id = entry.maximized, maximized == nil, index(id) != nil { maximized = id }
        undoEntry = nil
        return DeckResult(result: "restored")
    }
    mutating func expireUndo() -> DeckResult { undoEntry = nil; return DeckResult(result: "ok") }
    mutating func reset() { items = []; maximized = nil; suppressed = []; undoEntry = nil }
    /// Account change or sign-out: empty the deck but keep trusted cards suppressed so late background updates can't resurrect them.
    mutating func clearAll() { let trusted = items.filter(\.trusted).map(\.id); reset(); suppressed.formUnion(trusted) }
}
/// manage_cards check/uncheck: the 1-based `item` the model gives, validated against the checklist and `maxItem` from card-tool.json.
enum ChecklistItem {
    /// The zero-based index, or nil when `item` isn't a whole number from 1 to the checklist's size (and `maxItem`).
    static func index(_ item: Any?, count: Int, maxItem: Int) -> Int? {
        guard let number = item as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(), number.doubleValue.isFinite, number.doubleValue == number.doubleValue.rounded() else { return nil }
        let value = number.intValue
        return value >= 1 && value <= min(count, maxItem) ? value - 1 : nil
    }
}
