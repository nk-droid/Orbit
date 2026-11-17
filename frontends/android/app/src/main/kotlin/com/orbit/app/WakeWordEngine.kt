package com.orbit.app

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Process
import java.io.File
import java.util.concurrent.Executors
import kotlinx.coroutines.*
import org.json.JSONObject
import org.vosk.Model
import org.vosk.Recognizer

/** Offline phrase recognition. No PCM, recognition text, or model output is uploaded or saved. */
class WakeWordEngine(private val context: Context, private val scope: CoroutineScope) {
    private val dispatcher = Executors.newSingleThreadExecutor { Thread(it, "Orbit wake phrase") }.asCoroutineDispatcher()
    private var worker: Job? = null
    @Volatile private var input: AudioRecord? = null

    companion object {
        const val GRAMMAR = "[\"hey orbit\", \"[unk]\"]"
        fun matches(result: String): Boolean = runCatching {
            val value = JSONObject(result)
            val rows = value.optJSONArray("result") ?: return false
            ListeningPolicy.wakeMatches(value.optString("text"), (0 until rows.length()).map {
                rows.getJSONObject(it).let { row -> row.optString("word") to row.optDouble("conf", 0.0) }
            })
        }.getOrDefault(false)

        /** Copy immutable bundled assets once, outside Android's backed-up storage. */
        fun modelDirectory(context: Context): File {
            val version = context.assets.open("wake-model/orbit-model-version").bufferedReader().use { it.readText() }
            val root = File(context.noBackupFilesDir, "hey-orbit-model")
            if (File(root, ".ready").takeIf { it.exists() }?.readText() == version) return root
            val staging = File(context.noBackupFilesDir, "hey-orbit-model-copy")
            staging.deleteRecursively(); staging.mkdirs()
            fun copy(asset: String, destination: File) {
                val children = context.assets.list(asset).orEmpty()
                if (children.isEmpty()) context.assets.open(asset).use { source -> destination.outputStream().use { source.copyTo(it) } }
                else { destination.mkdirs(); children.forEach { copy("$asset/$it", File(destination, it)) } }
            }
            try {
                copy("wake-model", staging)
                File(staging, ".ready").writeText(version)
                root.deleteRecursively()
                check(staging.renameTo(root)) { "Could not install the local wake model." }
            } catch (cause: Exception) { staging.deleteRecursively(); throw cause }
            return root
        }
    }

    @SuppressLint("MissingPermission")
    fun start(ready: () -> Unit, detected: () -> Unit, failed: (String) -> Unit) {
        check(worker == null) { "Stop the previous wake listener first." }
        worker = scope.launch(dispatcher) {
            var matched = false
            try {
                runCatching { Process.setThreadPriority(Process.THREAD_PRIORITY_AUDIO) }
                Model(modelDirectory(context).absolutePath).use { model ->
                    ensureActive()
                    Recognizer(model, 16000f, GRAMMAR).use { recognizer ->
                        recognizer.setWords(true)
                        val recorder = AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.VOICE_RECOGNITION)
                            .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(16000).setChannelMask(AudioFormat.CHANNEL_IN_MONO).build())
                            .setBufferSizeInBytes(maxOf(6400, AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT) * 2)).build()
                        input = recorder
                        try {
                            check(recorder.state == AudioRecord.STATE_INITIALIZED) { "Microphone unavailable." }
                            ensureActive(); recorder.startRecording()
                            check(recorder.recordingState == AudioRecord.RECORDSTATE_RECORDING)
                            withContext(Dispatchers.Main.immediate) { ready() }
                            val bytes = ByteArray(1600)
                            while (isActive) {
                                val count = recorder.read(bytes, 0, bytes.size, AudioRecord.READ_BLOCKING)
                                ensureActive(); check(count > 0) { "Wake microphone stopped." }
                                if (recognizer.acceptWaveForm(bytes, count) && matches(recognizer.result)) { matched = true; break }
                            }
                        } finally {
                            runCatching { recorder.stop() }; recorder.release(); input = null
                        }
                    }
                }
                // The local microphone and native model are released before Live opens its microphone.
                if (matched) withContext(Dispatchers.Main.immediate) { detected() }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { if (isActive) withContext(Dispatchers.Main.immediate) { failed("Hey Orbit could not listen. Check microphone access and available storage, then enable it again.") } }
        }
    }

    suspend fun stop() {
        val previous = worker; worker = null
        previous?.cancel()
        // Unblock READ_BLOCKING before waiting; never run two microphone owners at once.
        runCatching { input?.stop() }
        previous?.join()
    }
}
