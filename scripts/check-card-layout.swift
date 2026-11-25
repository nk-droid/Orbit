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
            CardPlacement(id: $0["id"] as! String, slot: $0["slot"] as! Int, z: $0["z"] as! Int, level: $0["level"] as! Int, moved: $0["moved"] as! Bool, hidden: $0["hidden"] as! Bool, rect: box($0["rect"]))
        }
        precondition(actual.placements == placements, "\(label) placements")
    }
    static func apply(_ layout: inout CardLayout, _ step: [String: Any]) {
        let id = step["id"] as? String ?? ""
        switch step["op"] as! String {
        case "add": layout.add(id, attention: step["attention"] as? Bool ?? false, explicit: step["explicit"] as? Bool ?? false)
        case "remove": layout.remove(id)
        case "raise": layout.raise(id)
        case "move": layout.move(id, x: (step["x"] as! NSNumber).doubleValue, y: (step["y"] as! NSNumber).doubleValue)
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
        // Seeded random property: every card is a full, independent card; slotted cards stay out of the orb zone; all stay inside the stage; the newest is on top; a dragged card stays where it was dropped.
        var generator = SplitMix(seed: 20261119)
        let sizes = [(1440, 800), (1920, 1000), (1280, 760), (1100, 700), (900, 600), (820, 1030), (700, 900), (390, 720), (844, 350), (1440, 500)]
        var drags = 0
        for _ in 0..<200 {
            let (w, h) = sizes.randomElement(using: &generator)!
            var layout = CardLayout(width: w, height: h, config: config); var live: [String: Bool] = [:]
            for _ in 0..<30 {
                let ids = Array(live.keys), op = Int.random(in: 0..<11, using: &generator)
                var dragged: (id: String, x: Int, y: Int)?
                if op < 5 || ids.isEmpty { let id = "k\(Int.random(in: 0..<40, using: &generator))"; if live[id] == nil { let attention = Int.random(in: 0..<5, using: &generator) == 0; layout.add(id, attention: attention); live[id] = attention } }
                else if op < 7 { let id = ids.randomElement(using: &generator)!; layout.remove(id); live[id] = nil }
                else if op == 7 { layout.raise(ids.randomElement(using: &generator)!) }
                else if op == 8 { let size = sizes.randomElement(using: &generator)!; layout.resize(size.0, size.1) }
                else if op == 9 { layout.maximize(Bool.random(using: &generator) ? ids.randomElement(using: &generator) : nil) }
                else { let d = (id: ids.randomElement(using: &generator)!, x: Int.random(in: 0..<layout.w, using: &generator), y: Int.random(in: 0..<layout.h, using: &generator)); layout.move(d.id, x: Double(d.x), y: Double(d.y)); dragged = d; drags += 1 }
                let state = layout.state()
                for p in state.placements { if let rect = p.rect {
                    if !p.moved { precondition(!rect.intersects(state.zone), "\(state.cls): \(p.id) overlaps the orb zone") }
                    precondition(rect.x >= 0 && rect.y >= 0 && rect.x + rect.w <= layout.w && rect.y + rect.h <= state.contentHeight, "\(state.cls): \(p.id) is outside the stage")
                } }
                if let top = state.placements.last { precondition(top.z == state.placements.map(\.z).max(), "z-order follows recency") }
                if state.maximized == nil {
                    let shown = state.placements.compactMap(\.rect)
                    precondition(shown.count == state.placements.count, "every card is on the stage")
                    let tallest = shown.map(\.h).max() ?? 0
                    if state.cls == "S" { precondition(shown.allSatisfy { $0.h * 2 >= tallest - 1 }, "S: a later card is at most half a box shorter, never a strip") }
                    else { precondition(Set(shown.map { "\($0.w)x\($0.h)" }).count <= 1, "every card is a full card of the same size, never a strip") }
                    if let d = dragged, let p = state.placements.first(where: { $0.id == d.id }), let r = p.rect {
                        precondition(p.moved && p.slot == -1 && p.z == state.placements.count, "a dragged card leaves its slot and comes to the front")
                        precondition(r.x == min(d.x, max(0, layout.w - r.w)) && r.y == min(d.y, max(0, state.contentHeight - r.h)), "a dragged card stays where it was dropped")
                    }
                }
            }
        }
        precondition(drags > 100, "the random run exercised dragging")
        for (w, h) in [(1440, 800), (1024, 700), (844, 350)] {
            var layout = CardLayout(width: w, height: h, config: config); layout.add("r", attention: false); layout.add("l", attention: false)
            let p = layout.state().placements
            precondition(p[1].rect!.x == 24 && p[0].rect!.x + p[0].rect!.w == w - 24, "\(w)×\(h): cards sit at the screen edges")
        }
        for (w, h) in [(1920, 1000), (1440, 800), (1280, 760), (1024, 700), (900, 600)] {
            var layout = CardLayout(width: w, height: h, config: config); for i in 1...5 { layout.add("q\(i)", attention: false) }
            let rects = layout.state().placements.map { $0.rect! }, four = Array(rects.prefix(4))
            for a in 0..<4 { for b in (a + 1)..<4 { precondition(!four[a].intersects(four[b]), "\(w)×\(h): four cards fit without overlapping") } }
            precondition(four.filter { $0.x + $0.w / 2 < w / 2 }.count == 2 && four.contains { $0.intersects(rects[4]) }, "\(w)×\(h): two per side, the fifth overlays")
        }
        // A drop at NaN, infinity or a huge number must not trap on the Double → Int conversion; the card ends up inside the stage.
        for bad in [Double.nan, .infinity, -.infinity, 1e30, -1e30, Double.greatestFiniteMagnitude] {
            for (w, h) in [(1280, 800), (390, 844)] {
                var layout = CardLayout(width: w, height: h, config: config); layout.add("a", attention: false); layout.add("b", attention: false)
                layout.move("a", x: bad, y: bad); layout.move("b", x: bad, y: 5)
                let state = layout.state()
                for placement in state.placements where placement.moved {
                    guard let rect = placement.rect else { preconditionFailure("\(w)×\(h): moved card \(placement.id) has no rect for \(bad)") }
                    precondition(rect.x >= 0 && rect.y >= 0, "\(w)×\(h): moved card \(placement.id) inside the stage for \(bad)")
                }
            }
        }
        // W4: on a phone at most 4 older header strips show, so the front card keeps at least 60% of the height however many cards pile up.
        for (w, h) in [(393, 852), (390, 844), (360, 640), (430, 932)] {
            var layout = CardLayout(width: w, height: h, config: config)
            for n in 1...12 { layout.add("c\(n)", attention: false) }
            let rects = layout.state().placements.compactMap(\.rect), full = rects.map(\.h).max()!
            precondition(layout.cls == "S" && rects.count == 12, "\(w)×\(h) is a phone layout with 12 cards")
            precondition(rects.allSatisfy { Double($0.h) >= 0.6 * Double(full) }, "\(w)×\(h): every card, including the newest, keeps at least 60% of the height")
            precondition(Set(rects.map(\.y)).count <= CardLayout.maxStrips + 1, "\(w)×\(h): at most \(CardLayout.maxStrips) strips plus the first card")
        }
        print("ORBIT_CARD_LAYOUT_CHECK success: Swift replay of \((fixture["viewports"] as! [Any]).count) viewports, \(sequences.count) shared sequences and 200 seeded random layouts with \(drags) drags passed (independent full cards at the screen edges, dragged cards stay put).")
    }
}

struct SplitMix: RandomNumberGenerator {
    var state: UInt64
    init(seed: UInt64) { state = seed }
    mutating func next() -> UInt64 { state &+= 0x9E3779B97F4A7C15; var z = state; z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9; z = (z ^ (z >> 27)) &* 0x94D049BB133111EB; return z ^ (z >> 31) }
}
