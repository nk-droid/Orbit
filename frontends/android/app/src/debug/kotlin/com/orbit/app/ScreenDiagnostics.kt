package com.orbit.app

import android.app.Activity
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.net.Uri
import android.util.Log
import java.io.ByteArrayOutputStream
import kotlinx.coroutines.*

/** Explicit debug-only synthetic inference; cannot capture any display or accept image paths. */
fun checkScreenDiagnostics(activity: Activity, intent: Intent, runtime: OrbitRuntime) {
    if (!intent.getBooleanExtra("check_screen_model", false)) return
    intent.removeExtra("check_screen_model")
    if (runtime.voice.active || runtime.wakeArmed || runtime.screen.privateMode) { Log.i("OrbitScreenCheck", "SKIP: a real conversation or screen session is active."); return }
    if (!LocalScreenModel(activity.applicationContext).installed) { Log.i("OrbitScreenCheck", "SETUP: install the local model in Orbit first."); return }
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    scope.launch {
        val model = LocalScreenModel(activity.applicationContext)
        try {
            val bitmap = Bitmap.createBitmap(900, 600, Bitmap.Config.ARGB_8888)
            val canvas = Canvas(bitmap); canvas.drawColor(Color.WHITE)
            val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.BLACK; textSize = 48f }
            canvas.drawText("ORBIT LOCAL TEST", 50f, 100f, paint)
            canvas.drawText("Status: READY", 50f, 200f, paint)
            canvas.drawText("Total: 42", 50f, 300f, paint)
            val stream = ByteArrayOutputStream(); bitmap.compress(Bitmap.CompressFormat.JPEG, 90, stream); bitmap.recycle()
            model.prepare()
            val answer = model.analyze(stream.toByteArray(), "Read the Status and Total in this synthetic test image.")
            check(answer.contains("42") && answer.contains("ready", ignoreCase = true))
            Log.i("OrbitScreenCheck", "PASS: actual on-device vision read the synthetic Status and Total; no screen capture, cloud inference, or microphone was used.")
        } catch (cause: Exception) { Log.w("OrbitScreenCheck", "FAIL: synthetic-only local model check; no screen was captured.", cause) }
        finally { model.close(); scope.cancel() }
    }
}
