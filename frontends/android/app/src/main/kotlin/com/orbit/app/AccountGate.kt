package com.orbit.app

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
fun AccountGate(account: AccountViewModel, content: @Composable () -> Unit) {
    if (!account.restoring && account.userId != null && account.verified && account.onboarded) { content(); return }
    var mode by rememberSaveable { mutableStateOf("signin") }
    var email by rememberSaveable { mutableStateOf("") }
    var name by rememberSaveable { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    val palette = orbitGlassPalette()
    val fieldColors = glassFieldColors(palette)
    val fieldShape = RoundedCornerShape(glassFieldRadius)
    LaunchedEffect(account.userId) { password = "" }
    Scaffold(containerColor = Color.Transparent) { insets ->
        Box(Modifier.fillMaxSize()) {
            OrbitGlassBackdrop()
            Box(Modifier.fillMaxSize().imePadding().padding(insets).verticalScroll(rememberScrollState()).padding(horizontal = 22.dp, vertical = 32.dp), contentAlignment = Alignment.Center) {
                Column(Modifier.widthIn(max = 460.dp).fillMaxWidth().orbitGlassSurface(palette).padding(glassPanelPadding), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                    OrbitGlassBrand(palette)
                    Spacer(Modifier.height(4.dp))
                    Text(if (account.userId != null) "WELCOME TO ORBIT" else "YOUR PERSONAL ASSISTANT", fontSize = 9.sp, letterSpacing = 1.8.sp, fontWeight = FontWeight.SemiBold, color = palette.accent)
                    if (account.restoring) {
                        Text("Restoring your session…"); LinearProgressIndicator(Modifier.fillMaxWidth())
                    } else if (account.userId != null) {
                        if (!account.verified) {
                            Text("Verify your email.", fontSize = 30.sp, fontWeight = FontWeight.Medium, letterSpacing = (-1).sp)
                            Text("Open the verification link sent to ${account.email}, then come back here.")
                            Button(onClick = account::refreshVerification, enabled = !account.busy, shape = RoundedCornerShape(glassControlRadius), modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text("I’ve verified my email") }
                            TextButton(onClick = account::resendVerification, enabled = !account.busy) { Text("Resend verification email") }
                        } else {
                            Text("A little space for you.", fontSize = 30.sp, fontWeight = FontWeight.Medium, letterSpacing = (-1).sp)
                            Text("Type or talk to Orbit, and hear a response in the moment.")
                            Column(Modifier.background(palette.surface.copy(alpha = 0.25f), RoundedCornerShape(18.dp)).padding(18.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                                Text("Typed requests and voice use Google’s Gemini models through Firebase AI Logic.", color = palette.muted)
                                Text("Typing leaves your microphone off. Tap Orbit or the microphone to talk; tap again to stop.", color = palette.muted)
                                Text("Optional background conversations and Hey Orbit are in the account menu. Hey Orbit listens locally until activation; the listening notification can stop all microphone use.", color = palette.muted)
                                Text("Orbit keeps conversations in memory. The app does not save raw audio or persistent conversation history. Reminders are saved separately to your Orbit account when synced.", color = palette.muted)
                                Text("Connecting Google or Slack accounts is a separate step when those integrations are available.", color = palette.muted)
                            }
                            Button(onClick = account::finishOnboarding, shape = RoundedCornerShape(glassControlRadius), modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text("Open Orbit") }
                        }
                        TextButton(onClick = account::signOut, enabled = !account.busy) { Text("Sign out / use another account") }
                    } else {
                        Text(when (mode) { "signup" -> "Make room for Orbit."; "reset" -> "Reset your password."; else -> "Welcome back." }, fontSize = 30.sp, fontWeight = FontWeight.Medium, letterSpacing = (-1).sp)
                        Text(if (mode == "signup") "Create one Orbit account to use on your devices." else if (mode == "reset") "Enter your email to request a reset link." else "Sign in to your Orbit account.", color = palette.muted)
                        if (mode != "reset") {
                            Row(Modifier.fillMaxWidth().background(palette.surface.copy(alpha = 0.18f), RoundedCornerShape(glassControlRadius)).border(1.dp, Color.White.copy(alpha = 0.25f), RoundedCornerShape(glassControlRadius)).padding(4.dp), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                listOf("signin" to "Sign in", "signup" to "Create account").forEach { (value, label) ->
                                    TextButton(onClick = { mode = value; password = ""; account.clearMessages() }, enabled = !account.busy, shape = RoundedCornerShape(20.dp),
                                        colors = ButtonDefaults.textButtonColors(contentColor = if (mode == value) palette.ink else palette.muted),
                                        modifier = Modifier.weight(1f).semantics { selected = mode == value }.background(if (mode == value) palette.surface.copy(alpha = if (palette.dark) 0.45f else 0.65f) else Color.Transparent, RoundedCornerShape(20.dp))) { Text(label, fontSize = 12.sp) }
                                }
                            }
                        }
                        if (mode == "signup") OutlinedTextField(name, { name = it.take(80) }, label = { Text("Name (optional)") }, singleLine = true, enabled = !account.busy, shape = fieldShape, colors = fieldColors, modifier = Modifier.fillMaxWidth())
                        OutlinedTextField(email, { email = it }, label = { Text("Email") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email), singleLine = true, enabled = !account.busy, shape = fieldShape, colors = fieldColors, modifier = Modifier.fillMaxWidth())
                        if (mode != "reset") OutlinedTextField(password, { password = it }, label = { Text("Password") }, supportingText = { if (mode == "signup") Text("Use at least 8 characters.") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password), visualTransformation = PasswordVisualTransformation(), singleLine = true, enabled = !account.busy, shape = fieldShape, colors = fieldColors, modifier = Modifier.fillMaxWidth())
                        Button(onClick = {
                            if (mode == "reset") account.reset(email) else account.submit(email, password, name, mode == "signup")
                        }, enabled = !account.busy && email.isNotBlank() && (mode == "reset" || password.isNotEmpty()), shape = RoundedCornerShape(glassControlRadius), modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
                            Text(if (account.busy) "Please wait…" else when (mode) { "signup" -> "Create account"; "reset" -> "Send reset link"; else -> "Sign in" })
                        }
                        if (mode == "signin") TextButton(onClick = { mode = "reset"; password = ""; account.clearMessages() }, enabled = !account.busy) { Text("Forgot password?") }
                        TextButton(onClick = { mode = if (mode == "signin") "signup" else "signin"; password = ""; account.clearMessages() }, enabled = !account.busy) {
                            Text(if (mode == "signin") "New to Orbit? Create an account" else "Already have an account? Sign in")
                        }
                    }
                    account.error?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.background(MaterialTheme.colorScheme.error.copy(alpha = 0.07f), RoundedCornerShape(14.dp)).padding(14.dp)) }
                    account.notice?.let { Text(it, color = palette.muted, modifier = Modifier.background(palette.surface.copy(alpha = 0.25f), RoundedCornerShape(14.dp)).padding(14.dp)) }
                    if (account.busy && account.userId != null) LinearProgressIndicator(Modifier.fillMaxWidth())
                }
            }
        }
    }
}
