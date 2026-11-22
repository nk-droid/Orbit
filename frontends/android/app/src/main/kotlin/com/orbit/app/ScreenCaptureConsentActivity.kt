package com.orbit.app

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import kotlinx.coroutines.*

/** Nonexported UI entry point. A model cannot start or approve this activity. */
class ScreenCaptureConsentActivity : ComponentActivity() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val runtime get() = (application as OrbitApplication).runtime
    private var active: ScreenGrant? = null
    private var handedOff = false
    private val notifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) chooseSource() else fail("A visible screen-sharing notification is required. Allow notifications and request capture again.")
    }
    private val projection = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        val grant = active
        if (result.resultCode != Activity.RESULT_OK || result.data == null || grant == null || runtime.screen.active(grant.id) !== grant) { cancel(); return@registerForActivityResult }
        try {
            ContextCompat.startForegroundService(this, Intent(this, ScreenCaptureService::class.java)
                .putExtra("grant_id", grant.id).putExtra("result_code", result.resultCode).putExtra("projection_data", result.data))
            handedOff = true; finish()
        } catch (_: Exception) { fail("Android could not start screen sharing. No cloud fallback was used.") }
    }
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        active = runtime.screen.confirm(intent.getStringExtra("request_id").orEmpty())
        val grant = active ?: run { finish(); return }
        runtime.stopAll() // Stop cloud microphone, wake detection, and queued external actions first.
        setContent {
            MaterialTheme(colorScheme = darkColorScheme()) {
                Surface(Modifier.fillMaxSize()) { Column(Modifier.padding(28.dp), verticalArrangement = Arrangement.Center) {
                    Text("Preparing on-device screen analysis", style = MaterialTheme.typography.titleLarge)
                    Spacer(Modifier.height(16.dp)); CircularProgressIndicator()
                    Spacer(Modifier.height(16.dp)); Text("The local model is loading. No screen has been captured. Android will ask you to choose a source next.")
                    OrbitButton(kind = OrbitButtonKind.Quiet, onClick = { cancel() }) { Text("Cancel") }
                } }
            }
        }
        scope.launch {
            try {
                runtime.screen.prepare(grant)
                ScreenCaptureService.ensureChannel(this@ScreenCaptureConsentActivity)
                if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(this@ScreenCaptureConsentActivity, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) notifications.launch(Manifest.permission.POST_NOTIFICATIONS)
                else chooseSource()
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (_: Exception) { fail("The on-device vision model could not load. Check the downloaded model, available memory, and file access. Nothing was captured.") }
        }
    }
    private fun chooseSource() {
        val grant = active
        if (grant == null || runtime.screen.active(grant.id) !== grant) { finish(); return }
        if (!ScreenCaptureService.notificationsVisible(this)) { fail("Enable Orbit’s screen-sharing notification channel before capture."); return }
        projection.launch(getSystemService(MediaProjectionManager::class.java).createScreenCaptureIntent())
    }
    private fun fail(message: String) { if (active === runtime.screen.grant) run { runtime.screen.sourceLost(); runtime.screen.fail(message) }; handedOff = true; finish() }
    private fun cancel() { if (active === runtime.screen.grant) runtime.screen.sourceLost(); handedOff = true; finish() }
    override fun onDestroy() {
        scope.cancel()
        if (!handedOff && !isChangingConfigurations && active === runtime.screen.grant) runtime.screen.sourceLost()
        super.onDestroy()
    }
}
