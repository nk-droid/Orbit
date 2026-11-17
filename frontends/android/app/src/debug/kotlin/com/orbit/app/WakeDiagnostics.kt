package com.orbit.app

import android.content.Intent
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.*
import org.vosk.Model
import org.vosk.Recognizer

/** Explicit offline check of the actual Android/JNI decoder; never opens the microphone. */
fun ComponentActivity.checkWakeDiagnostics(intent: Intent, runtime: OrbitRuntime) {
    if (!intent.getBooleanExtra("check_wake", false)) return
    intent.removeExtra("check_wake")
    if (runtime.voice.active || runtime.wakeArmed) { Log.i("OrbitWakeCheck", "Skipped: listening is active"); return }
    lifecycleScope.launch(Dispatchers.IO) {
        try {
            Model(WakeWordEngine.modelDirectory(applicationContext).absolutePath).use { model ->
                val cases = linkedMapOf("hey-orbit" to true, "hey-orbit-india" to true, "ordinary-speech" to false, "orbit-only" to false)
                var passed = 0
                for ((name, expected) in cases) {
                    var detected = false
                    Recognizer(model, 16000f, WakeWordEngine.GRAMMAR).use { recognizer ->
                        recognizer.setWords(true)
                        assets.open("wake-check/$name.pcm").use { source ->
                            val bytes = ByteArray(1600)
                            while (true) {
                                val count = source.read(bytes); if (count < 0) break
                                if (recognizer.acceptWaveForm(bytes, count) && WakeWordEngine.matches(recognizer.result)) detected = true
                            }
                        }
                    }
                    if (detected == expected) passed++
                    Log.i("OrbitWakeCheck", "$name expected=$expected detected=$detected")
                }
                Log.i("OrbitWakeCheck", "Offline wake check: $passed/${cases.size} passed; microphone never opened")
            }
        } catch (_: Exception) { Log.e("OrbitWakeCheck", "Offline wake check failed to initialize") }
    }
}
