package com.orbit.app

import android.app.Application
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.FirebaseAuthException
import com.google.firebase.auth.UserProfileChangeRequest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import kotlinx.coroutines.tasks.await

class AccountViewModel(application: Application) : AndroidViewModel(application) {
    private val auth = FirebaseAuth.getInstance()
    private val preferences = application.getSharedPreferences("orbit-onboarding", 0)
    var restoring by mutableStateOf(true); private set
    var userId by mutableStateOf<String?>(null); private set
    var email by mutableStateOf(""); private set
    var name by mutableStateOf(""); private set
    var verified by mutableStateOf(false); private set
    var onboarded by mutableStateOf(false); private set
    var busy by mutableStateOf(false); private set
    var error by mutableStateOf<String?>(null); private set
    var notice by mutableStateOf<String?>(null); private set
    private var resendAt = 0L
    private val listener = FirebaseAuth.AuthStateListener { update() }

    init { auth.addAuthStateListener(listener) }

    private fun update() {
        val user = auth.currentUser
        userId = user?.uid
        email = user?.email.orEmpty()
        name = user?.displayName.orEmpty()
        verified = user?.isEmailVerified == true
        onboarded = user?.let { preferences.getBoolean("v1:${it.uid}", false) } ?: false
        restoring = false
    }

    private fun perform(action: suspend () -> Unit) {
        if (busy) return
        busy = true; error = null; notice = null
        viewModelScope.launch {
            try { action() } catch (cancelled: CancellationException) { throw cancelled }
            catch (cause: Exception) { error = message(cause) }
            finally { busy = false; update() }
        }
    }

    fun submit(email: String, password: String, name: String, create: Boolean) = perform {
        if (create && password.length < 8) {
            error = "Use at least 8 characters for your password."
            return@perform
        }
        if (create) {
            val user = auth.createUserWithEmailAndPassword(email.trim(), password).await().user ?: return@perform
            if (name.isNotBlank()) user.updateProfile(UserProfileChangeRequest.Builder().setDisplayName(name.trim().take(80)).build()).await()
            try {
                user.sendEmailVerification().await()
                resendAt = System.currentTimeMillis() + 60_000
                notice = "Verification email sent. Check your inbox and spam folder."
            } catch (cause: Exception) {
                if (cause is CancellationException) throw cause
                notice = "Account created. Use Resend verification email to request your link."
            }
        } else { auth.signInWithEmailAndPassword(email.trim(), password).await() }
    }

    fun reset(email: String) = perform {
        try { auth.sendPasswordResetEmail(email.trim()).await() }
        catch (cause: FirebaseAuthException) { if (cause.errorCode != "ERROR_USER_NOT_FOUND") throw cause }
        notice = "If an account uses this email, a reset link is on its way. Check your inbox and spam folder."
    }

    fun refreshVerification() = perform {
        auth.currentUser?.reload()?.await()
        auth.currentUser?.getIdToken(true)?.await()
        update()
        if (!verified) notice = "Open the verification link in your inbox first, then try again."
    }

    fun resendVerification() = perform {
        if (System.currentTimeMillis() < resendAt) {
            notice = "Please wait a minute before requesting another email."
            return@perform
        }
        auth.currentUser?.sendEmailVerification()?.await()
        resendAt = System.currentTimeMillis() + 60_000
        notice = "Verification email sent. Check your spam folder too."
    }

    fun finishOnboarding() {
        val uid = userId ?: return
        preferences.edit().putBoolean("v1:$uid", true).apply()
        onboarded = true
    }
    fun signOut() { auth.signOut(); error = null; notice = null; update() }
    fun clearMessages() { error = null; notice = null }
    override fun onCleared() { auth.removeAuthStateListener(listener); super.onCleared() }

    private fun message(error: Exception): String = when ((error as? FirebaseAuthException)?.errorCode) {
        "ERROR_INVALID_EMAIL" -> "Enter a valid email address."
        "ERROR_EMAIL_ALREADY_IN_USE" -> "Unable to create this account. Try signing in or resetting your password."
        "ERROR_WEAK_PASSWORD", "ERROR_PASSWORD_DOES_NOT_MEET_REQUIREMENTS" -> "Choose a stronger password with at least 8 characters."
        "ERROR_INVALID_CREDENTIAL", "ERROR_INVALID_LOGIN_CREDENTIALS", "ERROR_WRONG_PASSWORD", "ERROR_USER_NOT_FOUND" -> "The email or password is incorrect."
        "ERROR_TOO_MANY_REQUESTS" -> "Too many attempts. Wait a little before trying again."
        "ERROR_OPERATION_NOT_ALLOWED" -> "Email sign-in is not available right now. Please try again later."
        else -> "Could not complete that request. Check your connection and try again."
    }
}
