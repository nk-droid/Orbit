package com.orbit.app

import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.util.Log
import com.google.mlkit.genai.common.DownloadStatus
import com.google.mlkit.genai.common.FeatureStatus
import com.google.mlkit.genai.prompt.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.collect

/** Explicit Nano install/check experiment. No screen capture, cloud client, or real image input. */
fun checkNanoDiagnostics(activity: Activity, intent: Intent, runtime: OrbitRuntime) {
    if (!intent.getBooleanExtra("check_nano_model", false)) return
    intent.removeExtra("check_nano_model")
    if (runtime.voice.active || runtime.wakeArmed || runtime.screen.privateMode) { Log.i("OrbitNanoCheck", "SKIP: a real conversation or screen session is active."); return }
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    scope.launch {
        var model: GenerativeModel? = null
        var image: Bitmap? = null
        try {
            delay(800)
            check(activity.hasWindowFocus()) { "Keep Orbit foreground and the device unlocked for this on-device SDK check." }
            val local = Generation.getClient(); model = local
            var status = withTimeout(30_000) { local.checkStatus() }
            val name = when (status) {
                FeatureStatus.AVAILABLE -> "AVAILABLE"
                FeatureStatus.DOWNLOADABLE -> "DOWNLOADABLE"
                FeatureStatus.DOWNLOADING -> "DOWNLOADING"
                FeatureStatus.UNAVAILABLE -> "UNAVAILABLE"
                else -> "UNKNOWN"
            }
            Log.i("OrbitNanoCheck", "Official ML Kit Gemini Nano status: $name")
            if (status == FeatureStatus.UNAVAILABLE) {
                Log.i("OrbitNanoCheck", "UNAVAILABLE: no supported Gemini Nano model can be installed through this API on the current device. No capture or cloud inference attempted.")
                return@launch
            }
            if (status == FeatureStatus.DOWNLOADABLE || status == FeatureStatus.DOWNLOADING) {
                withTimeout(900_000) {
                    local.download().collect { event ->
                        when (event) {
                            is DownloadStatus.DownloadStarted -> Log.i("OrbitNanoCheck", "Official Nano model download started: ${event.bytesToDownload} bytes")
                            is DownloadStatus.DownloadFailed -> throw event.e
                            is DownloadStatus.DownloadCompleted -> Log.i("OrbitNanoCheck", "Official Nano model download completed")
                            else -> Unit
                        }
                    }
                }
                status = local.checkStatus()
            }
            check(status == FeatureStatus.AVAILABLE) { "Nano is not ready after the official download attempt." }
            val bitmap = Bitmap.createBitmap(900, 600, Bitmap.Config.ARGB_8888); image = bitmap
            val canvas = Canvas(bitmap); canvas.drawColor(Color.WHITE)
            val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.BLACK; textSize = 48f }
            canvas.drawText("ORBIT LOCAL TEST", 50f, 100f, paint)
            canvas.drawText("Status: READY", 50f, 200f, paint)
            canvas.drawText("Total: 42", 50f, 300f, paint)
            val request = GenerateContentRequest.Builder(ImagePart(bitmap), TextPart("Read the Status and Total in this generated test image.")).apply { maxOutputTokens = 192; temperature = 0.0f }.build()
            val answer = withTimeout(90_000) { local.generateContent(request) }.candidates.firstOrNull()?.text.orEmpty()
            check(answer.contains("42") && answer.contains("ready", ignoreCase = true)) { "Nano did not read the generated fixture correctly." }
            Log.i("OrbitNanoCheck", "PASS: actual Gemini Nano image inference completed locally on a synthetic image; no screen was captured.")
        } catch (cause: Exception) { Log.w("OrbitNanoCheck", "Nano install/availability/synthetic inference check did not complete. No screen capture or cloud fallback.", cause) }
        finally { model?.close(); image?.recycle(); scope.cancel() }
    }
}
