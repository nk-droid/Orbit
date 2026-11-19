import Foundation

/// Pure card stage layout (spec: .kiro/specs/card-layout/design.md), replayed from shared/fixtures/card-layout.json by scripts/check-card-layout.swift. Units are points.
struct LayoutSettings: @unchecked Sendable { // immutable after init
    let root: [String: Any]
    init(root: [String: Any]) { self.root = root }
    /// card-layout.json, bundled as CardLayout.json.
    static let shared: LayoutSettings = {
        if let url = Bundle.main.url(forResource: "CardLayout", withExtension: "json"), let data = try? Data(contentsOf: url), let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any] { return LayoutSettings(root: value) }
        return LayoutSettings(root: [:])
    }()
    func num(_ path: String...) -> Double {
        var value: Any? = root
        for key in path { value = (value as? [String: Any])?[key] }
        return (value as? NSNumber)?.doubleValue ?? 0
    }
    func slots(_ name: String) -> [String] { ((root["slots"] as? [String: Any])?[name] as? [String]) ?? [] }
}

struct StageBox: Equatable {
    var x: Int, y: Int, w: Int, h: Int
    func intersects(_ o: StageBox) -> Bool { x < o.x + o.w && o.x < x + w && y < o.y + o.h && o.y < y + h }
}
struct OrbPlace: Equatable { var x: Int, y: Int, size: Int, mode: String }
struct CardPlacement: Equatable, Identifiable { var id: String; var slot: Int; var z: Int; var covered: Bool; var hidden: Bool; var rect: StageBox? }
struct LayoutState: Equatable { var cls: String; var orb: OrbPlace; var zone: StageBox; var contentHeight: Int; var maximized: String?; var placements: [CardPlacement] }

struct CardLayout {
    private struct Entry { var attention: Bool; var recency: Int; var slot: Int }
    private var cards: [String: Entry] = [:]
    private var counter = 0
    private var maxId: String?
    private(set) var w: Int, h: Int
    private(set) var cls: String
    let config: LayoutSettings

    init(width: Int = 360, height: Int = 640, config: LayoutSettings = .shared) {
        w = width; h = height; self.config = config; cls = Self.classify(width, height, config)
    }
    private static func rnd(_ v: Double) -> Int { Int(floor(v + 0.5)) }
    private static func clamp(_ low: Double, _ v: Double, _ high: Double) -> Double { max(low, min(high, v)) }
    private static func rect(_ x: Double, _ y: Double, _ w: Double, _ h: Double) -> StageBox { StageBox(x: rnd(x), y: rnd(y), w: rnd(w), h: rnd(h)) }
    private static func orbSize(_ h: Int, _ c: LayoutSettings) -> Double { clamp(c.num("orb", "min"), c.num("orb", "fraction") * Double(h), c.num("orb", "max")) }
    private static func fits(_ w: Int, _ h: Int, _ name: String, _ c: LayoutSettings) -> Bool {
        var d = orbSize(h, c)
        if name == "L2", Double(w) < c.num("orb", "narrowLWidth") { d = min(d, c.num("orb", "narrowL")) }
        return Double(w) >= d + 2 * c.num("zone", "side") + 2 * (c.num("card", "minWidth", name) + c.num("card", "gap") + c.num("card", "margin"))
    }
    static func classify(_ w: Int, _ h: Int, _ c: LayoutSettings = .shared) -> String {
        if Double(h) < c.num("classes", "shortHeight"), fits(w, h, "L1", c) { return "L1" }
        if Double(w) < c.num("classes", "mWidth") { return "S" }
        if Double(w) < c.num("classes", "lWidth") { return "M" }
        return Double(w) >= c.num("classes", "xlWidth") && Double(h) >= c.num("classes", "xlHeight") ? "XL3" : "L2"
    }

