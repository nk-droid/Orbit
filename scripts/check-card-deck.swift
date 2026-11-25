// Compile with frontends/macos/Orbit/Features/Cards/CardDeck.swift and run from the repo root:
// swiftc -parse-as-library frontends/macos/Orbit/Features/Cards/CardDeck.swift scripts/check-card-deck.swift -o .cache/check-card-deck
import Foundation

@main struct CheckCardDeck {
    static func load(_ path: String) -> [String: Any] { (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any] }
    static func card(_ value: [String: Any]) -> DeckCard { DeckCard(id: value["id"] as! String, attention: value["attention"] as! Bool, trusted: value["trusted"] as! Bool) }
    static func by(_ value: Any?) -> CloseBy { (value as? String) == "model" ? .model : .user }
    static func apply(_ deck: inout CardDeck, _ step: [String: Any]) -> DeckResult {
        let id = step["id"] as? String ?? ""
        switch step["op"] as! String {
        case "add": return deck.add(card(step["card"] as! [String: Any]), explicit: step["explicit"] as? Bool ?? false)
        case "minimize": return deck.minimize(id)
        case "restore": return deck.restore(id)
        case "maximize": return deck.maximize(id)
        case "close": return deck.close(id, by: by(step["by"]))
        case "closeAll": return deck.closeAll(by: by(step["by"]))
        case "undo": return deck.undo(by: by(step["by"]))
        case "unmaximize": return deck.unmaximize()
        case "minimizeAll": return deck.minimizeAll()
        case "restoreAll": return deck.restoreAll()
        default: return deck.expireUndo()
        }
    }
    static func expected(_ value: [String: Any]) -> DeckResult { DeckResult(result: value["result"] as! String, closed: value["closed"] as? Int ?? 0, remaining: value["remaining"] as? Int ?? 0) }
    static func check(_ label: String, _ deck: CardDeck, _ state: [String: Any]) {
        let cards = state["cards"] as! [[String: Any]]
        precondition(cards.map { $0["id"] as! String } == deck.items.map(\.id), "\(label) cards")
        precondition(cards.map { $0["minimized"] as! Bool } == deck.items.map(\.minimized), "\(label) views")
        precondition(cards.map { $0["attention"] as! Bool } == deck.items.map(\.attention), "\(label) attention")
        precondition(state["maximized"] as? String == deck.maximized, "\(label) maximized")
        precondition((state["suppressed"] as! [String]) == deck.suppressed.sorted(), "\(label) suppressed")
        let undo = state["undo"] as? [String: Any]
        precondition(undo?["ids"] as? [String] == deck.undoEntry?.entries.map(\.card.id), "\(label) undo")
        precondition(undo?["by"] as? String == deck.undoEntry?.by.rawValue, "\(label) undo by")
    }
    static func main() throws {
        let fixture = load("shared/fixtures/card-deck.json")
        let tool = load("shared/config/card-tool.json")["manageCards"] as! [String: Any]
        let rules = try JSONDecoder().decode([String: CardRules.Rule].self, from: JSONSerialization.data(withJSONObject: tool["attention"]!))
        let sequences = fixture["sequences"] as! [[String: Any]]
        precondition(sequences.count >= 25)
        for sequence in sequences {
            var deck = CardDeck(); let name = sequence["name"] as! String
            for (index, step) in (sequence["steps"] as! [[String: Any]]).enumerated() {
                precondition(apply(&deck, step) == expected(step["expect"] as! [String: Any]), "\(name) · step \(index + 1)")
                check("\(name) · step \(index + 1)", deck, step["state"] as! [String: Any])
            }
        }
        for vector in fixture["attention"] as! [[String: Any]] {
            precondition(CardRules.needsAttention(rules, kind: vector["kind"] as! String, status: vector["status"] as? String, submitted: vector["submitted"] as? Bool ?? false) == vector["expect"] as! Bool, "\(vector)")
        }
        // Seeded random property: one maximized card at most, no card closed by an add, attention cards never model-closed, exact undo, generated cards capped.
        var generator = SplitMix(seed: 20261119)
        for _ in 0..<300 {
            var deck = CardDeck()
            for _ in 0..<40 {
                let target = deck.items.randomElement(using: &generator)?.id ?? "none", who: CloseBy = Bool.random(using: &generator) ? .user : .model
                let before = deck.items, beforeMaximized = deck.maximized, attention = Set(deck.items.filter(\.attention).map(\.id))
                let op = Int.random(in: 0..<10, using: &generator); var result = DeckResult(result: "")
                switch op {
                case 0..<4: result = deck.add(DeckCard(id: "k\(Int.random(in: 0..<30, using: &generator))", attention: Int.random(in: 0..<4, using: &generator) == 0, trusted: Bool.random(using: &generator)), explicit: Int.random(in: 0..<3, using: &generator) == 0)
                case 4: result = deck.minimize(target)
                case 5: result = deck.maximize(target)
                case 6:
                    result = deck.close(target, by: who)
                    if result.result == "closed" {
                        precondition(!(who == .model && attention.contains(target)))
                        precondition(deck.undo(by: .user).result == "restored" && deck.items == before && deck.maximized == beforeMaximized, "undo restores the exact deck")
                        _ = deck.close(target, by: who)
                    }
                case 7:
                    result = deck.closeAll(by: who)
                    precondition(attention.allSatisfy { id in deck.items.contains { $0.id == id } }, "close all keeps cards that need the user")
                case 8: result = deck.undo(by: who)
                default: result = Bool.random(using: &generator) ? deck.minimizeAll() : deck.restoreAll()
                }
                if op < 4 { precondition(before.allSatisfy { b in deck.items.contains { $0.id == b.id } }, "adding a card never closes another") }
                precondition(deck.maximized == nil || deck.items.contains { $0.id == deck.maximized })
                precondition(deck.items.filter { !$0.trusted }.count <= 16, "generated cards stop at the hard cap")
            }
        }
        // manage_cards check/uncheck: item is a 1-based whole number within the checklist and card-tool.json maxItem.
        let maxItem = tool["maxItem"] as! Int
        precondition(maxItem == 50 && (tool["actions"] as! [String]).contains("check") && (tool["actions"] as! [String]).contains("uncheck"), "check and uncheck are shared actions")
        precondition(ChecklistItem.index(1, count: 3, maxItem: maxItem) == 0 && ChecklistItem.index(3, count: 3, maxItem: maxItem) == 2, "1-based items")
        for bad: Any? in [0, -1, 4, 1.5, true, "2", NSNull(), nil] { precondition(ChecklistItem.index(bad, count: 3, maxItem: maxItem) == nil, "rejects \(String(describing: bad))") }
        // R10: 2 and 2.0 are accepted; 2.5, NaN, infinity, negatives, strings and Bool are not.
        precondition(ChecklistItem.index(2, count: 3, maxItem: maxItem) == 1 && ChecklistItem.index(2.0, count: 3, maxItem: maxItem) == 1 && ChecklistItem.index(NSNumber(value: 2.0), count: 3, maxItem: maxItem) == 1, "2 and 2.0")
        for bad: Any? in [2.5, Double.nan, Double.infinity, -Double.infinity, -2, -0.5, NSNumber(value: true), NSNumber(value: false), "2", "2.0", 1e30, [2] as [Int]] { precondition(ChecklistItem.index(bad, count: 3, maxItem: maxItem) == nil, "rejects \(String(describing: bad))") }
        precondition(ChecklistItem.index(51, count: 80, maxItem: maxItem) == nil && ChecklistItem.index(50, count: 80, maxItem: maxItem) == 49, "capped at maxItem")
        print("ORBIT_CARD_DECK_CHECK success: Swift replay of \(sequences.count) shared deck sequences, attention vectors, 300 seeded random runs and the check/uncheck item rules passed.")
    }
}

struct SplitMix: RandomNumberGenerator {
    var state: UInt64
    init(seed: UInt64) { state = seed }
    mutating func next() -> UInt64 { state &+= 0x9E3779B97F4A7C15; var z = state; z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9; z = (z ^ (z >> 27)) &* 0x94D049BB133111EB; return z ^ (z >> 31) }
}
