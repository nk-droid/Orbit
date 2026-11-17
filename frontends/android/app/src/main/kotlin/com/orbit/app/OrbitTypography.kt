package com.orbit.app

import androidx.compose.material3.Typography
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight

val orbitBody = FontFamily(Font(R.font.ibm_plex_sans_regular, FontWeight.Normal), Font(R.font.ibm_plex_sans_medium, FontWeight.Medium))
val orbitDisplay = FontFamily(Font(R.font.chakra_petch_medium, FontWeight.Medium))
val orbitMono = FontFamily(Font(R.font.ibm_plex_mono_regular))
fun orbitTypography(): Typography {
    val base = Typography()
    return base.copy(
        displayLarge = base.displayLarge.copy(fontFamily = orbitDisplay), displayMedium = base.displayMedium.copy(fontFamily = orbitDisplay), displaySmall = base.displaySmall.copy(fontFamily = orbitDisplay),
        headlineLarge = base.headlineLarge.copy(fontFamily = orbitDisplay), headlineMedium = base.headlineMedium.copy(fontFamily = orbitDisplay), headlineSmall = base.headlineSmall.copy(fontFamily = orbitDisplay),
        titleLarge = base.titleLarge.copy(fontFamily = orbitDisplay), titleMedium = base.titleMedium.copy(fontFamily = orbitDisplay), titleSmall = base.titleSmall.copy(fontFamily = orbitDisplay),
        bodyLarge = base.bodyLarge.copy(fontFamily = orbitBody), bodyMedium = base.bodyMedium.copy(fontFamily = orbitBody), bodySmall = base.bodySmall.copy(fontFamily = orbitBody),
        labelLarge = base.labelLarge.copy(fontFamily = orbitDisplay), labelMedium = base.labelMedium.copy(fontFamily = orbitBody), labelSmall = base.labelSmall.copy(fontFamily = orbitMono),
    )
}
