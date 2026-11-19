package com.orbit.app

import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import kotlin.random.Random

class CardDeckTest {
    private val fixture = Json.parseToJsonElement(File(System.getProperty("orbit.cardDeck")).readText()).jsonObject
    private val rules: Map<String, Any> = CardTool.attentionRules

    private fun card(value: JsonObject) = DeckCard(value.getValue("id").jsonPrimitive.content, value.getValue("attention").jsonPrimitive.boolean, value.getValue("trusted").jsonPrimitive.boolean)
    private fun by(value: String) = if (value == "model") CloseBy.Model else CloseBy.User
    private fun apply(deck: CardDeck, step: JsonObject): DeckResult {
        val id = step["id"]?.jsonPrimitive?.content
        return when (val op = step.getValue("op").jsonPrimitive.content) {
            "add" -> deck.add(card(step.getValue("card").jsonObject), step["explicit"]?.jsonPrimitive?.boolean ?: false)
            "minimize" -> deck.minimize(id!!); "restore" -> deck.restore(id!!); "maximize" -> deck.maximize(id!!)
            "close" -> deck.close(id!!, by(step.getValue("by").jsonPrimitive.content))
            "closeAll" -> deck.closeAll(by(step.getValue("by").jsonPrimitive.content))
            "undo" -> deck.undo(by(step.getValue("by").jsonPrimitive.content))
            "unmaximize" -> deck.unmaximize(); "minimizeAll" -> deck.minimizeAll(); "restoreAll" -> deck.restoreAll(); "expireUndo" -> deck.expireUndo()
            else -> error(op)
        }
    }
    private fun expected(result: JsonObject) = DeckResult(result.getValue("result").jsonPrimitive.content, (result["evicted"] as? JsonArray)?.map { it.jsonPrimitive.content } ?: emptyList(),
        result["closed"]?.jsonPrimitive?.int ?: 0, result["remaining"]?.jsonPrimitive?.int ?: 0)
    private fun assertState(label: String, deck: CardDeck, state: JsonObject) {
        val cards = state.getValue("cards").jsonArray.map { it.jsonObject }
        assertEquals("$label cards", cards.map { it.getValue("id").jsonPrimitive.content }, deck.items.map { it.id })
        assertEquals("$label views", cards.map { it.getValue("minimized").jsonPrimitive.boolean }, deck.items.map { it.minimized })
        assertEquals("$label attention", cards.map { it.getValue("attention").jsonPrimitive.boolean }, deck.items.map { it.attention })
        assertEquals("$label maximized", state["maximized"]?.jsonPrimitive?.contentOrNull, deck.maximized)
        assertEquals("$label suppressed", state.getValue("suppressed").jsonArray.map { it.jsonPrimitive.content }, deck.suppressed.sorted())
        val undo = state["undo"] as? JsonObject
        assertEquals("$label undo", undo?.getValue("ids")?.jsonArray?.map { it.jsonPrimitive.content }, deck.undoEntry?.entries?.map { it.first.id })
        assertEquals("$label undo by", undo?.getValue("by")?.jsonPrimitive?.content, deck.undoEntry?.by?.name?.lowercase())
    }

    @Test fun replaysTheSharedDeckFixture() {
        val sequences = fixture.getValue("sequences").jsonArray.map { it.jsonObject }
        assertTrue(sequences.size >= 25)
        for (sequence in sequences) {
            val deck = CardDeck(); val name = sequence.getValue("name").jsonPrimitive.content
            sequence.getValue("steps").jsonArray.map { it.jsonObject }.forEachIndexed { index, step ->
                assertEquals("$name · step ${index + 1}", expected(step.getValue("expect").jsonObject), apply(deck, step))
                assertState("$name · step ${index + 1}", deck, step.getValue("state").jsonObject)
            }
        }
    }

    @Test fun attentionRulesMatchTheSharedVectors() {
        for (vector in fixture.getValue("attention").jsonArray.map { it.jsonObject }) {
            val got = CardRules.needsAttention(rules, vector.getValue("kind").jsonPrimitive.content, vector["status"]?.jsonPrimitive?.contentOrNull, vector["submitted"]?.jsonPrimitive?.boolean ?: false)
            assertEquals("$vector", vector.getValue("expect").jsonPrimitive.boolean, got)
        }
    }

    /** Seeded random property: one maximized card at most, attention cards never evicted or model-closed, exact undo, bounded deck. */
    @Test fun randomOperationSequencesKeepTheInvariants() {
        val random = Random(20261119)
        repeat(300) {
            val deck = CardDeck()
            repeat(40) {
                val ids = deck.items.map { it.id }; val target = ids.randomOrNull(random) ?: "none"; val who = if (random.nextBoolean()) CloseBy.User else CloseBy.Model
                val before = deck.items to deck.maximized; val attention = deck.items.filter { it.attention }.map { it.id }.toSet()
                val op = random.nextInt(10)
                val result = when {
                    op < 4 -> deck.add(DeckCard("k${random.nextInt(30)}", random.nextInt(4) == 0, random.nextBoolean()), random.nextInt(3) == 0)
                    op == 4 -> deck.minimize(target); op == 5 -> deck.maximize(target)
                    op == 6 -> deck.close(target, who).also { closed ->
                        if (closed.result == "closed") {
                            assertFalse(who == CloseBy.Model && target in attention)
                            assertEquals("restored", deck.undo(CloseBy.User).result)
                            assertEquals("undo restores the exact deck", before, deck.items to deck.maximized)
                            deck.close(target, who)
                        }
                    }
                    op == 7 -> deck.closeAll(who).also { r -> if (r.result == "ok") assertTrue("close all keeps cards that need the user", attention.all { id -> deck.items.any { it.id == id } }) }
                    op == 8 -> deck.undo(who)
                    else -> if (random.nextBoolean()) deck.minimizeAll() else deck.restoreAll()
                }
                result.evicted.forEach { assertFalse("attention cards are never evicted", it in attention) }
                assertTrue(deck.maximized == null || deck.items.any { it.id == deck.maximized })
                assertTrue(deck.items.size <= 16 || deck.items.all { it.attention || it.trusted })
            }
        }
    }
}
