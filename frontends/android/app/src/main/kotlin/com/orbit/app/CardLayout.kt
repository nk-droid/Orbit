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
data class Placement(val id: String, val slot: Int, val z: Int, val covered: Boolean, val hidden: Boolean, val rect: Box?)
data class LayoutState(val cls: String, val orb: OrbPlace, val zone: Box, val contentHeight: Int, val maximized: String?, val placements: List<Placement>)

class CardLayout(var w: Int = 360, var h: Int = 640) {
    private class Entry(var attention: Boolean, var recency: Int, var slot: Int)
    private val cards = linkedMapOf<String, Entry>()
    private var counter = 0
    private var maxId: String? = null
    var cls: String = classify(w, h); private set

    private fun slotCount() = LayoutConfig.slots(cls).size
    private fun peekMax() = (if (cls == "S") LayoutConfig.num("peek", "sMax") else LayoutConfig.num("peek", "max")).toInt()
    private fun stack(slot: Int) = cards.entries.filter { it.value.slot == slot }.sortedBy { it.value.recency }.map { it.key }
    private fun chooseSlot(): Int {
        val count = slotCount()
        for (slot in 0 until count) if (stack(slot).isEmpty()) return slot
        val stacks = (0 until count).map { it to stack(it) }
        val eligible = stacks.filter { (_, ids) -> ids.count { cards.getValue(it).attention } < peekMax() }.ifEmpty { stacks }
        return eligible.minWithOrNull(compareBy<Pair<Int, List<String>>>({ if (cards.getValue(it.second.last()).attention) 1 else 0 }, { cards.getValue(it.second.last()).recency }, { it.first }))!!.first
    }
    fun add(id: String, attention: Boolean, explicit: Boolean = false) {
        cards[id]?.let { it.attention = attention; if (explicit) raise(id); return }
        cards[id] = Entry(attention, ++counter, -1)
        cards.getValue(id).slot = chooseSlot()
    }
    fun has(id: String) = id in cards
    fun ids(): List<String> = cards.keys.toList()
    fun remove(id: String) { cards.remove(id); if (maxId == id) maxId = null }
    fun raise(id: String) { cards[id]?.recency = ++counter }
    fun setAttention(id: String, attention: Boolean) { cards[id]?.attention = attention }
    fun maximize(id: String?) { maxId = id?.takeIf { it in cards } }
    fun resize(width: Int, height: Int) {
        w = width; h = height
        val next = classify(width, height)
        if (next == cls) return
        cls = next // a new class reassigns every card by recency, oldest first
        val order = cards.keys.sortedBy { cards.getValue(it).recency }
        order.forEach { cards.getValue(it).slot = -1 }
        order.forEach { cards.getValue(it).slot = chooseSlot() }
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
    private fun boxes(zone: Box): Pair<List<Box>, Int> {
        val k = { key: String -> LayoutConfig.num("card", key) }
        val names = LayoutConfig.slots(cls)
        val width = w.toDouble(); val height = h.toDouble()
        if (cls == "S") {
            val top = LayoutConfig.num("orb", "dockedTop") + LayoutConfig.num("orb", "docked") + LayoutConfig.num("s", "gapBelowOrb"); val m = LayoutConfig.num("s", "margin")
            return listOf(rect(m, top, width - 2 * m, max(0.0, height - top - m))) to h
        }
        if (cls == "M") {
            val m = LayoutConfig.num("m", "margin"); val gap = LayoutConfig.num("m", "columnGap"); val cw = (width - 2 * m - gap) / 2
            val ch = clamp(LayoutConfig.rows("M", "min"), LayoutConfig.rows("M", "fraction") * height, LayoutConfig.rows("M", "max"))
            val y0 = zone.y + zone.h + k("rowGap")
            val list = names.map { name -> val col = if (name.startsWith("col1")) 0 else 1; val row = if (name.endsWith("row1")) 0 else 1; rect(m + col * (cw + gap), y0 + row * (ch + k("rowGap")), cw, ch) }
            return list to max(h, rnd(y0 + 2 * ch + k("rowGap") + m))
        }
        val half = zone.w / 2.0; val avail = width / 2 - half - k("gap") - k("margin")
        val minWidth = LayoutConfig.num("card", "minWidth", cls)
        val cw = min(clamp(minWidth, k("fraction") * width, k("maxWidth")), avail)
        val left = width / 2 - half - k("gap") - cw; val right = width / 2 + half + k("gap")
        val ch: Double; val ys: Map<String, Double>
        when (cls) {
            "XL3" -> { ch = clamp(LayoutConfig.rows("XL3", "min"), LayoutConfig.rows("XL3", "fraction") * height, LayoutConfig.rows("XL3", "max")); val top = (height - (3 * ch + 2 * k("rowGap"))) / 2
                ys = mapOf("upper" to top, "middle" to top + ch + k("rowGap"), "lower" to top + 2 * (ch + k("rowGap"))) }
            "L2" -> { ch = min(LayoutConfig.rows("L2", "fraction") * height, LayoutConfig.rows("L2", "max")); val top = (height - (2 * ch + k("rowGap"))) / 2
                ys = mapOf("upper" to top, "lower" to top + ch + k("rowGap")) }
            else -> { ch = LayoutConfig.rows("L1", "fraction") * height; ys = mapOf("row" to (height - ch) / 2) }
        }
        return names.map { name -> val parts = name.split("-"); rect(if (parts[0] == "left") left else right, ys.getValue(parts.getOrElse(1) { "row" }), cw, ch) } to h
    }

    fun state(): LayoutState {
        val orb = orb(); val zone = zone(orb); val (boxes, content) = boxes(zone)
        val order = cards.keys.sortedBy { cards.getValue(it).recency }
        val z = order.withIndex().associate { it.value to it.index + 1 }
        val placements = mutableListOf<Placement>()
        if (maxId != null) {
            val top = LayoutConfig.num("orb", "dockedTop") + LayoutConfig.num("orb", "docked") + LayoutConfig.num("s", "gapBelowOrb")
            val m = if (cls == "S") LayoutConfig.num("s", "margin") else LayoutConfig.num("card", "margin")
            val full = rect(m, top, w - 2 * m, max(0.0, h - top - m))
            for (id in order) { val shown = id == maxId; placements += Placement(id, cards.getValue(id).slot, z.getValue(id), false, !shown, if (shown) full else null) }
        } else {
            val strip = (if (cls == "S") LayoutConfig.num("peek", "sStrip") else LayoutConfig.num("peek", "strip")).toInt()
            boxes.forEachIndexed { slot, box ->
                val ids = stack(slot); if (ids.isEmpty()) return@forEachIndexed
                val covered = ids.dropLast(1)
                val attention = covered.filter { cards.getValue(it).attention }.sortedByDescending { cards.getValue(it).recency }
                val others = covered.filter { !cards.getValue(it).attention }.sortedByDescending { cards.getValue(it).recency }
                val chosen = (attention + others).take(peekMax())
                val shown = chosen.sortedBy { cards.getValue(it).recency }
                shown.forEachIndexed { n, id -> placements += Placement(id, slot, z.getValue(id), true, false, Box(box.x, box.y + strip * n, box.w, strip)) }
                for (id in covered) if (id !in chosen) placements += Placement(id, slot, z.getValue(id), true, true, null)
                val top = ids.last(); val p = shown.size
                placements += Placement(top, slot, z.getValue(top), false, false, Box(box.x, box.y + strip * p, box.w, max(0, box.h - strip * p)))
            }
        }
        return LayoutState(cls, orb, zone, content, maxId, placements.sortedBy { it.z })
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
