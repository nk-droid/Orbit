package com.orbit.app

import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import kotlin.math.max
import kotlin.math.min
import kotlin.random.Random

class CardLayoutTest {
    private val fixture = Json.parseToJsonElement(File(System.getProperty("orbit.cardLayout")).readText()).jsonObject

    private fun box(value: JsonElement?): Box? = (value as? JsonObject)?.let { Box(it.getValue("x").jsonPrimitive.int, it.getValue("y").jsonPrimitive.int, it.getValue("w").jsonPrimitive.int, it.getValue("h").jsonPrimitive.int) }
    private fun assertState(label: String, actual: LayoutState, expected: JsonObject) {
        assertEquals("$label class", expected.getValue("class").jsonPrimitive.content, actual.cls)
        val orb = expected.getValue("orb").jsonObject
        assertEquals("$label orb", OrbPlace(orb.getValue("x").jsonPrimitive.int, orb.getValue("y").jsonPrimitive.int, orb.getValue("size").jsonPrimitive.int, orb.getValue("mode").jsonPrimitive.content), actual.orb)
        assertEquals("$label zone", box(expected["zone"]), actual.zone)
        assertEquals("$label content height", expected.getValue("contentHeight").jsonPrimitive.int, actual.contentHeight)
        assertEquals("$label maximized", expected["maximized"]?.jsonPrimitive?.contentOrNull, actual.maximized)
        val placements = expected.getValue("placements").jsonArray.map { it.jsonObject }.map {
            Placement(it.getValue("id").jsonPrimitive.content, it.getValue("slot").jsonPrimitive.int, it.getValue("z").jsonPrimitive.int, it.getValue("level").jsonPrimitive.int, it.getValue("moved").jsonPrimitive.boolean, it.getValue("hidden").jsonPrimitive.boolean, box(it["rect"]))
        }
        assertEquals("$label placements", placements, actual.placements)
    }
    private fun apply(layout: CardLayout, step: JsonObject) {
        val id = step["id"]?.jsonPrimitive?.contentOrNull
        when (val op = step.getValue("op").jsonPrimitive.content) {
            "add" -> layout.add(id!!, step["attention"]?.jsonPrimitive?.boolean ?: false, step["explicit"]?.jsonPrimitive?.boolean ?: false)
            "remove" -> layout.remove(id!!)
            "raise" -> layout.raise(id!!)
            "move" -> layout.move(id!!, step.getValue("x").jsonPrimitive.double, step.getValue("y").jsonPrimitive.double)
            "attention" -> layout.setAttention(id!!, step.getValue("value").jsonPrimitive.boolean)
            "resize" -> layout.resize(step.getValue("w").jsonPrimitive.int, step.getValue("h").jsonPrimitive.int)
            "maximize" -> layout.maximize(id)
            else -> error(op)
        }
    }

    @Test fun replaysTheSharedViewports() {
        for (viewport in fixture.getValue("viewports").jsonArray.map { it.jsonObject }) {
            val w = viewport.getValue("w").jsonPrimitive.int; val h = viewport.getValue("h").jsonPrimitive.int
            assertState("${w}×$h", CardLayout(w, h).state(), viewport.getValue("state").jsonObject)
        }
    }

    @Test fun replaysTheSharedSequences() {
        val sequences = fixture.getValue("sequences").jsonArray.map { it.jsonObject }
        assertTrue(sequences.size >= 15)
        for (sequence in sequences) {
            val layout = CardLayout(sequence.getValue("w").jsonPrimitive.int, sequence.getValue("h").jsonPrimitive.int)
            sequence.getValue("steps").jsonArray.map { it.jsonObject }.forEachIndexed { index, step ->
                apply(layout, step)
                assertState("${sequence.getValue("name").jsonPrimitive.content} · step ${index + 1}", layout.state(), step.getValue("state").jsonObject)
            }
        }
    }

