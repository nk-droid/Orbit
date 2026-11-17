buildscript {
    repositories { mavenCentral() }
    // Firebase Auth 25 uses Kotlin 2.4 metadata. AGP's built-in Kotlin uses
    // this newer compiler dependency; no kotlin-android plugin is needed.
    dependencies { classpath("org.jetbrains.kotlin:kotlin-gradle-plugin:2.4.21") }
}

plugins {
    // AGP 9 includes Kotlin support; do not add org.jetbrains.kotlin.android.
    id("com.android.application") version "9.0.1" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.4.21" apply false
    id("com.google.gms.google-services") version "4.6.0" apply false
}
