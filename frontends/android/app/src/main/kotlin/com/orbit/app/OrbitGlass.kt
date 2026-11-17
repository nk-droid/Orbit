package com.orbit.app

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

private val glassTokens by lazy { JSONObject(BuildConfig.GLASS_THEME) }
val glassPanelRadius: Dp get() = glassTokens.getJSONObject("shape").getDouble("panel").toFloat().dp
val glassFieldRadius: Dp get() = glassTokens.getJSONObject("shape").getDouble("field").toFloat().dp
val glassControlRadius: Dp get() = glassTokens.getJSONObject("shape").getDouble("control").toFloat().dp
val glassPanelPadding: Dp get() = glassTokens.getJSONObject("spacing").getDouble("compactPanel").toFloat().dp

data class OrbitGlassPalette(
    val dark: Boolean, val canvas: Color, val surface: Color, val ink: Color,
    val muted: Color, val accent: Color, val sage: Color, val sky: Color, val sand: Color,
    val warm: Color, val alert: Color, val ok: Color,
)

@Composable
fun orbitGlassPalette(): OrbitGlassPalette {
    val dark = true
    return remember(dark) {
        val colors = glassTokens.getJSONObject("palette").getJSONObject(if (dark) "dark" else "light")
        fun color(role: String) = Color(android.graphics.Color.parseColor(colors.getString(role)))
        OrbitGlassPalette(dark, color("canvas"), color("surface"), color("ink"), color("muted"), color("accent"), color("sage"), color("sky"), color("sand"), color("warm"), color("alert"), color("ok"))
    }
}

/** Soft gradients are drawn behind the translucent panel. No blur is applied to
 * content or inputs, and no live framebuffer blur is needed on the phone. */
@Composable
fun OrbitGlassBackdrop(modifier: Modifier = Modifier) {
    val palette = orbitGlassPalette()
    Canvas(modifier.fillMaxSize().background(palette.canvas)) {
        val glowCenter = Offset(size.width * 0.5f, size.height * 0.36f)
        drawCircle(Brush.radialGradient(listOf(palette.accent.copy(alpha = 0.065f), Color.Transparent), glowCenter, size.maxDimension * 0.6f), size.maxDimension * 0.6f, glowCenter)
        val step = 56.dp.toPx()
        var x = 0f
        while (x < size.width) { drawLine(palette.accent.copy(alpha = 0.035f), Offset(x, 0f), Offset(x, size.height), 0.6.dp.toPx()); x += step }
        var y = 0f
        while (y < size.height) { drawLine(palette.accent.copy(alpha = 0.035f), Offset(0f, y), Offset(size.width, y), 0.6.dp.toPx()); y += step }
    }
}

fun Modifier.orbitGlassSurface(palette: OrbitGlassPalette, radius: Dp = glassPanelRadius): Modifier {
    val shape = RoundedCornerShape(radius)
    return shadow(22.dp, shape, clip = false, ambientColor = Color.Black.copy(alpha = 0.2f), spotColor = Color.Black.copy(alpha = 0.3f))
        .background(Brush.linearGradient(listOf(palette.surface.copy(alpha = 0.96f), palette.canvas.copy(alpha = 0.94f))), shape)
        .border(1.dp, palette.muted.copy(alpha = 0.22f), shape)
}

@Composable
fun glassFieldColors(palette: OrbitGlassPalette) = OutlinedTextFieldDefaults.colors(
    focusedContainerColor = palette.surface.copy(alpha = if (palette.dark) 0.45f else 0.6f),
    unfocusedContainerColor = palette.surface.copy(alpha = if (palette.dark) 0.25f else 0.4f),
    disabledContainerColor = palette.surface.copy(alpha = 0.15f),
    focusedBorderColor = palette.accent, unfocusedBorderColor = Color.White.copy(alpha = if (palette.dark) 0.22f else 0.85f),
    focusedTextColor = palette.ink, unfocusedTextColor = palette.ink,
    focusedLabelColor = palette.accent, unfocusedLabelColor = palette.muted, cursorColor = palette.accent,
)

@Composable
fun OrbitGlassBrand(palette: OrbitGlassPalette) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        OrbitLogo(Modifier.size(36.dp))
        Text("orbit", fontSize = 28.sp, fontFamily = orbitDisplay, fontWeight = FontWeight.Medium, color = palette.ink)
    }
}

fun Modifier.borderStart(color: Color) = drawWithContent { drawContent(); drawLine(color, Offset.Zero, Offset(0f, size.height), 1.dp.toPx()) }
fun Modifier.orbitCardCorners(color: Color) = drawWithContent {
    drawContent(); val length = 12.dp.toPx(); val stroke = 1.dp.toPx()
    drawLine(color, Offset(0f, length), Offset.Zero, stroke); drawLine(color, Offset.Zero, Offset(length, 0f), stroke)
    drawLine(color, Offset(size.width-length, size.height), Offset(size.width, size.height), stroke); drawLine(color, Offset(size.width, size.height), Offset(size.width, size.height-length), stroke)
}
