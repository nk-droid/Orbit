package com.orbit.app

import android.app.Application
import com.google.firebase.FirebaseApp

class OrbitApplication : Application() {
    val runtime by lazy { OrbitRuntime(this) }
    override fun onCreate() {
        super.onCreate()
        val app = FirebaseApp.initializeApp(this) ?: return
        configureAppCheck(app)
    }
}
