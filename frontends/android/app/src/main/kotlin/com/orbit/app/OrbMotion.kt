package com.orbit.app

import kotlin.math.PI
import kotlin.math.exp
import kotlin.math.sin

/**
 * How the orb moves. Nothing jumps: what a phase asks for is approached on a critically damped spring, and every angle is accumulated
 * from its current speed, so a change of state or speed morphs from wherever the orb is. The same model runs in orb-motion.ts and
 * OrbitMotion.swift; all three replay shared/fixtures/orb-motion.json (scripts/generate-orb-motion-fixture.py).
 */
class OrbMotion(phase: String) {
    private val x = target(phase)
    private val v = DoubleArray(x.size)
    var outer = 0.0; private set
    var inner = 0.0; private set
    var comet = 0.0; private set
    private var wave = 0.0
    private var breath = 0.0
    /** Animations turned off on the device: the phase's look at once, nothing turning. */
    fun settle(phase: String) { target(phase).copyInto(x); v.fill(0.0) }
    fun step(phase: String, seconds: Double) {
        val dt = seconds.coerceIn(0.0, MAX_STEP); val want = target(phase)
        for (i in x.indices) {
            val omega = if (i <= CALM) MORPH else SPIN
            val away = x[i] - want[i]; val pull = v[i] + omega * away; val fade = exp(-omega * dt)
            x[i] = want[i] + (away + pull * dt) * fade
            v[i] = (v[i] - pull * omega * dt) * fade
        }
        outer = (outer + x[OUTER] * dt).mod(360.0); inner = (inner + x[INNER] * dt).mod(360.0)
        comet = (comet + COMET_RATE * dt).mod(360.0)
        wave = (wave + x[WAVE] * dt).mod(TURN); breath = (breath + x[BREATH] * dt).mod(TURN)
    }
    /** 1 as the comet's head passes a bar, fading over the next 108°, with a rise in the 48° before it. */
    private fun sweep(index: Int): Double {
        val behind = (HEAD + comet - (index * 360.0 / BARS - 90)).mod(360.0)
        return if (behind <= 108) smooth(1 - behind / 108) else if (behind >= 312) smooth(1 - (360 - behind) / 48) else 0.0
    }
    private fun wave(index: Int) = (sin(wave + index * 1.7) + 1) / 2
    /** A bar's length, 0 to 1. */
    fun length(index: Int) = (0.14 + x[SPEAK] * 0.86 * wave(index) + x[LISTEN] * (0.36 * wave(index) - 0.04) + x[WORK] * 0.48 * sweep(index)).coerceIn(0.05, 1.0)
    fun opacity(index: Int) = (0.3 + x[SPEAK] * 0.65 + x[LISTEN] * 0.4 + x[WORK] * 0.65 * sweep(index)).coerceIn(0.0, 1.0)
    val cometOpacity get() = x[WORK].coerceIn(0.0, 1.0)
    val ring get() = (0.22 + 0.48 * x[APPROVAL] + 0.12 * x[WORK]).coerceIn(0.0, 1.0)
    val pulse get() = 0.98 + sin(breath) * 0.08
    val warm get() = x[APPROVAL].coerceIn(0.0, 1.0)
    val alert get() = x[ERROR].coerceIn(0.0, 1.0)
    val core get() = 1 - 0.3 * x[CALM].coerceIn(0.0, 1.0)
    companion object {
        const val HEAD = 52.0
        const val BARS = 48
        private const val MORPH = 8.0
        private const val SPIN = 5.0
        private const val MAX_STEP = 0.1
        private const val COMET_RATE = 225.0
        private const val TURN = 2 * PI
        private const val WORK = 0; private const val SPEAK = 1; private const val LISTEN = 2; private const val APPROVAL = 3; private const val ERROR = 4; private const val CALM = 5
        private const val OUTER = 6; private const val INNER = 7; private const val WAVE = 8; private const val BREATH = 9
        private fun smooth(x: Double) = x * x * (3 - 2 * x)
        private fun target(phase: String): DoubleArray {
            val busy = phase == "connecting" || phase == "working"
            fun on(vararg names: String) = if (phase in names) 1.0 else 0.0
            return doubleArrayOf(on("working"), on("speaking"), on("listening"), on("approval"), on("error"), on("idle", "standby"),
                if (busy) 150.0 else 360.0 / 26, if (busy) -100.0 else -360.0 / 38, if (phase == "speaking") 8.0 else 3.0,
                when (phase) { "speaking" -> 5.7; "approval" -> 2.85; "working" -> TURN / 1.6; else -> 1.35 })
        }
    }
}
