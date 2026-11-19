// Compile with frontends/macos/Orbit/Features/Cards/CardLayout.swift and run from the repo root:
// swiftc -parse-as-library frontends/macos/Orbit/Features/Cards/CardLayout.swift scripts/check-card-layout.swift -o .cache/check-card-layout
import Foundation

@main struct CheckCardLayout {
    static func load(_ path: String) -> [String: Any] { (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any] }
    static func box(_ value: Any?) -> StageBox? {
        guard let v = value as? [String: Any] else { return nil }
        return StageBox(x: v["x"] as! Int, y: v["y"] as! Int, w: v["w"] as! Int, h: v["h"] as! Int)
    }
    static func check(_ label: String, _ actual: LayoutState, _ expected: [String: Any]) {
        precondition(actual.cls == expected["class"] as! String, "\(label) class \(actual.cls)")
        let orb = expected["orb"] as! [String: Any]
        precondition(actual.orb == OrbPlace(x: orb["x"] as! Int, y: orb["y"] as! Int, size: orb["size"] as! Int, mode: orb["mode"] as! String), "\(label) orb \(actual.orb)")
        precondition(actual.zone == box(expected["zone"]), "\(label) zone")
        precondition(actual.contentHeight == expected["contentHeight"] as! Int, "\(label) content height")
        precondition(actual.maximized == expected["maximized"] as? String, "\(label) maximized")
        let placements = (expected["placements"] as! [[String: Any]]).map {
            CardPlacement(id: $0["id"] as! String, slot: $0["slot"] as! Int, z: $0["z"] as! Int, covered: $0["covered"] as! Bool, hidden: $0["hidden"] as! Bool, rect: box($0["rect"]))
        }
        precondition(actual.placements == placements, "\(label) placements")
    }
    static func apply(_ layout: inout CardLayout, _ step: [String: Any]) {
        let id = step["id"] as? String ?? ""
        switch step["op"] as! String {
        case "add": layout.add(id, attention: step["attention"] as? Bool ?? false, explicit: step["explicit"] as? Bool ?? false)
        case "remove": layout.remove(id)
        case "raise": layout.raise(id)
        case "attention": layout.setAttention(id, step["value"] as! Bool)
        case "resize": layout.resize(step["w"] as! Int, step["h"] as! Int)
        default: layout.maximize(step["id"] as? String)
        }
    }
    static func main() throws {
        let config = LayoutSettings(root: load("shared/config/card-layout.json"))
        let fixture = load("shared/fixtures/card-layout.json")
        for viewport in fixture["viewports"] as! [[String: Any]] {
            let w = viewport["w"] as! Int, h = viewport["h"] as! Int
            check("\(w)×\(h)", CardLayout(width: w, height: h, config: config).state(), viewport["state"] as! [String: Any])
        }
        let sequences = fixture["sequences"] as! [[String: Any]]
        precondition(sequences.count >= 15)
        for sequence in sequences {
            var layout = CardLayout(width: sequence["w"] as! Int, height: sequence["h"] as! Int, config: config)
            for (index, step) in (sequence["steps"] as! [[String: Any]]).enumerated() {
                apply(&layout, step); check("\(sequence["name"] as! String) · step \(index + 1)", layout.state(), step["state"] as! [String: Any])
            }
        }
        // Seeded random property: cards stay out of the orb zone and inside the stage, the newest is on top, cards that need the user keep a strip.
        var generator = SplitMix(seed: 20261119)
        let sizes = [(1440, 800), (1920, 1000), (1280, 760), (1100, 700), (900, 600), (820, 1030), (700, 900), (390, 720), (844, 350), (1440, 500)]
        for _ in 0..<200 {
            let (w, h) = sizes.randomElement(using: &generator)!
            var layout = CardLayout(width: w, height: h, config: config); var live: [String: Bool] = [:]
            for _ in 0..<30 {
                let ids = Array(live.keys), op = Int.random(in: 0..<10, using: &generator)
                if op < 5 || ids.isEmpty { let id = "k\(Int.random(in: 0..<40, using: &generator))"; if live[id] == nil { let attention = Int.random(in: 0..<5, using: &generator) == 0; layout.add(id, attention: attention); live[id] = attention } }
                else if op < 7 { let id = ids.randomElement(using: &generator)!; layout.remove(id); live[id] = nil }
                else if op == 7 { layout.raise(ids.randomElement(using: &generator)!) }
                else if op == 8 { let size = sizes.randomElement(using: &generator)!; layout.resize(size.0, size.1) }
                else { layout.maximize(Bool.random(using: &generator) ? ids.randomElement(using: &generator) : nil) }
                let state = layout.state()
                for p in state.placements { if let rect = p.rect {
                    precondition(!rect.intersects(state.zone), "\(state.cls): \(p.id) overlaps the orb zone")
                    precondition(rect.x >= 0 && rect.y >= 0 && rect.x + rect.w <= layout.w && rect.y + rect.h <= state.contentHeight, "\(state.cls): \(p.id) is outside the stage")
                } }
                if let top = state.placements.last { precondition(top.z == state.placements.map(\.z).max(), "z-order follows recency") }
                if state.maximized == nil {
                    let peekMax = state.cls == "S" ? 4 : 3
                    for (id, attention) in live where attention {
                        let slot = state.placements.first { $0.id == id }!.slot
                        if state.placements.filter({ $0.slot == slot && $0.covered && live[$0.id] == true }).count <= peekMax { precondition(state.placements.first { $0.id == id }!.rect != nil, "a card that needs the user keeps a visible strip") }
                    }
                }
            }
        }
        print("ORBIT_CARD_LAYOUT_CHECK success: Swift replay of \((fixture["viewports"] as! [Any]).count) viewports, \(sequences.count) shared sequences and 200 seeded random layouts passed.")
    }
}

struct SplitMix: RandomNumberGenerator {
    var state: UInt64
    init(seed: UInt64) { state = seed }
    mutating func next() -> UInt64 { state &+= 0x9E3779B97F4A7C15; var z = state; z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9; z = (z ^ (z >> 27)) &* 0x94D049BB133111EB; return z ^ (z >> 31) }
}
