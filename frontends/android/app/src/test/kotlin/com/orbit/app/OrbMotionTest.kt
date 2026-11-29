package com.orbit.app
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import kotlin.math.abs

/** The orb morphs: the same values as on the web and Mac (shared/fixtures/orb-motion.json), and no frame jumps on any change of state. */
class OrbMotionTest {
    private val fixture = Json.parseToJsonElement(File(System.getProperty("orbit.voiceApproval")).resolveSibling("orb-motion.json").readText()).jsonObject
    private fun num(value: JsonElement?) = value!!.jsonPrimitive.double
    private fun view(o: OrbMotion) = mapOf("outer" to o.outer, "inner" to o.inner, "comet" to o.comet, "cometOpacity" to o.cometOpacity, "ring" to o.ring, "pulse" to o.pulse, "warm" to o.warm, "alert" to o.alert, "core" to o.core)
    @Test fun everySharedRunShowsTheSameValues() {
        for (run in fixture.getValue("runs").jsonArray.map { it.jsonObject }) {
            val name = run.getValue("name").jsonPrimitive.content; val orb = OrbMotion(run.getValue("start").jsonPrimitive.content)
            run.getValue("steps").jsonArray.forEachIndexed { at, raw ->
                val step = raw.jsonObject; repeat(step.getValue("count").jsonPrimitive.int) { orb.step(step.getValue("phase").jsonPrimitive.content, num(step["dt"])) }
                val want = run.getValue("expect").jsonArray[at].jsonObject
                for ((key, value) in view(orb)) assertEquals("$name $at $key", num(want[key]), value, 2e-6)
                listOf(0, 11, 29, 47).forEachIndexed { i, index -> val bar = want.getValue("bars").jsonArray[i].jsonArray; assertEquals("$name $at bar $index", num(bar[0]), orb.length(index), 2e-6); assertEquals(num(bar[1]), orb.opacity(index), 2e-6) }
            }
        }
    }
    @Test fun noFrameJumpsOnAnyChangeOfState() {
        val limit = fixture.getValue("perFrame").jsonObject; val phases = listOf("idle", "standby", "connecting", "listening", "working", "speaking", "approval", "error")
        fun turn(a: Double, b: Double): Double { val d = abs(a - b) % 360; return minOf(d, 360 - d) }
        for (from in phases) for (to in phases) for (after in listOf(0, 3, 40)) {
            val orb = OrbMotion(from); repeat(30) { orb.step(from, 1 / 60.0) }; repeat(after) { orb.step(to, 1 / 60.0) }
            val next = if (after == 3) from else to; var last = view(orb); var lengths = List(48) { orb.length(it) }; var fades = List(48) { orb.opacity(it) }
            repeat(120) {
                orb.step(next, 1 / 60.0); val now = view(orb); val label = "$from to $to after $after"
                for (key in listOf("outer", "inner")) assertTrue("$label $key", turn(now.getValue(key), last.getValue(key)) <= num(limit["degrees"]))
                for (key in listOf("cometOpacity", "ring", "warm", "alert", "core")) assertTrue("$label $key", abs(now.getValue(key) - last.getValue(key)) <= num(limit["opacity"]))
                assertTrue(label, abs(now.getValue("pulse") - last.getValue("pulse")) <= num(limit["pulse"]))
                val long = List(48) { i -> orb.length(i) }; val fade = List(48) { i -> orb.opacity(i) }
                for (i in 0 until 48) { assertTrue("$label bar $i", abs(long[i] - lengths[i]) <= num(limit["length"])); assertTrue("$label bar $i", abs(fade[i] - fades[i]) <= num(limit["opacity"])) }
                last = now; lengths = long; fades = fade
            }
        }
    }
    @Test fun withAnimationsOffTheStateShowsAtOnceAndNothingTurns() { val orb = OrbMotion("idle"); orb.settle("working"); assertEquals(1.0, orb.cometOpacity, 0.0); assertEquals(0.0, orb.outer, 0.0) }
}
