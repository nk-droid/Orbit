package com.orbit.app

import kotlinx.serialization.json.*
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min

/** Pure card stage layout (spec: .kiro/specs/card-layout/design.md), replayed from shared/fixtures/card-layout.json. Units are dp. */
object LayoutConfig {
    val root: JsonObject = Json.parseToJsonElement(BuildConfig.CARD_LAYOUT).jsonObject
    private fun obj(vararg path: String): JsonObject = path.fold(root) { value, key -> value.getValue(key).jsonObject }
    fun num(vararg path: String): Double = obj(*path.dropLast(1).toTypedArray()).getValue(path.last()).jsonPrimitive.double
    fun slots(name: String): List<String> = root.getValue("slots").jsonObject.getValue(name).jsonArray.map { it.jsonPrimitive.content }
    fun rows(name: String, key: String): Double = num("rows", name, key)
}

data class Box(val x: Int, val y: Int, val w: Int, val h: Int) {
    fun intersects(o: Box) = x < o.x + o.w && o.x < x + w && y < o.y + o.h && o.y < y + h
}
data class OrbPlace(val x: Int, val y: Int, val size: Int, val mode: String)
data class Placement(val id: String, val slot: Int, val z: Int, val level: Int, val moved: Boolean, val hidden: Boolean, val rect: Box?)
data class LayoutState(val cls: String, val orb: OrbPlace, val zone: Box, val contentHeight: Int, val maximized: String?, val placements: List<Placement>)
/** Independent cards: each card is a full card. Cards pop out of the orb into slots at the far left and right edges; when every slot is taken a new card is cascaded from a slot; a card dragged by its header keeps its dropped position and gives up its slot. */
class CardLayout(var w: Int = 360, var h: Int = 640) {
    private class Entry(var attention: Boolean, var recency: Int, var slot: Int, var level: Int = 0, var pos: Pair<Int, Int>? = null)
    /** Where a cascaded card may sit; direction +1 shifts right. */
    private data class Lane(val xmin: Int, val xmax: Int, val ymin: Int, val ymax: Int, val direction: Int)
    private val cards = linkedMapOf<String, Entry>()
    private var counter = 0
    private var maxId: String? = null
    var cls: String = classify(w, h); private set
    private fun slotCount() = LayoutConfig.slots(cls).size
    private fun stack(slot: Int) = cards.entries.filter { it.value.pos == null && it.value.slot == slot }.sortedBy { it.value.recency }.map { it.key }
    /** A free slot first. Otherwise the slot whose front card is calmest, then oldest, at its lowest free cascade level. */
    private fun choosePlace(): Pair<Int, Int> {
        val count = slotCount()
        for (slot in 0 until count) if (stack(slot).isEmpty()) return slot to 0
        val slot = (0 until count).minWithOrNull(compareBy<Int>({ if (cards.getValue(stack(it).last()).attention) 1 else 0 }, { cards.getValue(stack(it).last()).recency }, { it }))!!
        val used = stack(slot).map { cards.getValue(it).level }.toSet()
        var level = 0
        while (level in used) level++
        return slot to level
    }
    private fun place(id: String) { val (slot, level) = choosePlace(); cards.getValue(id).slot = slot; cards.getValue(id).level = level }
    fun add(id: String, attention: Boolean, explicit: Boolean = false) {
        cards[id]?.let { it.attention = attention; if (explicit) raise(id); return }
        cards[id] = Entry(attention, ++counter, -1)
        place(id)
    }
    fun has(id: String) = id in cards
    fun ids(): List<String> = cards.keys.toList()
    fun remove(id: String) { cards.remove(id); if (maxId == id) maxId = null }
    fun raise(id: String) { cards[id]?.recency = ++counter }
    /** The user dropped a card dragged by its header: it keeps that top-left corner, leaves its slot and comes to the front. */
    fun move(id: String, x: Double, y: Double) { val card = cards[id] ?: return; card.pos = rnd(x) to rnd(y); card.slot = -1; card.level = 0; raise(id) }
    fun setAttention(id: String, attention: Boolean) { cards[id]?.attention = attention }
    fun maximize(id: String?) { maxId = id?.takeIf { it in cards } }
    fun resize(width: Int, height: Int) {
        w = width; h = height
        val next = classify(width, height)
        if (next == cls) return
        cls = next // a new class reassigns every slotted card by recency, oldest first; dragged cards keep their place
        val order = cards.keys.filter { cards.getValue(it).pos == null }.sortedBy { cards.getValue(it).recency }
        order.forEach { cards.getValue(it).slot = -1 }
        order.forEach { place(it) }
    }
    private fun orb(): OrbPlace {
        val dockedTop = LayoutConfig.num("orb", "dockedTop"); val docked = LayoutConfig.num("orb", "docked")
        if (maxId != null || (cls == "S" && cards.isNotEmpty())) return OrbPlace(rnd(w / 2.0), rnd(dockedTop + docked / 2), docked.toInt(), "docked")
        var d = orbSize(h)
        if (cls == "M") { d = min(d, LayoutConfig.num("orb", "mMax")); return OrbPlace(rnd(w / 2.0), rnd(LayoutConfig.num("orb", "mTop") + d / 2), rnd(d), "upper") }
        if (cls == "L2" && w < LayoutConfig.num("orb", "narrowLWidth")) d = min(d, LayoutConfig.num("orb", "narrowL"))
        return OrbPlace(rnd(w / 2.0), rnd(h / 2.0), rnd(d), "center")
    }
    private fun zone(orb: OrbPlace): Box {
        val side = LayoutConfig.num("zone", "side"); val d = orb.size.toDouble()
        if (orb.mode == "docked") return Box(rnd(w / 2.0 - d / 2 - side), LayoutConfig.num("orb", "dockedTop").toInt(), rnd(d + 2 * side), orb.size)
        val text = if (orb.mode == "upper") LayoutConfig.num("zone", "mTextHeight") else LayoutConfig.num("zone", "textHeight")
        return Box(rnd(w / 2.0 - d / 2 - side), rnd(orb.y - d / 2), rnd(d + 2 * side), rnd(d + text))
    }
    private fun slots(zone: Box): Pair<List<Pair<Box, Lane>>, Int> {
        val k = { key: String -> LayoutConfig.num("card", key) }
        val names = LayoutConfig.slots(cls)
        val width = w.toDouble(); val height = h.toDouble()
        if (cls == "S") {
            val top = LayoutConfig.num("orb", "dockedTop") + LayoutConfig.num("orb", "docked") + LayoutConfig.num("s", "gapBelowOrb"); val m = LayoutConfig.num("s", "margin")
            val box = rect(m, top, width - 2 * m, max(0.0, height - top - m))
            return listOf(box to Lane(box.x, box.x, box.y, box.y, 1)) to h
        }
        if (cls == "M") {
            val m = LayoutConfig.num("m", "margin"); val gap = LayoutConfig.num("m", "columnGap"); val cw = (width - 2 * m - gap) / 2
            val ch = clamp(LayoutConfig.rows("M", "min"), LayoutConfig.rows("M", "fraction") * height, LayoutConfig.rows("M", "max"))
            val y0 = zone.y + zone.h + k("rowGap")
            val content = max(h, rnd(y0 + 2 * ch + k("rowGap") + m)); val mi = m.toInt()
            val list = names.map { name ->
                val col = if (name.startsWith("col1")) 0 else 1; val row = if (name.endsWith("row1")) 0 else 1
                val box = rect(m + col * (cw + gap), y0 + row * (ch + k("rowGap")), cw, ch)
                val ymin = rnd(y0); val ymax = max(box.y, content - mi - box.h)
                box to (if (col == 0) Lane(box.x, max(box.x, w - mi - box.w), ymin, ymax, 1) else Lane(min(box.x, mi), box.x, ymin, ymax, -1))
            }
            return list to content
        }
        val half = zone.w / 2.0; val avail = width / 2 - half - k("gap") - k("margin")
        val minWidth = LayoutConfig.num("card", "minWidth", cls)
        val cw = rnd(min(clamp(minWidth, k("fraction") * width, k("maxWidth")), avail)).toDouble() // whole units, so both edge margins are exact
        val left = k("margin"); val right = width - k("margin") - cw // the far edges of the screen
        val ch: Double; val ys: Map<String, Double>
        when (cls) { // XL3 and L2: two big cards per side, upper and lower
            "XL3", "L2" -> { ch = min(LayoutConfig.rows(cls, "fraction") * height, LayoutConfig.rows(cls, "max")); val top = (height - (2 * ch + k("rowGap"))) / 2
                ys = mapOf("upper" to top, "lower" to top + ch + k("rowGap")) }
            else -> { ch = LayoutConfig.rows("L1", "fraction") * height; ys = mapOf("row" to (height - ch) / 2) }
        }
        val margin = k("margin").toInt(); val gap = k("gap").toInt()
        return names.map { name ->
            val parts = name.split("-")
            val box = rect(if (parts[0] == "left") left else right, ys.getValue(parts.getOrElse(1) { "row" }), cw, ch)
            val ymin = min(box.y, margin); val ymax = max(box.y, h - margin - box.h)
            box to (if (parts[0] == "left") Lane(box.x, max(box.x, zone.x - gap - box.w), ymin, ymax, 1) else Lane(min(box.x, zone.x + zone.w + gap), box.x, ymin, ymax, -1))
        } to h
    }
    /** Level n is offset n steps toward the orb and down (up when there is no room below), clamped to the lane. */
    private fun cascade(box: Box, lane: Lane, level: Int): Box {
        if (level == 0) return box
        val unit = LayoutConfig.num("cascade", "step").toInt()
        if (cls == "S") { val off = min(unit * level, box.h / 2); return Box(box.x, box.y + off, box.w, box.h - off) } // a phone: later cards start lower, every header stays visible
        val step = unit * level
        var y = box.y + step
        if (y > lane.ymax) y = box.y - step
        return Box((box.x + lane.direction * step).coerceIn(lane.xmin, lane.xmax), y.coerceIn(lane.ymin, lane.ymax), box.w, box.h)
    }
    fun state(): LayoutState {
        val orb = orb(); val zone = zone(orb); val (slots, content) = slots(zone)
        val order = cards.keys.sortedBy { cards.getValue(it).recency }
        val z = order.withIndex().associate { it.value to it.index + 1 }
        fun entry(id: String, hidden: Boolean, rect: Box?): Placement { val c = cards.getValue(id); return Placement(id, c.slot, z.getValue(id), c.level, c.pos != null, hidden, rect) }
        val placements = if (maxId != null) {
            val top = LayoutConfig.num("orb", "dockedTop") + LayoutConfig.num("orb", "docked") + LayoutConfig.num("s", "gapBelowOrb")
            val m = if (cls == "S") LayoutConfig.num("s", "margin") else LayoutConfig.num("card", "margin")
            val full = rect(m, top, w - 2 * m, max(0.0, h - top - m))
            order.map { entry(it, it != maxId, if (it == maxId) full else null) }
        } else {
            val size = slots[0].first
            order.map { id ->
                val c = cards.getValue(id); val pos = c.pos
                if (pos != null) entry(id, false, Box(pos.first.coerceIn(0, max(0, w - size.w)), pos.second.coerceIn(0, max(0, content - size.h)), size.w, size.h))
                else { val (box, lane) = slots[c.slot]; entry(id, false, cascade(box, lane, c.level)) }
            }
        }
        return LayoutState(cls, orb, zone, content, maxId, placements)
    }
    companion object {
        private fun rnd(v: Double) = floor(v + 0.5).toInt()
        private fun clamp(low: Double, v: Double, high: Double) = max(low, min(high, v))
        private fun rect(x: Double, y: Double, w: Double, h: Double) = Box(rnd(x), rnd(y), rnd(w), rnd(h))
        fun orbSize(h: Int) = clamp(LayoutConfig.num("orb", "min"), LayoutConfig.num("orb", "fraction") * h, LayoutConfig.num("orb", "max"))
        private fun fits(w: Int, h: Int, name: String): Boolean {
            var d = orbSize(h)
            if (name == "L2" && w < LayoutConfig.num("orb", "narrowLWidth")) d = min(d, LayoutConfig.num("orb", "narrowL"))
            return w >= d + 2 * LayoutConfig.num("zone", "side") + 2 * (LayoutConfig.num("card", "minWidth", name) + LayoutConfig.num("card", "gap") + LayoutConfig.num("card", "margin"))
        }
        fun classify(w: Int, h: Int): String {
            if (h < LayoutConfig.num("classes", "shortHeight") && fits(w, h, "L1")) return "L1"
            if (w < LayoutConfig.num("classes", "mWidth")) return "S"
            if (w < LayoutConfig.num("classes", "lWidth")) return "M"
            return if (w >= LayoutConfig.num("classes", "xlWidth") && h >= LayoutConfig.num("classes", "xlHeight")) "XL3" else "L2"
        }
    }
}
