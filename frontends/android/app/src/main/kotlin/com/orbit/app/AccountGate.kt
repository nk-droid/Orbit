package com.orbit.app

import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.LifecycleOwner
import org.json.JSONObject

@Composable
fun AccountGate(account: AccountViewModel, content: @Composable () -> Unit) {
    if (!account.restoring && account.userId != null && account.verified) { content(); return }
    var mode by rememberSaveable { mutableStateOf("signup") }
    var step by rememberSaveable { mutableStateOf("name") }
    var email by rememberSaveable { mutableStateOf("") }
    var name by rememberSaveable { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var fieldError by remember { mutableStateOf("") }
    var pendingVoice by remember { mutableStateOf<String?>(null) }
    var previousUserId by remember { mutableStateOf<String?>(null) }
    val context = LocalContext.current
    val speech = remember { AccountVoice(context.applicationContext, CloudPromptVoice()) }
    val prompts = remember { JSONObject(BuildConfig.ACCOUNT_JOURNEY) }
    val palette = orbitGlassPalette()
    val colors = glassFieldColors(palette)
    val shape = RoundedCornerShape(glassFieldRadius)
    val prompt = when (step) {
        "name" -> prompts.getString("name")
        "password" -> prompts.getString(if (mode == "signup") "password" else "signinPassword")
        else -> if (mode == "reset") prompts.getString("reset") else if (mode == "signin") prompts.getString("signinEmail") else prompts.getString("email")
    }
    fun listen(field: String) {
        if (field != step || field == "password" || account.userId != null || account.busy) return
        speech.listen(if (field == "name") AccountVoiceField.Name else AccountVoiceField.Email) { value ->
            if (field == step && account.userId == null) { if (field == "name") name = value else email = value }
        }
    }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        val field = pendingVoice; pendingVoice = null
        if (granted && field != null) listen(field)
    }
    LaunchedEffect(account.userId) {
        if (account.userId == null && previousUserId != null) { name = ""; email = ""; mode = "signup"; step = "name" }
        previousUserId = account.userId
        password = ""; pendingVoice = null; speech.stop()
    }
    LaunchedEffect(mode, step, account.userId, account.restoring) {
        pendingVoice = null; speech.stop()
        if (!account.restoring) speech.speak(if (account.userId != null) prompts.getString("verify") else if (step == "name") prompts.getString("greeting") + " " + prompt else prompt)
    }
    DisposableEffect(speech) {
        val lifecycle = (context as? LifecycleOwner)?.lifecycle
        val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_STOP) { pendingVoice = null; speech.stop() } }
        lifecycle?.addObserver(observer)
        onDispose { lifecycle?.removeObserver(observer); speech.close() }
    }
    fun changeMode(next: String) { speech.stop(); pendingVoice = null; mode = next; step = if (next == "signup") "name" else "email"; password = ""; fieldError = ""; account.clearMessages() }
    fun advance() {
        speech.stop(); pendingVoice = null; fieldError = ""
        if (step == "name") { if (name.isNotBlank()) step = "email"; return }
        if (step == "email") {
            if (!Regex("^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$").matches(email.trim())) { fieldError = "Enter a valid email address."; return }
            if (mode == "reset") account.reset(email) else step = "password"
            return
        }
        val secret = password; password = ""
        account.submit(email, secret, name, mode == "signup")
    }
    fun back() { speech.stop(); pendingVoice = null; password = ""; fieldError = ""; step = if (step == "password") "email" else "name" }
    val number = if (mode == "signup") when (step) { "name" -> 1; "email" -> 2; else -> 3 } else if (step == "password") 2 else 1
    // Spoken prompts aren't repeated on screen; TalkBack still reads them from the step labels.
    WelcomeLayout(phase = if (speech.status.startsWith("Listening")) "listening" else if (speech.speaking) "speaking" else "idle", orbitEnabled = !account.busy,
        onOrbit = { speech.speak(if (account.userId != null) prompts.getString("verify") else prompt) }, assistantActions = {
            if (!account.restoring && account.userId == null && step != "password") {
                OrbitButton(kind = OrbitButtonKind.Quiet, onClick = { pendingVoice = step; permission.launch(Manifest.permission.RECORD_AUDIO) }, enabled = !account.busy) { Text("Use voice") }
                if (speech.status.isNotEmpty()) Text(speech.status, style = MaterialTheme.typography.bodySmall, color = palette.muted)
            }
        }) {
        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                if (account.restoring) { Text("Restoring your session…"); LinearProgressIndicator(Modifier.fillMaxWidth()) }
                else if (account.userId != null) {
                    Text("ONE MORE STEP", style = MaterialTheme.typography.labelSmall, color = palette.accent)
                    Text("Check your inbox.", style = MaterialTheme.typography.headlineMedium, fontFamily = orbitDisplay, modifier = Modifier.semantics { heading(); contentDescription = "Check your inbox. " + prompts.getString("verify") })
                    Text(account.email, style = MaterialTheme.typography.bodySmall, color = palette.muted)
                    OrbitButton(kind = OrbitButtonKind.Primary, onClick = account::refreshVerification, enabled = !account.busy, modifier = Modifier.fillMaxWidth()) { Text("I’ve verified my email") }
                    OrbitButton(onClick = account::resendVerification, enabled = !account.busy) { Text("Resend verification email") }
                    OrbitButton(kind = OrbitButtonKind.Destructive, onClick = account::signOut, enabled = !account.busy) { Text("Sign out / use another account") }
                } else {
                    Text(if (mode == "reset") "RECOVER YOUR ACCOUNT" else "$number / ${if (mode == "signup") 3 else 2}", style = MaterialTheme.typography.labelSmall, color = palette.accent,
                        modifier = Modifier.semantics { heading(); contentDescription = (if (mode == "reset") "Recover your account. " else "Step $number of ${if (mode == "signup") 3 else 2}. ") + (if (step == "name") prompts.getString("greeting") + " " else "") + prompt })
                    when (step) {
                        "name" -> OutlinedTextField(name, { name = TextRules.take(it, 80) }, label = { Text("Your name") }, singleLine = true, keyboardOptions = KeyboardOptions(imeAction = ImeAction.Next), keyboardActions = KeyboardActions(onNext = { advance() }), enabled = !account.busy, shape = shape, colors = colors, modifier = Modifier.fillMaxWidth())
                        "email" -> OutlinedTextField(email, { email = it }, label = { Text("Email") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email, imeAction = ImeAction.Next), keyboardActions = KeyboardActions(onNext = { advance() }), enabled = !account.busy, shape = shape, colors = colors, modifier = Modifier.fillMaxWidth())
                        else -> {
                            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) { Text(email.trim(), Modifier.weight(1f), color = palette.muted, style = MaterialTheme.typography.bodySmall); OrbitButton(kind = OrbitButtonKind.Quiet, onClick = ::back, enabled = !account.busy) { Text("Edit email") } }
                            OutlinedTextField(password, { password = it }, label = { Text("Password") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done), keyboardActions = KeyboardActions(onDone = { advance() }), visualTransformation = PasswordVisualTransformation(), enabled = !account.busy, shape = shape, colors = colors, modifier = Modifier.fillMaxWidth())
                            Text("Typed only. Your password stays out of voice and AI.", style = MaterialTheme.typography.bodySmall, color = palette.muted)
                        }
                    }
                    OrbitButton(kind = OrbitButtonKind.Primary, onClick = ::advance, enabled = !account.busy && (if (step == "name") name.isNotBlank() else if (step == "email") email.isNotBlank() else password.isNotEmpty()), modifier = Modifier.fillMaxWidth()) { Text(if (account.busy) "Please wait…" else if (step != "password") if (mode == "reset") "Send reset link" else "Continue" else if (mode == "signup") "Create account" else "Sign in") }
                    if (step != "name" && mode == "signup") OrbitButton(kind = OrbitButtonKind.Quiet, onClick = ::back, enabled = !account.busy) { Text("Back") }
                    if (step == "name") OrbitButton(kind = OrbitButtonKind.Quiet, onClick = { speech.stop(); name = ""; step = "email" }, enabled = !account.busy) { Text("Skip name") }
                    if (mode == "signin") OrbitButton(kind = OrbitButtonKind.Quiet, onClick = { changeMode("reset") }, enabled = !account.busy) { Text("Forgot password?") }
                    OrbitButton(kind = OrbitButtonKind.Quiet, onClick = { changeMode(if (mode == "signin") "signup" else "signin") }, enabled = !account.busy) { Text(if (mode == "signin") "New to Orbit? Create an account" else "Already use Orbit? Sign in") }
                }
                if (fieldError.isNotBlank()) Text(fieldError, color = palette.alert)
                account.error?.let { Text(it, color = palette.alert) }
                account.notice?.let { Text(it, color = palette.muted) }
        }
    }
}
