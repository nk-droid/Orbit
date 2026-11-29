package com.orbit.app

import android.app.*
import android.content.*
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.*
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import java.io.ByteArrayOutputStream
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.max
import kotlin.math.roundToInt

/** Only a fresh UI/OS-approved projection is accepted; never sticky or boot-restored. */
class ScreenCaptureService : Service() {
    companion object {
        private const val CHANNEL = "orbit-local-screen"
        private const val NOTE = 4105
        fun ensureChannel(context: Context) { context.getSystemService(NotificationManager::class.java).createNotificationChannel(NotificationChannel(CHANNEL, "Orbit local screen sharing", NotificationManager.IMPORTANCE_LOW)) }
        fun notificationsVisible(context: Context) = NotificationManagerCompat.from(context).areNotificationsEnabled() && context.getSystemService(NotificationManager::class.java).getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE
    }
    private val runtime get() = (application as OrbitApplication).runtime
    private val main = Handler(Looper.getMainLooper())
    private val thread = HandlerThread("Orbit local screen frames")
    private lateinit var frames: Handler
    private var projection: MediaProjection? = null
    private var display: VirtualDisplay? = null
    private var reader: ImageReader? = null
    private var grantId = ""
    private var ownProjectionStop = false
    private val busy = AtomicBoolean(false)
    private val readerLock = Any()
    private val screenOff = object : BroadcastReceiver() { override fun onReceive(context: Context?, intent: Intent?) { runtime.screen.sourceLost() } }
    private val watchdog = object : Runnable {
        override fun run() {
            if (getSystemService(KeyguardManager::class.java).isDeviceLocked || runtime.screen.active(grantId) == null || !notificationsVisible(this@ScreenCaptureService)) { runtime.screen.sourceLost(); stopSelf(); return }
            main.postDelayed(this, 500)
        }
    }
    override fun onCreate() {
        super.onCreate(); thread.start(); frames = Handler(thread.looper); ensureChannel(this)
        if (Build.VERSION.SDK_INT >= 33) registerReceiver(screenOff, IntentFilter(Intent.ACTION_SCREEN_OFF), RECEIVER_NOT_EXPORTED)
        else @Suppress("DEPRECATION") registerReceiver(screenOff, IntentFilter(Intent.ACTION_SCREEN_OFF))
    }
    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == "STOP") { runtime.screen.stop(); stopSelf(); return START_NOT_STICKY }
        if (projection != null) return START_NOT_STICKY
        grantId = intent?.getStringExtra("grant_id").orEmpty()
        val grant = runtime.screen.active(grantId)
        val data = if (Build.VERSION.SDK_INT >= 33) intent?.getParcelableExtra("projection_data", Intent::class.java) else @Suppress("DEPRECATION") intent?.getParcelableExtra("projection_data")
        if (grant == null || data == null || !notificationsVisible(this)) { stopSelf(); return START_NOT_STICKY }
        return try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(NOTE, notification("Screen sharing · local model only"), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
            else startForeground(NOTE, notification("Screen sharing · local model only"))
            val manager = getSystemService(MediaProjectionManager::class.java)
            projection = manager.getMediaProjection(intent!!.getIntExtra("result_code", Activity.RESULT_CANCELED), data)
            projection!!.registerCallback(object : MediaProjection.Callback() {
                override fun onStop() { if (!ownProjectionStop) { runtime.screen.sourceLost(); stopSelf() } }
                override fun onCapturedContentResize(width: Int, height: Int) { if (display != null) resize(width, height) }
            }, main)
            val metrics = resources.displayMetrics
            makeReader(metrics.widthPixels, metrics.heightPixels)
            // One virtual display per fresh OS projection token; resizing reuses it.
            display = projection!!.createVirtualDisplay("Orbit local analysis", reader!!.width, reader!!.height, metrics.densityDpi, DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, reader!!.surface, null, main)
            runtime.screen.sourceStarted(grantId); main.post(watchdog)
            START_NOT_STICKY
        } catch (_: Exception) { runtime.screen.sourceLost(); runtime.screen.fail("Android stopped or refused sharing. Choose a fresh OS source to retry; session approval is remembered."); stopSelf(); START_NOT_STICKY }
    }
    private fun makeReader(width: Int, height: Int) {
        val scale = minOf(1.0, 1440.0 / max(width, height))
        reader = ImageReader.newInstance(max(2, (width * scale).roundToInt()), max(2, (height * scale).roundToInt()), PixelFormat.RGBA_8888, 2).apply {
            setOnImageAvailableListener({ source -> readFrame(source) }, frames)
        }
    }
    private fun resize(width: Int, height: Int) {
        if (width <= 0 || height <= 0 || ownProjectionStop) return
        synchronized(readerLock) {
            display?.surface = null; reader?.close(); makeReader(width, height)
            display?.resize(reader!!.width, reader!!.height, resources.displayMetrics.densityDpi); display?.surface = reader!!.surface
        }
    }
    private fun readFrame(source: ImageReader) {
        var bytes: ByteArray? = null
        var active: ScreenAnalysis? = null
        synchronized(readerLock) {
            val image = runCatching { source.acquireLatestImage() }.getOrNull() ?: return
            image.use {
                if (getSystemService(KeyguardManager::class.java).isDeviceLocked) { main.post { runtime.screen.sourceLost() }; return }
                val request = runtime.screen.analysisFor(grantId) ?: return
                if (!busy.compareAndSet(false, true)) return
                if (!request.claim(runtime.screen.owner, SystemClock.elapsedRealtime())) { busy.set(false); return }
                try {
                    val plane = image.planes[0]; val paddedWidth = plane.rowStride / plane.pixelStride
                    val padded = Bitmap.createBitmap(paddedWidth, image.height, Bitmap.Config.ARGB_8888)
                    padded.copyPixelsFromBuffer(plane.buffer)
                    val bitmap = Bitmap.createBitmap(padded, 0, 0, image.width, image.height)
                    val output = ByteArrayOutputStream(); bitmap.compress(Bitmap.CompressFormat.JPEG, 75, output)
                    if (bitmap !== padded) bitmap.recycle(); padded.recycle()
                    bytes = output.toByteArray(); active = request
                    require(bytes!!.size <= 2_097_152)
                } catch (_: Exception) { busy.set(false); main.post { runtime.screen.fail("The selected screen frame could not be processed locally.") }; return }
            }
        }
        val request = active ?: return; val jpeg = bytes ?: return
        main.post {
            if (runtime.screen.analysisFor(grantId) !== request) { jpeg.fill(0); busy.set(false); return@post }
            getSystemService(NotificationManager::class.java).notify(NOTE, notification("Analyzing locally · session screen access on"))
            runtime.screen.process(request, jpeg) {
                busy.set(false)
                if (runtime.screen.active(grantId) != null && runtime.screen.sourceReady) getSystemService(NotificationManager::class.java).notify(NOTE, notification(if (runtime.screen.phase == "sharing") "Watching locally · session screen access on" else "Screen access ready · local model only"))
            }
        }
    }
    private fun stopProjection() {
        ownProjectionStop = true
        synchronized(readerLock) { display?.release(); display = null; reader?.close(); reader = null }
        projection?.stop(); projection = null
    }
    private fun notification(text: String): Notification {
        val stop = PendingIntent.getService(this, NOTE, Intent(this, ScreenCaptureService::class.java).setAction("STOP"), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val open = PendingIntent.getActivity(this, NOTE, Intent(this, MainActivity::class.java), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        return NotificationCompat.Builder(this, CHANNEL).setSmallIcon(R.drawable.ic_orbit_notification).setColor(this.getColor(R.color.orbit_accent)).setContentTitle("Orbit screen awareness").setContentText(text).setContentIntent(open)
            .setOngoing(true).setVisibility(NotificationCompat.VISIBILITY_PRIVATE).addAction(0, "Stop", stop).setDeleteIntent(stop).build()
    }
    override fun onDestroy() {
        main.removeCallbacks(watchdog); stopProjection(); runCatching { unregisterReceiver(screenOff) }; thread.quitSafely()
        if (runtime.screen.grant?.id == grantId) runtime.screen.sourceLost()
        super.onDestroy()
    }
    override fun onTaskRemoved(rootIntent: Intent?) { runtime.screen.stop(); stopSelf(); super.onTaskRemoved(rootIntent) }
    override fun onBind(intent: Intent?) = null
}
