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
struct CardPlacement: Equatable, Identifiable { var id: String; var slot: Int; var z: Int; var level: Int; var moved: Bool; var hidden: Bool; var rect: StageBox? }
struct LayoutState: Equatable { var cls: String; var orb: OrbPlace; var zone: StageBox; var contentHeight: Int; var maximized: String?; var placements: [CardPlacement] }
/// Independent cards: each card is a full card. Cards pop out of the orb into slots at the far left and right edges; when every slot is taken a new card is cascaded from a slot; a card dragged by its header keeps its dropped position and gives up its slot.
struct CardLayout {
    private struct Entry { var attention: Bool; var recency: Int; var slot: Int; var level: Int; var pos: (x: Int, y: Int)? }
    /// Where a cascaded card may sit; direction +1 shifts right.
    private struct Lane { var xmin: Int, xmax: Int, ymin: Int, ymax: Int, direction: Int }
    private var cards: [String: Entry] = [:]
    private var counter = 0
    private var maxId: String?
    private(set) var w: Int, h: Int
    private(set) var cls: String
    let config: LayoutSettings
    init(width: Int = 360, height: Int = 640, config: LayoutSettings = .shared) {
        w = width; h = height; self.config = config; cls = Self.classify(width, height, config)
    }
    /// Rounds half up. NaN counts as 0 and infinities and huge values are clamped to ±1e9, so the Int conversion can't trap (a dragged card's position is clamped to the stage later).
    private static func rnd(_ v: Double) -> Int { v.isFinite ? Int(floor(max(-1e9, min(1e9, v)) + 0.5)) : (v.isNaN ? 0 : (v < 0 ? -1_000_000_000 : 1_000_000_000)) }
    private static func clamp(_ low: Double, _ v: Double, _ high: Double) -> Double { max(low, min(high, v)) }
    private static func clampInt(_ low: Int, _ v: Int, _ high: Int) -> Int { max(low, min(high, v)) }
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
    private func stack(_ slot: Int) -> [String] { cards.filter { $0.value.pos == nil && $0.value.slot == slot }.sorted { $0.value.recency < $1.value.recency }.map(\.key) }
    /// A free slot first. Otherwise the slot whose front card is calmest, then oldest, at its lowest free cascade level.
    private func choosePlace() -> (slot: Int, level: Int) {
        let count = slotCount()
        for slot in 0..<count where stack(slot).isEmpty { return (slot, 0) }
        func key(_ slot: Int) -> [Int] { let top = cards[stack(slot).last!]!; return [top.attention ? 1 : 0, top.recency, slot] }
        let slot = (0..<count).min { key($0).lexicographicallyPrecedes(key($1)) }!
        let used = Set(stack(slot).map { cards[$0]!.level })
        var level = 0
        while used.contains(level) { level += 1 }
        return (slot, level)
    }
    private mutating func place(_ id: String) { let (slot, level) = choosePlace(); cards[id]!.slot = slot; cards[id]!.level = level }
    mutating func add(_ id: String, attention: Bool, explicit: Bool = false) {
        if cards[id] != nil { cards[id]!.attention = attention; if explicit { raise(id) }; return }
        counter += 1
        cards[id] = Entry(attention: attention, recency: counter, slot: -1, level: 0, pos: nil)
        place(id)
    }
    func has(_ id: String) -> Bool { cards[id] != nil }
    func ids() -> [String] { Array(cards.keys) }
    mutating func remove(_ id: String) { cards[id] = nil; if maxId == id { maxId = nil } }
    mutating func raise(_ id: String) { if cards[id] != nil { counter += 1; cards[id]!.recency = counter } }
    /// The user dropped a card dragged by its header: it keeps that top-left corner, leaves its slot and comes to the front.
    mutating func move(_ id: String, x: Double, y: Double) {
        guard cards[id] != nil else { return }
        cards[id]!.pos = (Self.rnd(x), Self.rnd(y)); cards[id]!.slot = -1; cards[id]!.level = 0
        raise(id)
    }
    mutating func setAttention(_ id: String, _ attention: Bool) { if cards[id] != nil { cards[id]!.attention = attention } }
    mutating func maximize(_ id: String?) { maxId = id.flatMap { cards[$0] != nil ? $0 : nil } }
    mutating func resize(_ width: Int, _ height: Int) {
        w = width; h = height
        let next = Self.classify(width, height, config)
        if next == cls { return }
        cls = next // a new class reassigns every slotted card by recency, oldest first; dragged cards keep their place
        let order = cards.keys.filter { cards[$0]!.pos == nil }.sorted { cards[$0]!.recency < cards[$1]!.recency }
        for id in order { cards[id]!.slot = -1 }
        for id in order { place(id) }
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
    private func slots(_ zone: StageBox) -> (slots: [(box: StageBox, lane: Lane)], content: Int) {
        let width = Double(w), height = Double(h), names = config.slots(cls)
        func k(_ key: String) -> Double { config.num("card", key) }
        if cls == "S" {
            let top = config.num("orb", "dockedTop") + config.num("orb", "docked") + config.num("s", "gapBelowOrb"), m = config.num("s", "margin")
            let box = Self.rect(m, top, width - 2 * m, max(0, height - top - m))
            return ([(box, Lane(xmin: box.x, xmax: box.x, ymin: box.y, ymax: box.y, direction: 1))], h)
        }
        if cls == "M" {
            let m = config.num("m", "margin"), gap = config.num("m", "columnGap"), cw = (width - 2 * m - gap) / 2
            let ch = Self.clamp(config.num("rows", "M", "min"), config.num("rows", "M", "fraction") * height, config.num("rows", "M", "max"))
            let y0 = Double(zone.y + zone.h) + k("rowGap")
            let content = max(h, Self.rnd(y0 + 2 * ch + k("rowGap") + m)), mi = Int(m)
            let list = names.map { name -> (box: StageBox, lane: Lane) in
                let col = name.hasPrefix("col1") ? 0 : 1, row = name.hasSuffix("row1") ? 0.0 : 1.0
                let box = Self.rect(m + Double(col) * (cw + gap), y0 + row * (ch + k("rowGap")), cw, ch)
                let ymin = Self.rnd(y0), ymax = max(box.y, content - mi - box.h)
                let lane = col == 0 ? Lane(xmin: box.x, xmax: max(box.x, w - mi - box.w), ymin: ymin, ymax: ymax, direction: 1) : Lane(xmin: min(box.x, mi), xmax: box.x, ymin: ymin, ymax: ymax, direction: -1)
                return (box, lane)
            }
            return (list, content)
        }
        let half = Double(zone.w) / 2, avail = width / 2 - half - k("gap") - k("margin")
        let cw = Double(Self.rnd(min(Self.clamp(config.num("card", "minWidth", cls), k("fraction") * width, k("maxWidth")), avail))) // whole units, so both edge margins are exact
        let left = k("margin"), right = width - k("margin") - cw // the far edges of the screen
        let ch: Double; let ys: [String: Double]
        switch cls {
        case "XL3", "L2": // two big cards per side, upper and lower
            ch = min(config.num("rows", cls, "fraction") * height, config.num("rows", cls, "max"))
            let top = (height - (2 * ch + k("rowGap"))) / 2
            ys = ["upper": top, "lower": top + ch + k("rowGap")]
        default:
            ch = config.num("rows", "L1", "fraction") * height; ys = ["row": (height - ch) / 2]
        }
        let margin = Int(k("margin")), gap = Int(k("gap"))
        return (names.map { name in
            let parts = name.split(separator: "-").map(String.init)
            let box = Self.rect(parts[0] == "left" ? left : right, ys[parts.count > 1 ? parts[1] : "row"]!, cw, ch)
            let ymin = min(box.y, margin), ymax = max(box.y, h - margin - box.h)
            let lane = parts[0] == "left" ? Lane(xmin: box.x, xmax: max(box.x, zone.x - gap - box.w), ymin: ymin, ymax: ymax, direction: 1) : Lane(xmin: min(box.x, zone.x + zone.w + gap), xmax: box.x, ymin: ymin, ymax: ymax, direction: -1)
            return (box, lane)
        }, h)
    }
    /// A phone shows at most this many older header strips; deeper cards sit under the last strip so the front card keeps at least 60% of the height.
    static let maxStrips = 4
    /// Level n is offset n steps toward the orb and down (up when there is no room below), clamped to the lane.
    private func cascade(_ box: StageBox, _ lane: Lane, _ level: Int) -> StageBox {
        if level == 0 { return box }
        if cls == "S" { let off = min(Int(config.num("cascade", "step")) * min(level, Self.maxStrips), box.h * 2 / 5); return StageBox(x: box.x, y: box.y + off, w: box.w, h: box.h - off) } // a phone: later cards start lower, every header stays visible
        let step = Int(config.num("cascade", "step")) * level
        var y = box.y + step
        if y > lane.ymax { y = box.y - step }
        return StageBox(x: Self.clampInt(lane.xmin, box.x + lane.direction * step, lane.xmax), y: Self.clampInt(lane.ymin, y, lane.ymax), w: box.w, h: box.h)
    }
    func state() -> LayoutState {
        let orb = orb(), zone = zone(orb), (slots, content) = slots(zone)
        let order = cards.keys.sorted { cards[$0]!.recency < cards[$1]!.recency }
        var z: [String: Int] = [:]; for (n, id) in order.enumerated() { z[id] = n + 1 }
        func entry(_ id: String, _ hidden: Bool, _ rect: StageBox?) -> CardPlacement { let c = cards[id]!; return CardPlacement(id: id, slot: c.slot, z: z[id]!, level: c.level, moved: c.pos != nil, hidden: hidden, rect: rect) }
        var placements: [CardPlacement]
        if let maxId {
            let top = config.num("orb", "dockedTop") + config.num("orb", "docked") + config.num("s", "gapBelowOrb")
            let m = cls == "S" ? config.num("s", "margin") : config.num("card", "margin")
            let full = Self.rect(m, top, Double(w) - 2 * m, max(0, Double(h) - top - m))
            placements = order.map { entry($0, $0 != maxId, $0 == maxId ? full : nil) }
        } else {
            let size = slots[0].box
            placements = order.map { id in
                let c = cards[id]!
                if let pos = c.pos { return entry(id, false, StageBox(x: Self.clampInt(0, pos.x, max(0, w - size.w)), y: Self.clampInt(0, pos.y, max(0, content - size.h)), w: size.w, h: size.h)) }
                let slot = slots[c.slot]
                return entry(id, false, cascade(slot.box, slot.lane, c.level))
            }
        }
        return LayoutState(cls: cls, orb: orb, zone: zone, contentHeight: content, maximized: maxId, placements: placements)
    }
}
