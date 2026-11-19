package com.orbit.app
import android.Manifest
import android.app.Application
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import androidx.core.content.ContextCompat
import androidx.core.location.LocationManagerCompat
import androidx.core.os.CancellationSignal
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.Executor
import kotlin.coroutines.resume
sealed interface CoarseLocation { data class Ok(val lat: Double, val lng: Double) : CoarseLocation; data class Unavailable(val message: String) : CoarseLocation }
/** Approximate location for "near me": ACCESS_COARSE_LOCATION only, asked for on first use, rounded to two decimals, and never stored. */
class LocationHelper(private val application: Application) {
    /** Set by the activity so the permission dialog can be shown. Receives a callback with the user's answer. */
    var requestPermission: (((Boolean) -> Unit) -> Unit)? = null
    private var recent: Triple<Long, Double, Double>? = null
    fun forget() { recent = null }
    private fun granted() = ContextCompat.checkSelfPermission(application, Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED
    suspend fun coarse(): CoarseLocation {
        recent?.let { (at, lat, lng) -> if (System.currentTimeMillis() - at < 300_000) return CoarseLocation.Ok(lat, lng) }
        if (!granted()) {
            val ask = requestPermission ?: return CoarseLocation.Unavailable("Location isn't available here. Ask the user for a city or area.")
            val answer = suspendCancellableCoroutine<Boolean> { continuation -> ask { continuation.resume(it) } }
            if (!answer) return CoarseLocation.Unavailable("Location access is off. Ask the user for a city or area instead.")
        }
        val manager = application.getSystemService(LocationManager::class.java) ?: return CoarseLocation.Unavailable("Location isn't available. Ask the user for a city or area.")
        val provider = listOf(LocationManager.NETWORK_PROVIDER, LocationManager.PASSIVE_PROVIDER).firstOrNull { runCatching { manager.isProviderEnabled(it) }.getOrDefault(false) }
            ?: return CoarseLocation.Unavailable("Location is turned off on this device. Ask the user for a city or area.")
        val fix: Location? = try {
            runCatching { manager.getLastKnownLocation(provider) }.getOrNull()?.takeIf { System.currentTimeMillis() - it.time < 300_000 }
                ?: withTimeoutOrNull(10_000) {
                    suspendCancellableCoroutine { continuation ->
                        val signal = CancellationSignal(); continuation.invokeOnCancellation { signal.cancel() }
                        LocationManagerCompat.getCurrentLocation(manager, provider, signal, Executor { it.run() }) { continuation.resume(it) }
                    }
                }
        } catch (_: SecurityException) { null }
        fix ?: return CoarseLocation.Unavailable("Finding the location took too long. Ask the user for a city or area.")
        val lat = GoogleModel.roundCoarse(fix.latitude); val lng = GoogleModel.roundCoarse(fix.longitude)
        recent = Triple(System.currentTimeMillis(), lat, lng)
        return CoarseLocation.Ok(lat, lng)
    }
}
