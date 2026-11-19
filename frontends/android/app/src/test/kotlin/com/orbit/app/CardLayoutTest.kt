package com.orbit.app

import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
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
            Placement(it.getValue("id").jsonPrimitive.content, it.getValue("slot").jsonPrimitive.int, it.getValue("z").jsonPrimitive.int, it.getValue("covered").jsonPrimitive.boolean, it.getValue("hidden").jsonPrimitive.boolean, box(it["rect"]))
        }
        assertEquals("$label placements", placements, actual.placements)
    }
    private fun apply(layout: CardLayout, step: JsonObject) {
        val id = step["id"]?.jsonPrimitive?.contentOrNull
        when (val op = step.getValue("op").jsonPrimitive.content) {
            "add" -> layout.add(id!!, step["attention"]?.jsonPrimitive?.boolean ?: false, step["explicit"]?.jsonPrimitive?.boolean ?: false)
            "remove" -> layout.remove(id!!)
            "raise" -> layout.raise(id!!)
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

    /** Seeded random property: cards stay out of the orb zone and inside the stage, the newest card is on top, cards that need the user keep a strip. */
    @Test fun randomLayoutsKeepTheirGeometry() {
        val random = Random(20261119)
        val sizes = listOf(1440 to 800, 1920 to 1000, 1280 to 760, 1100 to 700, 900 to 600, 820 to 1030, 700 to 900, 390 to 720, 844 to 350, 1440 to 500)
        repeat(200) {
            val (w, h) = sizes.random(random); val layout = CardLayout(w, h); val live = linkedMapOf<String, Boolean>()
            repeat(30) {
                val ids = live.keys.toList(); val op = random.nextInt(10)
                when {
                    op < 5 || ids.isEmpty() -> { val id = "k${random.nextInt(40)}"; if (id !in live) { val attention = random.nextInt(5) == 0; layout.add(id, attention); live[id] = attention } }
                    op < 7 -> { val id = ids.random(random); layout.remove(id); live.remove(id) }
                    op == 7 -> layout.raise(ids.random(random))
                    op == 8 -> sizes.random(random).let { layout.resize(it.first, it.second) }
                    else -> layout.maximize(if (random.nextBoolean()) ids.random(random) else null)
                }
                val state = layout.state()
                for (p in state.placements.mapNotNull { it.rect?.let { rect -> it to rect } }) {
                    assertFalse("${state.cls}: ${p.first.id} overlaps the orb zone", p.second.intersects(state.zone))
                    assertTrue("${state.cls}: ${p.first.id} is outside the stage", p.second.x >= 0 && p.second.y >= 0 && p.second.x + p.second.w <= layout.w && p.second.y + p.second.h <= state.contentHeight)
                }
                if (state.placements.isNotEmpty()) assertEquals("z-order follows recency", state.placements.maxOf { it.z }, state.placements.last().z)
                if (state.maximized == null) {
                    val peekMax = if (state.cls == "S") 4 else 3
                    for ((id, attention) in live) if (attention) {
                        val slot = state.placements.first { it.id == id }.slot
                        if (state.placements.count { it.slot == slot && it.covered && live[it.id] == true } <= peekMax) assertNotNull("a card that needs the user keeps a visible strip", state.placements.first { it.id == id }.rect)
                    }
                }
            }
        }
    }
}
