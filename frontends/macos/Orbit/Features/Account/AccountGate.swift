import SwiftUI
import Combine
import AppKit

@MainActor private final class AccountForm: ObservableObject {
    @Published var mode = "signup"
    @Published var step = "name"
    @Published var email = ""
    @Published var password = ""
    @Published var name = ""
    @Published var fieldError = ""
}

struct AccountGate<Content: View>: View {
    @ObservedObject var account: AccountStore
    @ViewBuilder let content: () -> Content
    @StateObject private var form = AccountForm()
    @StateObject private var speech = AccountVoice()
    private let prompts = AccountJourney.load()
    private var prompt: String {
        if form.step == "name" { return prompts.name }
        if form.step == "password" { return form.mode == "signup" ? prompts.password : prompts.signinPassword }
        if form.mode == "reset" { return prompts.reset }
        if form.mode == "signin" { return prompts.signinEmail }
        return prompts.email
    }
    private var number: Int { form.mode == "signup" ? form.step == "name" ? 1 : form.step == "email" ? 2 : 3 : form.step == "password" ? 2 : 1 }
    var body: some View {
        Group {
            if !account.restoring, account.user?.emailVerified == true { content() }
            else {
                // Spoken prompts aren't repeated on screen; VoiceOver still reads them from the step labels.
                WelcomeLayout(phase: speech.listening ? "listening" : speech.speaking ? "speaking" : "idle", onOrbit: { speech.speak(account.user != nil ? prompts.verify : prompt) }) {
                    if account.user == nil, !account.restoring, form.step != "password" {
                        Button(speech.listening ? "Finish dictation" : "Use voice", action: dictate).buttonStyle(.bordered).disabled(account.busy)
                        if !speech.status.isEmpty { Text(speech.status).font(.caption) }
                    }
                } content: {
                    VStack(alignment: .leading, spacing: 18) {
                        if account.restoring { ProgressView("Restoring your session…") }
                        else if let user = account.user {
                            Text("ONE MORE STEP").font(OrbitTypography.mono(10)).foregroundStyle(OrbitGlassDesign.color("accent"))
                            Text("Check your inbox.").font(OrbitTypography.title(30)).accessibilityLabel("Check your inbox. " + prompts.verify).accessibilityAddTraits(.isHeader)
                            Text(user.email).font(OrbitTypography.body(12)).foregroundStyle(.secondary)
                            primary("I’ve verified my email") { account.perform { try await account.refreshVerification() } }
                            Button("Resend verification email") { account.perform { try await account.sendVerification() } }.disabled(account.busy)
                            Button("Sign out / use another account") { speech.stop(); account.perform { try account.signOut() } }.disabled(account.busy)
                        } else {
                            Text(form.mode == "reset" ? "RESET PASSWORD" : "\(number) / \(form.mode == "signup" ? 3 : 2)").font(OrbitTypography.mono(10)).foregroundStyle(OrbitGlassDesign.color("accent"))
                                .accessibilityLabel((form.mode == "reset" ? "Reset password. " : "Step \(number) of \(form.mode == "signup" ? 3 : 2). ") + (form.step == "name" ? prompts.greeting + " " : "") + prompt).accessibilityAddTraits(.isHeader)
                            if form.step == "name" {
                                field("Your name") { TextField("Your name", text: $form.name).textContentType(.name).onSubmit(advance).disabled(account.busy) }
                            } else if form.step == "email" {
                                field("Email") { TextField("you@example.com", text: $form.email).textContentType(.emailAddress).onSubmit(advance).disabled(account.busy) }
                            } else {
                                HStack { Text(form.email).font(.caption).foregroundStyle(.secondary); Spacer(); Button("Edit email", action: back).disabled(account.busy) }
                                field("Password") { SecureField("Password", text: $form.password).textContentType(form.mode == "signup" ? .newPassword : .password).onSubmit(advance).disabled(account.busy) }
                                Text("Typed only. Your password stays out of voice and AI.").font(.caption).foregroundStyle(.secondary)
                            }
                            primary(form.step != "password" ? form.mode == "reset" ? "Send reset link" : "Continue" : form.mode == "signup" ? "Create account" : "Sign in", action: advance)
                                .disabled(form.step == "name" ? form.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty : form.step == "email" ? form.email.isEmpty : form.password.isEmpty)
                            HStack(spacing: 16) {
                            if form.step != "name" && form.mode == "signup" { Button("Back", action: back).disabled(account.busy) }
                            if form.step == "name" { Button("Skip name") { speech.stop(); form.name = ""; form.step = "email" }.disabled(account.busy) }
                            if form.mode == "signin" { Button("Forgot password?") { changeMode("reset") }.disabled(account.busy) }
                            Button(form.mode == "signin" ? "New to Orbit? Create an account" : "Already use Orbit? Sign in") { changeMode(form.mode == "signin" ? "signup" : "signin") }.disabled(account.busy)
                            }.font(.caption).foregroundStyle(.secondary)
                            if account.error != nil { Button("Retry restoring session") { Task { await account.retryRestore() } }.disabled(account.busy) }
                        }
                        if account.busy { ProgressView().controlSize(.small) }
                        if !form.fieldError.isEmpty { Text(form.fieldError).font(.caption).foregroundStyle(OrbitGlassDesign.color("alert")) }
                        if let error = account.error { Text(error).font(.caption).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
                        if let notice = account.notice { Text(notice).font(.caption).foregroundStyle(.secondary) }
                    }.font(OrbitTypography.body()).foregroundStyle(OrbitGlassDesign.color("ink")).tint(OrbitGlassDesign.color("accent")).buttonStyle(.plain).controlSize(.large)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .task { await account.restore() }
        .task(id: "\(account.restoring)-\(account.user?.id ?? "")-\(form.mode)-\(form.step)") {
            speech.stop()
            if !account.restoring, account.user?.emailVerified != true { speech.speak(account.user != nil ? prompts.verify : form.step == "name" ? prompts.greeting + " " + prompt : prompt) }
        }
        .onChange(of: account.user?.id) {
            form.password = ""; speech.stop()
            if account.user == nil { form.name = ""; form.email = ""; form.mode = "signup"; form.step = "name" }
        }
        .onDisappear { speech.stop(); form.password = "" }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didResignActiveNotification)) { _ in if speech.listening { speech.stop() } }
    }
    private func dictate() {
        if speech.listening { speech.finish(); return }
        let field = form.step
        guard field != "password", account.user == nil else { return }
        speech.listen(field == "name" ? .name : .email) { value in
            guard form.step == field, account.user == nil else { return }
            if field == "name" { form.name = value } else { form.email = value }
        }
    }
    private func advance() {
        guard !account.busy else { return }
        speech.stop(); form.fieldError = ""
        if form.step == "name" { if !form.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { form.step = "email" }; return }
        if form.step == "email" {
            let email = form.email.trimmingCharacters(in: .whitespacesAndNewlines)
            guard email.range(of: "^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$", options: .regularExpression) != nil else { form.fieldError = "Enter a valid email address."; return }
            if form.mode == "reset" { account.perform { try await account.resetPassword(email: email) } } else { form.step = "password" }
            return
        }
        let secret = form.password; form.password = ""
        let email = form.email, name = form.name, create = form.mode == "signup"
        account.perform { try await account.authenticate(email: email, password: secret, name: name, create: create) }
    }
    private func back() { speech.stop(); form.password = ""; form.fieldError = ""; form.step = form.step == "password" ? "email" : "name" }
    private func changeMode(_ next: String) { speech.stop(); form.mode = next; form.step = next == "signup" ? "name" : "email"; form.password = ""; form.fieldError = ""; account.clearMessages() }
    private func primary(_ label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) { HStack { Text(label); Spacer(); Image(systemName: "arrow.right").accessibilityHidden(true) }.padding(8) }.modifier(OrbitGlassAction()).disabled(account.busy)
    }
    private func field<V: View>(_ label: String, @ViewBuilder content: () -> V) -> some View {
        VStack(alignment: .leading, spacing: 8) { Text(label).font(.caption); content().accessibilityLabel(label).textFieldStyle(.roundedBorder).controlSize(.large) }
    }
}
