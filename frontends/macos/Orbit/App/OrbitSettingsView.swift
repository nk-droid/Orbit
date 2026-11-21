import AppKit
import SwiftUI
/// Settings you change once: voice, notifications and sync, Chrome access, screen access and Google content.
/// Actions and places stay in the account menu. Opens as a sheet in the Orbit window (⌘,) because these stores belong to the window's account.
struct OrbitSettingsView: View {
    let email: String
    @ObservedObject var voice: VoiceSession
    @ObservedObject var reminders: ReminderStore
    @ObservedObject var screen: ScreenAwareness
    @ObservedObject var browser: ChromeActions
    var setUp: () -> Void
    var allowChromeProfiles: () -> Void
    var close: () -> Void
    var memory: MemoryStore? = nil
    @StateObject private var hybrid = HybridSettingState()
    private func caption(_ text: String) -> some View { Text(text).font(OrbitTypography.body(11)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true) }
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack { Text("Settings").font(OrbitTypography.title(16)); Spacer(); Button("Done", action: close).keyboardShortcut(.cancelAction) }.padding(20)
            Form {
                Section("Account") {
                    LabeledContent("Signed in as", value: email)
                    Button("Set up Orbit again…", action: setUp)
                    caption("Walks through apps, notifications, voice, Chrome, screen and location again.")
                }
                if let memory { Section("Memory") { MemorySettingsView(store: memory) } }
                Section("Voice") {
                    Toggle("Allow voice interruptions", isOn: $voice.allowVoiceInterruptions)
                    caption(voice.allowVoiceInterruptions ? "You can speak over Orbit. Headphones help prevent echo." : "Orbit finishes speaking before it listens again.")
                }
                Section("Notifications and sync") {
                    LabeledContent("Reminder alerts", value: reminders.alertStatus)
                    if !reminders.alertsEnabled { Button("Enable notifications") { Task { await reminders.enableAlerts() } } }
                    Button("Sync saved changes\(reminders.queue.isEmpty ? "" : " (\(reminders.queue.count))")") { Task { await reminders.sync() } }
                    if !reminders.message.isEmpty { caption(reminders.message) }
                }
                Section("Chrome") {
                    Button("Allow Chrome profile access…", action: allowChromeProfiles)
                    caption(browser.needsProfileAccess ? "Needed to open a named Chrome profile. Normal and Guest windows work without it." : "Lets Orbit read Chrome’s profile names to open a named profile. Normal and Guest windows work without it.")
                }
                Section("Voice for screen answers") {
                    Picker("Voice", selection: $screen.voiceID) {
                        Text("Best installed voice").tag("")
                        ForEach(LocalSpeaker.choices()) { Text($0.label).tag($0.id) }
                    }
                    Button("Play sample") { screen.previewVoice() }
                    if LocalSpeaker.onlyBasicVoices { caption("Only basic voices are installed, and they sound robotic. Download an Enhanced or Premium voice: System Settings → Accessibility → Spoken Content → System voice → Manage Voices. Orbit picks it up automatically. Voices run on this Mac.") }
                    else { caption("Screen answers are read on this Mac. Enhanced and Premium voices sound the most natural.") }
                    Button("Open Spoken Content settings…") { if let url = URL(string: "x-apple.systempreferences:com.apple.preference.universalaccess?SpokenContent") { NSWorkspace.shared.open(url) } }
                }
                Section("Privacy") {
                    Toggle((try? HybridTaskModel.bundled())?.settingLabel ?? "Use the cloud when this device can't run it", isOn: $hybrid.allowed)
                    caption(((try? HybridTaskModel.bundled())?.settingHelp ?? "") + (hybrid.allowed ? " Each result says whether it ran on this Mac or in the cloud." : " Off: these features run only when Apple’s on-device model can, and otherwise don’t run."))
                }
                Section("Screen") {
                    LabeledContent("Screen access", value: screen.approved ? "On for this session" : "Off")
                    if screen.approved { Button("Stop screen access", action: screen.stop) }
                    caption("Screen images and answers stay on this Mac. Orbit asks before each session.")
                }
                Section("Google content") {
                    caption((try? GoogleModel.bundled().aboutText) ?? "")
                }
            }.formStyle(.grouped)
        }.frame(width: 480, height: 600)
    }
}