    private func slotCount() -> Int { config.slots(cls).count }
    private func peekMax() -> Int { Int(cls == "S" ? config.num("peek", "sMax") : config.num("peek", "max")) }
    private func stack(_ slot: Int) -> [String] { cards.filter { $0.value.slot == slot }.sorted { $0.value.recency < $1.value.recency }.map(\.key) }
    private func chooseSlot() -> Int {
        let count = slotCount()
        for slot in 0..<count where stack(slot).isEmpty { return slot }
        let stacks = (0..<count).map { (slot: $0, ids: stack($0)) }
        let calm = stacks.filter { entry in entry.ids.filter { cards[$0]!.attention }.count < peekMax() }
        let pool = calm.isEmpty ? stacks : calm
        func key(_ entry: (slot: Int, ids: [String])) -> [Int] { let top = cards[entry.ids.last!]!; return [top.attention ? 1 : 0, top.recency, entry.slot] }
        return pool.min { a, b in key(a).lexicographicallyPrecedes(key(b)) }!.slot
    }
    mutating func add(_ id: String, attention: Bool, explicit: Bool = false) {
        if cards[id] != nil { cards[id]!.attention = attention; if explicit { raise(id) }; return }
        counter += 1
        cards[id] = Entry(attention: attention, recency: counter, slot: -1)
        cards[id]!.slot = chooseSlot()
    }
    func has(_ id: String) -> Bool { cards[id] != nil }
    func ids() -> [String] { Array(cards.keys) }
    mutating func remove(_ id: String) { cards[id] = nil; if maxId == id { maxId = nil } }
    mutating func raise(_ id: String) { if cards[id] != nil { counter += 1; cards[id]!.recency = counter } }
    mutating func setAttention(_ id: String, _ attention: Bool) { if cards[id] != nil { cards[id]!.attention = attention } }
    mutating func maximize(_ id: String?) { maxId = id.flatMap { cards[$0] != nil ? $0 : nil } }
    mutating func resize(_ width: Int, _ height: Int) {
        w = width; h = height
        let next = Self.classify(width, height, config)
        if next == cls { return }
        cls = next // a new class reassigns every card by recency, oldest first
        let order = cards.keys.sorted { cards[$0]!.recency < cards[$1]!.recency }
        for id in order { cards[id]!.slot = -1 }
        for id in order { cards[id]!.slot = chooseSlot() }
    }

    private func orb() -> OrbPlace {
        let dockedTop = config.num("orb", "dockedTop"), docked = config.num("orb", "docked")
        if maxId != nil || (cls == "S" && !cards.isEmpty) { return OrbPlace(x: Self.rnd(Double(w) / 2), y: Self.rnd(dockedTop + docked / 2), size: Int(docked), mode: "docked") }
        var d = Self.orbSize(h, config)
        if cls == "M" { d = min(d, config.num("orb", "mMax")); return OrbPlace(x: Self.rnd(Double(w) / 2), y: Self.rnd(config.num("orb", "mTop") + d / 2), size: Self.rnd(d), mode: "upper") }
        if cls == "L2", Double(w) < config.num("orb", "narrowLWidth") { d = min(d, config.num("orb", "narrowL")) }
        return OrbPlace(x: Self.rnd(Double(w) / 2), y: Self.rnd(Double(h) / 2), size: Self.rnd(d), mode: "center")
    }
    private func zone(_ orb: OrbPlace) -> StageBox {
        let side = config.num("zone", "side"), d = Double(orb.size)
        if orb.mode == "docked" { return StageBox(x: Self.rnd(Double(w) / 2 - d / 2 - side), y: Int(config.num("orb", "dockedTop")), w: Self.rnd(d + 2 * side), h: orb.size) }
        let text = orb.mode == "upper" ? config.num("zone", "mTextHeight") : config.num("zone", "textHeight")
        return StageBox(x: Self.rnd(Double(w) / 2 - d / 2 - side), y: Self.rnd(Double(orb.y) - d / 2), w: Self.rnd(d + 2 * side), h: Self.rnd(d + text))
    }
    private func boxes(_ zone: StageBox) -> (boxes: [StageBox], content: Int) {
        let width = Double(w), height = Double(h), names = config.slots(cls)
        func k(_ key: String) -> Double { config.num("card", key) }
        if cls == "S" {
            let top = config.num("orb", "dockedTop") + config.num("orb", "docked") + config.num("s", "gapBelowOrb"), m = config.num("s", "margin")
            return ([Self.rect(m, top, width - 2 * m, max(0, height - top - m))], h)
        }
        if cls == "M" {
            let m = config.num("m", "margin"), gap = config.num("m", "columnGap"), cw = (width - 2 * m - gap) / 2
            let ch = Self.clamp(config.num("rows", "M", "min"), config.num("rows", "M", "fraction") * height, config.num("rows", "M", "max"))
            let y0 = Double(zone.y + zone.h) + k("rowGap")
            let list = names.map { name -> StageBox in
                let col = name.hasPrefix("col1") ? 0.0 : 1.0, row = name.hasSuffix("row1") ? 0.0 : 1.0
                return Self.rect(m + col * (cw + gap), y0 + row * (ch + k("rowGap")), cw, ch)
            }
            return (list, max(h, Self.rnd(y0 + 2 * ch + k("rowGap") + m)))
        }
        let half = Double(zone.w) / 2, avail = width / 2 - half - k("gap") - k("margin")
        let cw = min(Self.clamp(config.num("card", "minWidth", cls), k("fraction") * width, k("maxWidth")), avail)
        let left = width / 2 - half - k("gap") - cw, right = width / 2 + half + k("gap")
        let ch: Double; let ys: [String: Double]
        switch cls {
        case "XL3":
            ch = Self.clamp(config.num("rows", "XL3", "min"), config.num("rows", "XL3", "fraction") * height, config.num("rows", "XL3", "max"))
            let top = (height - (3 * ch + 2 * k("rowGap"))) / 2
            ys = ["upper": top, "middle": top + ch + k("rowGap"), "lower": top + 2 * (ch + k("rowGap"))]
        case "L2":
            ch = min(config.num("rows", "L2", "fraction") * height, config.num("rows", "L2", "max"))
            let top = (height - (2 * ch + k("rowGap"))) / 2
            ys = ["upper": top, "lower": top + ch + k("rowGap")]
        default:
            ch = config.num("rows", "L1", "fraction") * height; ys = ["row": (height - ch) / 2]
        }
        return (names.map { name in
            let parts = name.split(separator: "-").map(String.init)
            return Self.rect(parts[0] == "left" ? left : right, ys[parts.count > 1 ? parts[1] : "row"]!, cw, ch)
        }, h)
    }

