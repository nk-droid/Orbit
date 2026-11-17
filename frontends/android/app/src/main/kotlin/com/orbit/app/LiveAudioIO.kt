package com.orbit.app

import android.annotation.SuppressLint
import android.media.*
import android.media.audiofx.AcousticEchoCanceler
import android.os.Process
import android.os.SystemClock
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicLong
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel

/** Bounded PCM playback with pre-roll; hardware capture is created only on explicit consent. */
class LiveAudioIO(private val scope: CoroutineScope, private val failed: (String) -> Unit) {
    private data class Chunk(val epoch: Long, val bytes: ByteArray)
    private val chunks = Channel<Chunk>(256)
    private val epoch = AtomicLong()
    private val outputLock = Any()
    private val writtenFrames = AtomicLong()
    private val receivedBytes = AtomicLong()
    private val resumeMicAt = AtomicLong()
    private val cueMutedUntil = AtomicLong()
    fun suppressReadyTone() { cueMutedUntil.set(SystemClock.elapsedRealtime() + 250) }
    @Volatile var protectReplies = BuildConfig.VOICE_PROTECT_REPLIES
    val replyProtected: Boolean get() {
        if (!protectReplies) return false
        val now = SystemClock.elapsedRealtime()
        if (playing) resumeMicAt.updateAndGet { maxOf(it, now + BuildConfig.VOICE_ECHO_GUARD_MS) }
        return now < resumeMicAt.get()
    }
    private val outputDispatcher = Executors.newSingleThreadExecutor { Thread(it, "Orbit playback") }.asCoroutineDispatcher()
    private val inputDispatcher = Executors.newSingleThreadExecutor { Thread(it, "Orbit capture") }.asCoroutineDispatcher()
    private val preRollFrames = 24_000L * BuildConfig.VOICE_PLAYBACK_BUFFER_MS.coerceIn(80, 500) / 1000
    @Volatile private var writing = false
    @Volatile private var closed = false
    private var recorder: AudioRecord? = null
    private var echo: AcousticEchoCanceler? = null
    private var capture: Job? = null
    private val track = AudioTrack.Builder()
        .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
        .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(24000).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
        .setTransferMode(AudioTrack.MODE_STREAM)
        .setBufferSizeInBytes(maxOf(19_200, (preRollFrames * 2 + 4096).toInt(), AudioTrack.getMinBufferSize(24000, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT) * 2)).build()
    private fun pendingFrames(): Long = synchronized(outputLock) { if (closed) 0 else (writtenFrames.get() - (track.playbackHeadPosition.toLong() and 0xffffffffL)).coerceAtLeast(0) }
    val playing: Boolean get() = !closed && (writing || pendingFrames() > 0)
    val diagnostics: String get() = if (closed) "closed" else "receivedBytes=${receivedBytes.get()} underruns=${track.underrunCount}"
    private val playback: Job
    init {
        check(track.state == AudioTrack.STATE_INITIALIZED) { "Audio output is unavailable." }
        playback = scope.launch(outputDispatcher) {
            runCatching { Process.setThreadPriority(Process.THREAD_PRIORITY_AUDIO) }
            try {
                for (chunk in chunks) {
                    if (closed || chunk.epoch != epoch.get()) continue
                    if (chunk.bytes.isEmpty()) {
                        // Flush short answers too; a reply need not fill the entire pre-roll.
                        synchronized(outputLock) { if (!closed && chunk.epoch == epoch.get() && pendingFrames() > 0 && track.playState != AudioTrack.PLAYSTATE_PLAYING) track.play() }
                        while (!closed && chunk.epoch == epoch.get() && pendingFrames() > 0) delay(5)
                        synchronized(outputLock) {
                            if (!closed && chunk.epoch == epoch.get()) {
                                resumeMicAt.updateAndGet { maxOf(it, SystemClock.elapsedRealtime() + BuildConfig.VOICE_ECHO_GUARD_MS) }
                                track.pause()
                            }
                        }
                        continue
                    }
                    writing = true
                    var offset = 0
                    while (offset < chunk.bytes.size && !closed && chunk.epoch == epoch.get()) {
                        val count = synchronized(outputLock) {
                            if (closed || chunk.epoch != epoch.get()) null else {
                                val awaitingPreRoll = track.playState != AudioTrack.PLAYSTATE_PLAYING
                                val needed = if (awaitingPreRoll) (preRollFrames - pendingFrames()).coerceAtLeast(1) * 2 else 4096L
                                val length = minOf(chunk.bytes.size - offset, 4096, needed.toInt())
                                // Nonblocking writes let interruption/flush share this lock without freezing Main.
                                val copied = track.write(chunk.bytes, offset, length, AudioTrack.WRITE_NON_BLOCKING)
                                if (copied > 0) {
                                    writtenFrames.addAndGet(copied.toLong() / 2)
                                    if (track.playState != AudioTrack.PLAYSTATE_PLAYING && pendingFrames() >= preRollFrames) track.play()
                                }
                                copied
                            }
                        } ?: break
                        if (count < 0) { if (!closed && chunk.epoch == epoch.get()) error("Audio playback stopped ($count)."); break }
                        if (count == 0) { delay(2); continue }
                        offset += count
                    }
                    writing = false
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { if (!closed) failed("Audio output stopped. Tap Orbit to try again.") }
            finally { writing = false }
        }
    }
    suspend fun play(bytes: ByteArray) {
        val current = epoch.get()
        receivedBytes.addAndGet(bytes.size.toLong())
        // Bound queue memory and apply backpressure rather than cutting off long replies.
        var offset = 0
        while (!closed && current == epoch.get() && offset < bytes.size) {
            val end = minOf(offset + 4096, bytes.size)
            chunks.send(Chunk(current, bytes.copyOfRange(offset, end))); offset = end
        }
    }
    suspend fun finishTurn() { if (!closed) chunks.send(Chunk(epoch.get(), byteArrayOf())) }
    fun interrupt() {
        if (closed) return
        synchronized(outputLock) {
            epoch.incrementAndGet()
            while (chunks.tryReceive().isSuccess) {}
            track.pause(); track.flush(); writtenFrames.set(0); writing = false
            resumeMicAt.updateAndGet { maxOf(it, SystemClock.elapsedRealtime() + BuildConfig.VOICE_ECHO_GUARD_MS) }
        }
    }
    @SuppressLint("MissingPermission")
    fun enableMic(send: suspend (ByteArray) -> Unit) {
        if (recorder != null) return
        val input = AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.VOICE_COMMUNICATION)
            .setAudioFormat(AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT).setSampleRate(16000).setChannelMask(AudioFormat.CHANNEL_IN_MONO).build())
            .setBufferSizeInBytes(maxOf(6400, AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT) * 2)).build()
        if (input.state != AudioRecord.STATE_INITIALIZED) { input.release(); error("The microphone is unavailable. You can still type.") }
        recorder = input
        try {
            if (AcousticEchoCanceler.isAvailable()) echo = AcousticEchoCanceler.create(input.audioSessionId)?.also { it.enabled = true }
            input.startRecording()
            check(input.recordingState == AudioRecord.RECORDSTATE_RECORDING) { "The microphone could not start." }
        } catch (error: Exception) { disableMic(); throw error }
        capture = scope.launch(inputDispatcher) {
            runCatching { Process.setThreadPriority(Process.THREAD_PRIORITY_AUDIO) }
            try {
                val bytes = ByteArray(1280)
                while (isActive && !closed) {
                    val count = input.read(bytes, 0, bytes.size, AudioRecord.READ_BLOCKING)
                    check(count > 0) { "Microphone capture stopped." }
                    // Keep the realtime stream alive with silence while the speaker is active.
                    // This prevents playback echo from becoming a new user turn.
                    send(if (replyProtected || SystemClock.elapsedRealtime() < cueMutedUntil.get()) ByteArray(count) else bytes.copyOf(count))
                }
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { if (isActive && !closed) failed("The microphone stopped. You can type or start voice again.") }
        }
    }
    private fun disableMic() {
        capture?.cancel(); capture = null
        recorder?.let { try { it.stop() } catch (_: Exception) {}; it.release() }; recorder = null
        echo?.release(); echo = null
    }
    fun close() {
        if (closed) return
        closed = true; disableMic(); chunks.close(); playback.cancel()
        synchronized(outputLock) { try { track.pause(); track.flush() } catch (_: Exception) {}; track.release() }
        outputDispatcher.close(); inputDispatcher.close()
    }
}
