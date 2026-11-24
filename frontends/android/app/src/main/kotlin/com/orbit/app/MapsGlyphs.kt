package com.orbit.app
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

/** Names of the icons Maps cards draw. Fact icon names come from maps.json factIcons; weather names from conditionGroups. */
private val factGlyphs = mapOf("place" to "pin", "temperature" to "thermometer", "feels_like" to "thermometer", "rain" to "umbrella", "humidity" to "drop",
    "wind" to "wind", "uv" to "sun", "cloud" to "cloud", "storm" to "storm", "air" to "air", "advice" to "info")
private val conditionGlyphs = mapOf("clear" to "sun", "partly" to "partly", "cloudy" to "cloud", "wind" to "wind", "rain" to "rain", "storm" to "storm", "snow" to "snow", "fog" to "fog")
private val modeGlyphs = mapOf("WALK" to "walk", "BICYCLE" to "bicycle", "TRANSIT" to "tram")
fun mapsFactGlyph(icon: String?): String = factGlyphs[icon] ?: "info"
fun mapsConditionGlyph(group: String?): String = conditionGlyphs[group] ?: "partly"
fun mapsModeGlyph(mode: String): String = modeGlyphs[mode.uppercase()] ?: "car"

/** Simple line glyphs on a 24 unit grid, drawn like the other Canvas glyphs in the app (no icon library). */
@Composable fun MapsGlyph(name: String, color: Color, size: Dp = 20.dp) {
    Canvas(Modifier.size(size)) {
        val u = this.size.width / 24f
        val w = 1.6f * u
        val stroke = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round)
        fun o(x: Float, y: Float) = Offset(x * u, y * u)
        fun line(x1: Float, y1: Float, x2: Float, y2: Float) = drawLine(color, o(x1, y1), o(x2, y2), w, StrokeCap.Round)
        fun path(vararg pts: Pair<Float, Float>, close: Boolean = false) {
            val p = Path(); pts.forEachIndexed { i, (x, y) -> if (i == 0) p.moveTo(x * u, y * u) else p.lineTo(x * u, y * u) }; if (close) p.close(); drawPath(p, color, style = stroke)
        }
        fun circle(x: Float, y: Float, r: Float, fill: Boolean = false) = if (fill) drawCircle(color, r * u, o(x, y)) else drawCircle(color, r * u, o(x, y), style = stroke)
        fun cloud(dy: Float = 0f, scale: Float = 1f) {
            val p = Path()
            p.moveTo(7f * u, (18f + dy) * u); p.lineTo(17f * u, (18f + dy) * u)
            p.arcTo(androidx.compose.ui.geometry.Rect(o(14f, 9f + dy), o(21f, 16f + dy + 2f)), 90f, -180f, false)
            p.arcTo(androidx.compose.ui.geometry.Rect(o(8.5f, 6f + dy), o(17f, 14.5f + dy)), 20f, -200f, false)
            p.arcTo(androidx.compose.ui.geometry.Rect(o(2.5f, 11f + dy), o(9.5f, 18f + dy)), 250f, -180f, false)
            p.close(); drawPath(p, color, style = stroke)
        }
        fun sunRays(cx: Float, cy: Float, r1: Float, r2: Float) {
            for (i in 0 until 8) { val a = i * PI / 4; line(cx + (r1 * cos(a)).toFloat(), cy + (r1 * sin(a)).toFloat(), cx + (r2 * cos(a)).toFloat(), cy + (r2 * sin(a)).toFloat()) }
        }
        when (name) {
            "pin" -> { path(12f to 21f, 5.5f to 10f, close = false); path(12f to 21f, 18.5f to 10f); drawArc(color, 180f, 180f, false, o(5.5f, 3.5f), Size(13f * u, 13f * u), style = stroke); circle(12f, 10f, 2.2f) }
            "map" -> { path(3f to 6f, 9f to 4f, 15f to 6f, 21f to 4f, 21f to 18f, 15f to 20f, 9f to 18f, 3f to 20f, close = true); line(9f, 4f, 9f, 18f); line(15f, 6f, 15f, 20f) }
            "directions" -> { path(12f to 3f, 21f to 12f, 12f to 21f, 3f to 12f, close = true); path(8.5f to 14f, 8.5f to 11f, 15f to 11f); path(13f to 8.5f, 15.5f to 11f, 13f to 13.5f) }
            "star" -> { val pts = (0 until 10).map { i -> val r = if (i % 2 == 0) 9.5f else 4.2f; val a = -PI / 2 + i * PI / 5; (12f + (r * cos(a)).toFloat()) to (12.5f + (r * sin(a)).toFloat()) }; path(*pts.toTypedArray(), close = true) }
            "info" -> { circle(12f, 12f, 9f); line(12f, 11f, 12f, 17f); circle(12f, 7.6f, 0.4f) }
            "car" -> { path(3f to 16f, 3f to 11f, 5.5f to 6f, 18.5f to 6f, 21f to 11f, 21f to 16f, close = true); line(3f, 11f, 21f, 11f); circle(7.5f, 16f, 1.6f); circle(16.5f, 16f, 1.6f) }
            "walk" -> { circle(13f, 4.5f, 1.8f); path(13f to 8f, 11f to 14f, 8f to 21f); path(11f to 14f, 15f to 17f, 16f to 21f); path(13f to 8f, 9f to 10f, 8f to 14f); path(13f to 8f, 17f to 12f) }
            "bicycle" -> { circle(6f, 16f, 4f); circle(18f, 16f, 4f); path(6f to 16f, 10f to 8f, 16f to 8f, 18f to 16f); path(10f to 8f, 13f to 16f, 6f to 16f); line(14f, 5f, 17f, 5f) }
            "tram" -> { drawRoundRect(color, o(5f, 3f), Size(14f * u, 15f * u), CornerRadius(3f * u), style = stroke); line(5f, 12f, 19f, 12f); line(8f, 18f, 6f, 22f); line(16f, 18f, 18f, 22f); circle(9f, 15f, 0.5f); circle(15f, 15f, 0.5f) }
            "sun" -> { circle(12f, 12f, 4f); sunRays(12f, 12f, 7f, 10f) }
            "partly" -> { circle(8f, 8f, 3f); sunRays(8f, 8f, 5f, 7f); cloud(dy = 3f) }
            "cloud" -> cloud()
            "wind" -> { path(3f to 9f, 14f to 9f); drawArc(color, -90f, 270f, false, o(13f, 4f), Size(5f * u, 5f * u), style = stroke); path(3f to 14f, 17f to 14f); drawArc(color, 90f, -270f, false, o(16f, 14f), Size(5f * u, 5f * u), style = stroke); line(3f, 18.5f, 10f, 18.5f) }
            "rain" -> { cloud(dy = -3f); line(8f, 18f, 7f, 21f); line(12f, 18f, 11f, 21f); line(16f, 18f, 15f, 21f) }
            "storm" -> { cloud(dy = -3f); path(13f to 14f, 10f to 18f, 14f to 18f, 11f to 22f) }
            "snow" -> { cloud(dy = -3f); circle(8f, 19f, 0.6f, true); circle(12f, 20f, 0.6f, true); circle(16f, 19f, 0.6f, true) }
            "fog" -> { cloud(dy = -4f); line(4f, 17f, 20f, 17f); line(7f, 21f, 17f, 21f) }
            "thermometer" -> { drawRoundRect(color, o(10f, 3f), Size(4f * u, 12f * u), CornerRadius(2f * u), style = stroke); circle(12f, 17.5f, 3f); line(12f, 9f, 12f, 17f) }
            "umbrella" -> { drawArc(color, 180f, 180f, false, o(3f, 4f), Size(18f * u, 16f * u), style = stroke); line(12f, 12f, 12f, 19f); drawArc(color, 0f, 180f, false, o(9f, 17f), Size(3f * u, 4f * u), style = stroke) }
            "drop" -> { path(12f to 3f, 6.5f to 12f, close = false); path(12f to 3f, 17.5f to 12f); drawArc(color, 0f, 180f, false, o(6.5f, 8.5f), Size(11f * u, 11f * u), style = stroke) }
            "air" -> { path(3f to 8f, 14f to 8f); drawArc(color, -90f, 270f, false, o(13f, 3f), Size(5f * u, 5f * u), style = stroke); path(3f to 13f, 18f to 13f); path(3f to 18f, 12f to 18f) }
            else -> { circle(12f, 12f, 9f); line(12f, 11f, 12f, 17f) }
        }
    }
}