    func state() -> LayoutState {
        let orb = orb(), zone = zone(orb), (boxes, content) = boxes(zone)
        let order = cards.keys.sorted { cards[$0]!.recency < cards[$1]!.recency }
        var z: [String: Int] = [:]; for (n, id) in order.enumerated() { z[id] = n + 1 }
        var placements: [CardPlacement] = []
        if let maxId {
            let top = config.num("orb", "dockedTop") + config.num("orb", "docked") + config.num("s", "gapBelowOrb")
            let m = cls == "S" ? config.num("s", "margin") : config.num("card", "margin")
            let full = Self.rect(m, top, Double(w) - 2 * m, max(0, Double(h) - top - m))
            for id in order { let shown = id == maxId; placements.append(CardPlacement(id: id, slot: cards[id]!.slot, z: z[id]!, covered: false, hidden: !shown, rect: shown ? full : nil)) }
        } else {
            let strip = Int(cls == "S" ? config.num("peek", "sStrip") : config.num("peek", "strip"))
            for (slot, box) in boxes.enumerated() {
                let ids = stack(slot); if ids.isEmpty { continue }
                let covered = Array(ids.dropLast())
                let attention = covered.filter { cards[$0]!.attention }.sorted { cards[$0]!.recency > cards[$1]!.recency }
                let others = covered.filter { !cards[$0]!.attention }.sorted { cards[$0]!.recency > cards[$1]!.recency }
                let chosen = Array((attention + others).prefix(peekMax()))
                let shown = chosen.sorted { cards[$0]!.recency < cards[$1]!.recency }
                for (n, id) in shown.enumerated() { placements.append(CardPlacement(id: id, slot: slot, z: z[id]!, covered: true, hidden: false, rect: StageBox(x: box.x, y: box.y + strip * n, w: box.w, h: strip))) }
                for id in covered where !chosen.contains(id) { placements.append(CardPlacement(id: id, slot: slot, z: z[id]!, covered: true, hidden: true, rect: nil)) }
                let top = ids.last!, p = shown.count
                placements.append(CardPlacement(id: top, slot: slot, z: z[top]!, covered: false, hidden: false, rect: StageBox(x: box.x, y: box.y + strip * p, w: box.w, h: max(0, box.h - strip * p))))
            }
        }
        return LayoutState(cls: cls, orb: orb, zone: zone, contentHeight: content, maximized: maxId, placements: placements.sorted { $0.z < $1.z })
    }
}
