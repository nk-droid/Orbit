package com.orbit.app

import androidx.compose.animation.core.*
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import kotlin.math.*

@Composable fun OrbitLogo(modifier: Modifier = Modifier) {
    val accent = orbitGlassPalette().accent
    Canvas(modifier) {
        val unit = size.minDimension / 24f
        drawCircle(accent, 3f * unit, center, style = Stroke(1.4f * unit))
        rotate(-30f) { drawOval(accent, center - Offset(10f * unit, 4.5f * unit), Size(20f * unit, 9f * unit), style = Stroke(1.4f * unit)) }
    }
}
@Composable fun OrbitPresence(phase: String, modifier: Modifier = Modifier, small: Boolean = false) {
    val palette = orbitGlassPalette()
    val busy = phase in listOf("connecting", "working")
    val transition = rememberInfiniteTransition(label = "Orbit presence")
    val outer = transition.animateFloat(0f, 360f, infiniteRepeatable(tween(if (busy) 2400 else 26000, easing = LinearEasing)), label = "Orbit outer ring")
    val inner = transition.animateFloat(0f, -360f, infiniteRepeatable(tween(if (busy) 3600 else 38000, easing = LinearEasing)), label = "Orbit inner ring")
    val clock = transition.animateFloat(0f, 120f, infiniteRepeatable(tween(120000, easing = LinearEasing)), label = "Orbit waveform")
    Canvas(modifier.fillMaxSize()) {
        val unit = size.minDimension / 200f
        val color = when (phase) { "approval" -> palette.warm; "error" -> palette.alert; else -> palette.accent }
        val speaking = phase == "speaking"; val listening = phase == "listening"
        val time = clock.value.toDouble()
        drawCircle(Brush.radialGradient(listOf(color.copy(alpha = 0.14f), Color.Transparent), center, 110f * unit), 110f * unit, center)
        if (!small) {
            repeat(120) { i ->
                val angle = i * PI / 60
                val point = center + Offset(cos(angle).toFloat() * 96f * unit, sin(angle).toFloat() * 96f * unit)
                drawCircle(color.copy(alpha = 0.5f), 0.32f * unit, point)
            }
            repeat(60) { i ->
                val angle = i * PI / 30
                drawCircle(color.copy(alpha = 0.45f), 0.3f * unit, center + Offset(cos(angle).toFloat() * 63f * unit, sin(angle).toFloat() * 63f * unit))
            }
        }
        drawCircle(color.copy(alpha = if (phase == "approval") 0.7f else 0.22f), 88f * unit, center, style = Stroke((if (small) 2.6f else 0.8f) * unit))
        fun arc(radius: Float, start: Float, sweep: Float, opacity: Float) { drawArc(color.copy(alpha = opacity), start, sweep, false, center - Offset(radius * unit, radius * unit), Size(radius * 2f * unit, radius * 2f * unit), style = Stroke((if (small) 2.6f else 0.8f) * unit, cap = StrokeCap.Round)) }
        arc(80f, outer.value, 64f, 1f); arc(80f, outer.value + 104f, 18f, 1f)
        arc(71f, inner.value, 26f, 0.55f); arc(71f, inner.value + 120f, 130f, 0.55f)
        if (!small) repeat(48) { index ->
            val angle = index * PI / 24 - PI / 2
            val wave = ((sin(time * (if (speaking) 8 else 3) + index * 1.7) + 1) / 2).toFloat()
            val length = 13f * when { speaking -> 0.14f + wave * 0.86f; listening -> 0.1f + wave * 0.36f; else -> 0.14f }
            val direction = Offset(cos(angle).toFloat(), sin(angle).toFloat())
            drawLine(color.copy(alpha = if (speaking) 0.95f else if (listening) 0.7f else 0.3f), center + direction * (45f * unit), center + direction * ((45f + length) * unit), 1.6f * unit, cap = StrokeCap.Round)
        }
        val pulse = 0.98f + sin(time * (if (speaking) 5.7 else if (phase == "approval") 2.85 else 1.35)).toFloat() * 0.08f
        drawCircle(Brush.radialGradient(0f to Color.White, 0.17f to color, 0.44f to color.copy(alpha = 0.4f), 0.7f to Color.Transparent, 1f to Color.Transparent, center = center, radius = 38f * unit * pulse), 38f * unit, center)
    }
}
