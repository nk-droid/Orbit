package com.orbit.app

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.os.Bundle
import com.google.firebase.auth.FirebaseAuth
import org.json.JSONObject

/** User-tapped web handoff. Never starts a microphone, arms wake listening, or changes accounts. */
class BrowserLinkActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        try {
            val uri = intent.data ?: error("Invalid Orbit browser link.")
            require(uri.toString().length <= 12000 && uri.scheme == "orbit-browser" && uri.host == "chrome" && uri.path in listOf("", "/") && uri.fragment == null && uri.port == -1 && uri.userInfo == null && uri.queryParameterNames == setOf("request") && uri.getQueryParameters("request").size == 1) { "Invalid Orbit browser link." }
            val args = JSONObject(uri.getQueryParameter("request") ?: error("Missing browser request."))
            val request = ChromeRequest.parse(args.keys().asSequence().associateWith { args.get(it) })
            require(request.action !in listOf("capabilities", "profiles")) { "Chrome on Android has one profile and no Guest mode." }
            require(FirebaseAuth.getInstance().currentUser?.isEmailVerified == true) { "Sign in to Orbit, then tap the web browser request again." }
            AlertDialog.Builder(this).setTitle("Open Chrome from Orbit web?")
                .setMessage("Normal Chrome profile\n${request.destination ?: "Open Chrome"}\n\nOnly continue if you requested this browser action.")
                .setNegativeButton("Cancel") { _, _ -> finish() }.setOnCancelListener { finish() }
                .setPositiveButton("Open Chrome") { _, _ ->
                    try {
                        check(FirebaseAuth.getInstance().currentUser?.isEmailVerified == true) { "Sign in to Orbit first." }
                        ChromeActions(this).openImmediately(args); finish()
                    } catch (cause: Exception) { showError(Plain.of(cause, "Could not open Chrome.")) }
                }.show()
        } catch (cause: Exception) { showError(Plain.of(cause, "Invalid browser request.")) }
    }
    private fun showError(message: String) {
        AlertDialog.Builder(this).setTitle("Chrome request").setMessage(message).setOnCancelListener { finish() }
            .setNegativeButton("Close") { _, _ -> finish() }
            .setPositiveButton("Open Orbit") { _, _ -> startActivity(Intent(this, MainActivity::class.java)); finish() }.show()
    }
}
