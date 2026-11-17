import SwiftUI
import Combine

@MainActor private final class AccountForm: ObservableObject {
    @Published var mode = "signin"
    @Published var email = ""
    @Published var password = ""
    @Published var name = ""
}

struct AccountGate<Content: View>: View {
    @ObservedObject var account: AccountStore
    @ViewBuilder let content: () -> Content
    @StateObject private var form = AccountForm()
    @Environment(\.colorScheme) private var scheme
    private var ink: Color { OrbitGlassDesign.color("ink", scheme: scheme) }
    private var muted: Color { OrbitGlassDesign.color("muted", scheme: scheme) }
    private var accent: Color { OrbitGlassDesign.color("accent", scheme: scheme) }

    var body: some View {
        Group {
            if !account.restoring, account.user?.emailVerified == true, account.onboarded {
                content()
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 18) {
                        OrbitGlassBrand().padding(.bottom, 12)
                        if account.restoring {
                            ProgressView("Restoring your session…")
                        } else if let user = account.user {
                            if !user.emailVerified {
                                heading("Verify your email.", subtitle: "Open the verification link sent to \(user.email), then come back here.", eyebrow: "ONE MORE STEP")
                                primary("I’ve verified my email") { try await account.refreshVerification() }
                                Button("Resend verification email") { account.perform { try await account.sendVerification() } }.disabled(account.busy)
                            } else {
                                heading("A little space for you.", subtitle: "Type or talk to Orbit, and hear a response in the moment.", eyebrow: "WELCOME TO ORBIT")
                                VStack(alignment: .leading, spacing: 18) {
                                    disclosure("cloud", "Typed requests and voice use Google’s Gemini models through Firebase AI Logic.")
                                    disclosure("mic", "Typing leaves your microphone off. Tap Orbit or the microphone to talk; tap again to stop.")
                                    disclosure("clock", "Conversations stay in memory. The app does not save raw audio or persistent conversation history. Reminders are saved separately to your Orbit account when synced.")
                                    disclosure("link", "Connecting Google or Slack accounts is a separate step when those integrations are available.")
                                }.padding(18).background(.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: 18))
                                Button { account.finishOnboarding() } label: { actionLabel("Open Orbit") }.modifier(OrbitGlassAction())
                            }
                            Button("Sign out / use another account") { account.perform { try account.signOut() } }.disabled(account.busy)
                        } else {
                            heading(form.mode == "signup" ? "Make room for Orbit." : form.mode == "reset" ? "Reset your password." : "Welcome back.", subtitle: form.mode == "signup" ? "Create one Orbit account to use on your devices." : form.mode == "reset" ? "Enter your email to request a reset link." : "Sign in to your Orbit account.", eyebrow: "YOUR PERSONAL ASSISTANT")
                            if form.mode != "reset" {
                                Picker("Account action", selection: $form.mode) { Text("Sign in").tag("signin"); Text("Create account").tag("signup") }
                                    .pickerStyle(.segmented).labelsHidden().disabled(account.busy).padding(.vertical, 6)
                            }
                            if form.mode == "signup" {
                                field("Name (optional)") { TextField("Your name", text: $form.name).textContentType(.name).disabled(account.busy) }
                            }
                            field("Email") { TextField("you@example.com", text: $form.email).textContentType(.emailAddress).disabled(account.busy) }
                            if form.mode != "reset" {
                                field("Password") { SecureField("Password", text: $form.password).textContentType(form.mode == "signup" ? .newPassword : .password).disabled(account.busy) }
                                if form.mode == "signup" { Text("Use at least 8 characters.").font(OrbitTypography.body(12)).foregroundStyle(muted).padding(.top, -10) }
                            }
                            primary(form.mode == "signup" ? "Create account" : form.mode == "reset" ? "Send reset link" : "Sign in") {
                                if form.mode == "reset" { try await account.resetPassword(email: form.email) }
                                else { try await account.authenticate(email: form.email, password: form.password, name: form.name, create: form.mode == "signup"); form.password = "" }
                            }
                            .disabled(form.email.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || (form.mode != "reset" && form.password.isEmpty))
                            if form.mode == "signin" { Button("Forgot password?") { changeMode("reset") }.disabled(account.busy) }
                            Button(form.mode == "signin" ? "New to Orbit? Create an account" : "Already have an account? Sign in") { changeMode(form.mode == "signin" ? "signup" : "signin") }.disabled(account.busy)
                            if account.error != nil { Button("Retry restoring session") { Task { await account.retryRestore() } }.disabled(account.busy) }
                        }
                        if account.busy { ProgressView().controlSize(.small) }
                        if let error = account.error { Label(error, systemImage: "exclamationmark.circle").font(OrbitTypography.body(13)).foregroundStyle(.red).textSelection(.enabled).padding(14).frame(maxWidth: .infinity, alignment: .leading).background(.red.opacity(0.07), in: RoundedRectangle(cornerRadius: 14)) }
                        if let notice = account.notice { Text(notice).font(OrbitTypography.body(13)).foregroundStyle(muted).padding(14).frame(maxWidth: .infinity, alignment: .leading).background(.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 14)) }
                    }
                    .font(.system(size: 13)).foregroundStyle(ink).tint(accent)
                    .buttonStyle(.plain).controlSize(.large)
                    .padding(OrbitGlassDesign.panelPadding).frame(maxWidth: 460, alignment: .leading)
                    .modifier(OrbitGlassPanel())
                    .padding(40).frame(maxWidth: .infinity, minHeight: 640)
                }
                .background { OrbitGlassBackdrop() }
                .frame(minWidth: 700, minHeight: 620)
            }
        }
        .task { await account.restore() }
        .onChange(of: account.user?.id) { form.password = "" }
        .onChange(of: form.mode) { form.password = ""; account.clearMessages() }
    }
    private func changeMode(_ next: String) { form.mode = next; form.password = ""; account.clearMessages() }
    private func primary(_ label: String, action: @escaping @MainActor () async throws -> Void) -> some View {
        Button { account.perform(action) } label: { actionLabel(label) }.modifier(OrbitGlassAction()).disabled(account.busy).padding(.top, 4)
    }
    private func actionLabel(_ label: String) -> some View {
        HStack { Text(label).fontWeight(.medium); Spacer(); Image(systemName: "arrow.right").accessibilityHidden(true) }.padding(.horizontal, 8).padding(.vertical, 5)
    }
    private func heading(_ title: String, subtitle: String, eyebrow: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(eyebrow).font(.system(size: 9, weight: .semibold)).tracking(1.8).foregroundStyle(accent)
            Text(title).font(.system(size: 34, weight: .medium)).tracking(-1).fixedSize(horizontal: false, vertical: true)
            Text(subtitle).foregroundStyle(muted).lineSpacing(4)
        }
    }
    private func field<V: View>(_ label: String, @ViewBuilder content: () -> V) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(label).font(.system(size: 12, weight: .medium))
            content().accessibilityLabel(label).textFieldStyle(.roundedBorder).controlSize(.large)
        }
    }
    private func disclosure(_ symbol: String, _ text: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: symbol).foregroundStyle(accent).frame(width: 18).accessibilityHidden(true)
            Text(text).foregroundStyle(muted).fixedSize(horizontal: false, vertical: true)
        }
    }
}
