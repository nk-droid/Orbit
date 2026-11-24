package com.orbit.app
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import com.google.firebase.FirebaseApp
import com.google.firebase.ai.DownloadStatus
import com.google.firebase.ai.FirebaseAI
import com.google.firebase.ai.InferenceMode
import com.google.firebase.ai.OnDeviceConfig
import com.google.firebase.ai.OnDeviceModelStatus
import com.google.firebase.ai.type.GenerativeBackend
import com.google.firebase.ai.type.PublicPreviewAPI
import kotlinx.coroutines.CancellationException

/**
 * Whether this phone can run Gemini Nano through Firebase AI Logic (ML Kit Prompt API on AICore), and its download.
 * Holds no prompt or answer: screen awareness (NanoVision) and the hybrid runner (HybridTask) each keep their own model.
 * Phones that AICore doesn't support (for example a Galaxy S23 FE) report "unavailable", and Orbit uses its other local
 * path: LiteRT-LM with FastVLM for the screen, and the per-device cloud setting for hybrid tasks (spec: hybrid-inference).
 */
@OptIn(PublicPreviewAPI::class)
object GeminiNano {
    /** "unknown" until checked, then "available", "downloadable", "downloading" or "unavailable". */
    var state by mutableStateOf("unknown"); private set
    var downloadedBytes by mutableStateOf(0L); private set
    var totalBytes by mutableStateOf(0L); private set
    var modelName by mutableStateOf(""); private set
    var error by mutableStateOf(""); private set
    val ready get() = state == "available"

    /** A model handle used only for status, download and warm-up. ONLY_ON_DEVICE: it can't reach a cloud model. */
    private val probe by lazy {
        runCatching {
            FirebaseAI.getInstance(FirebaseApp.getInstance(), GenerativeBackend.googleAI(), true)
                .generativeModel(STATUS_MODEL, onDeviceConfig = OnDeviceConfig(mode = InferenceMode.ONLY_ON_DEVICE)).onDeviceExtension
        }.getOrNull()
    }
    private const val STATUS_MODEL = "gemini-3.8-flash"  // required by the SDK's signature; never called in ONLY_ON_DEVICE mode

    fun label(status: OnDeviceModelStatus) = when (status) {
        OnDeviceModelStatus.AVAILABLE -> "available"
        OnDeviceModelStatus.DOWNLOADABLE -> "downloadable"
        OnDeviceModelStatus.DOWNLOADING -> "downloading"
        else -> "unavailable"
    }

    suspend fun refresh(): String {
        val extension = probe ?: return "unavailable".also { state = it }
        state = try { label(extension.checkStatus()) } catch (cancelled: CancellationException) { throw cancelled } catch (_: Exception) { "unavailable" }
        if (state == "available" && modelName.isEmpty()) modelName = runCatching { extension.getModelName() }.getOrDefault("")
        return state
    }

    /** Starts the AICore download (shared by every app on the phone). Only a user button calls this. */
    suspend fun download() {
        val extension = probe ?: return
        if (state != "downloadable") return
        error = ""; state = "downloading"
        try {
            extension.download().collect { status ->
                when (status) {
                    is DownloadStatus.DownloadStarted -> totalBytes = status.bytesToDownload
                    is DownloadStatus.DownloadInProgress -> downloadedBytes = status.totalBytesDownloaded
                    is DownloadStatus.DownloadFailed -> error = "Gemini Nano couldn't download. Check the connection and free storage, then try again."
                    else -> {}
                }
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { error = "Gemini Nano couldn't download. Check the connection and free storage, then try again." }
        refresh()
    }

    /** Loads the model into memory ahead of the first request. Failures just mean a slower first answer. */
    suspend fun warmUp() { if (ready) runCatching { probe?.warmUp() } }
}