    /** Seeded random property: every card is a full, independent card; slotted cards stay out of the orb zone; all stay inside the stage; the newest is on top; a dragged card stays where it was dropped. */
    @Test fun randomLayoutsKeepTheirGeometry() {
        val random = Random(20261119)
        val sizes = listOf(1440 to 800, 1920 to 1000, 1280 to 760, 1100 to 700, 900 to 600, 820 to 1030, 700 to 900, 390 to 720, 844 to 350, 1440 to 500)
        var drags = 0
        repeat(200) {
            val (w, h) = sizes.random(random); val layout = CardLayout(w, h); val live = linkedMapOf<String, Boolean>()
            repeat(30) {
                val ids = live.keys.toList(); val op = random.nextInt(11)
                var dragged: Triple<String, Int, Int>? = null
                when {
                    op < 5 || ids.isEmpty() -> { val id = "k${random.nextInt(40)}"; if (id !in live) { val attention = random.nextInt(5) == 0; layout.add(id, attention); live[id] = attention } }
                    op < 7 -> { val id = ids.random(random); layout.remove(id); live.remove(id) }
                    op == 7 -> layout.raise(ids.random(random))
                    op == 8 -> sizes.random(random).let { layout.resize(it.first, it.second) }
                    op == 9 -> layout.maximize(if (random.nextBoolean()) ids.random(random) else null)
                    else -> { dragged = Triple(ids.random(random), random.nextInt(layout.w), random.nextInt(layout.h)); layout.move(dragged.first, dragged.second.toDouble(), dragged.third.toDouble()); drags++ }
                }
                val state = layout.state()
                for ((p, rect) in state.placements.mapNotNull { it.rect?.let { rect -> it to rect } }) {
                    if (!p.moved) assertFalse("${state.cls}: ${p.id} overlaps the orb zone", rect.intersects(state.zone))
                    assertTrue("${state.cls}: ${p.id} is outside the stage", rect.x >= 0 && rect.y >= 0 && rect.x + rect.w <= layout.w && rect.y + rect.h <= state.contentHeight)
                }
                if (state.placements.isNotEmpty()) assertEquals("z-order follows recency", state.placements.maxOf { it.z }, state.placements.last().z)
                if (state.maximized == null && state.placements.isNotEmpty()) {
                    val shown = state.placements.mapNotNull { it.rect }
                    assertEquals("every card is on the stage", state.placements.size, shown.size)
                    val tallest = shown.maxOf { it.h }
                    if (state.cls == "S") assertTrue("S: a later card is at most half a box shorter", shown.all { it.h * 2 >= tallest - 1 })
                    else assertEquals("${state.cls}: every card is a full card of the same size", 1, shown.map { it.w to it.h }.toSet().size)
                    dragged?.let { (id, x, y) ->
                        val p = state.placements.first { it.id == id }; val r = p.rect!!
                        assertTrue("a dragged card leaves its slot and comes to the front", p.moved && p.slot == -1 && p.z == state.placements.size)
                        assertEquals("a dragged card stays where it was dropped", min(x, max(0, layout.w - r.w)) to min(y, max(0, state.contentHeight - r.h)), r.x to r.y)
                    }
                }
            }
        }
        assertTrue("the random run exercised dragging", drags > 100)
        for ((w, h) in listOf(1440 to 800, 1024 to 700, 844 to 350)) {
            val layout = CardLayout(w, h); layout.add("r", false); layout.add("l", false)
            val (right, left) = layout.state().placements
            assertEquals("$w×$h: left card at the left edge", 24, left.rect!!.x); assertEquals("$w×$h: right card at the right edge", w - 24, right.rect!!.x + right.rect!!.w)
        }
        for ((w, h) in listOf(1920 to 1000, 1440 to 800, 1280 to 760, 1024 to 700, 900 to 600)) {
            val layout = CardLayout(w, h); for (i in 1..5) layout.add("q$i", false)
            val rects = layout.state().placements.map { it.rect!! }; val four = rects.take(4)
            for (a in 0 until 4) for (b in a + 1 until 4) assertFalse("$w×$h: four cards fit without overlapping", four[a].intersects(four[b]))
            assertEquals("$w×$h: two cards on the left", 2, four.count { it.x + it.w / 2 < w / 2 })
            assertTrue("$w×$h: the fifth card overlays an older card", four.any { it.intersects(rects[4]) })
        }
    }
}
