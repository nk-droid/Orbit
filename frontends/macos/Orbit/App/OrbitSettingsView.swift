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
    /// The window's "use the cloud" setting, shared with spoken and typed commands.
    @ObservedObject var hybrid: HybridSettingState
    /// Settings → Connections: one plain button per account card; each closes Settings and opens that card.
    var connections: [(title: String, open: () -> Void)] = []
    var allowChromeProfiles: () -> Void
    var close: () -> Void
    var memory: MemoryStore? = nil
    private func caption(_ text: String) -> some View { OrbitHint(text: text) }
    var body: some View {
        OrbitPanel(title: "Settings", close: close) {
            OrbitCardScroll {
            VStack(alignment: .leading, spacing: 20) {
                OrbitSettingsSection(title: "Account") {
                    OrbitValueRow(label: "Signed in as", value: email)
                    OrbitButton("Set up Orbit again…", action: setUp).frame(maxWidth: .infinity, alignment: .leading)
                    caption("Walks through apps, notifications, voice, Chrome, screen and location again.")
                }
                if !connections.isEmpty {
                    OrbitSettingsSection(title: "Connections") {
                        ForEach(connections.indices, id: \.self) { index in
                            OrbitButton(connections[index].title, action: connections[index].open).frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                }
                if let memory { OrbitSettingsSection(title: "Memory") { MemorySettingsView(store: memory) } }
                OrbitSettingsSection(title: "Voice") {
                    OrbitToggle("Allow voice interruptions", isOn: $voice.allowVoiceInterruptions)
                    caption(voice.allowVoiceInterruptions ? "You can speak over Orbit. Headphones help prevent echo." : "Orbit finishes speaking before it listens again.")
                }
                OrbitSettingsSection(title: "Notifications and sync") {
                    OrbitValueRow(label: "Reminder alerts", value: reminders.alertStatus)
                    OrbitFlow {
                        if !reminders.alertsEnabled { OrbitButton("Enable notifications") { Task { await reminders.enableAlerts() } } }
                    }
                    if !reminders.message.isEmpty { caption(reminders.message) }
                }
                #if os(macOS)
                OrbitSettingsSection(title: "Chrome") {
                    OrbitButton("Allow Chrome profile access…", action: allowChromeProfiles)
                    caption(browser.needsProfileAccess ? "Needed to open a named Chrome profile. Normal and Guest windows work without it." : "Lets Orbit read Chrome’s profile names to open a named profile. Normal and Guest windows work without it.")
                }
                OrbitSettingsSection(title: "Voice for screen answers") {
                    Picker("Voice", selection: $screen.voiceID) {
                        Text("Best installed voice").tag("")
                        ForEach(LocalSpeaker.choices()) { Text($0.label).tag($0.id) }
                    }
                    OrbitButton("Play sample") { screen.previewVoice() }
                    if LocalSpeaker.onlyBasicVoices { caption("Only basic voices are installed, and they sound robotic. Download an Enhanced or Premium voice: System Settings → Accessibility → Spoken Content → System voice → Manage Voices. Orbit picks it up automatically. Voices run on this Mac.") }
                    else { caption("Screen answers are read on this Mac. Enhanced and Premium voices sound the most natural.") }
                    OrbitButton("Open Spoken Content settings…") { if let url = URL(string: "x-apple.systempreferences:com.apple.preference.universalaccess?SpokenContent") { Platform.open(url) } }
                }
                #else
                OrbitSettingsSection(title: "Chrome") {
                    OrbitValueRow(label: "Profiles", value: "Not available on this device")
                    caption("Chrome on iPhone and iPad has one profile and no Guest mode. Orbit can open a page in Chrome when Chrome is installed.")
                }
                #endif
                OrbitSettingsSection(title: "Privacy") {
                    OrbitToggle((try? HybridTaskModel.bundled())?.settingLabel ?? "Use the cloud when this device can't run it", isOn: $hybrid.allowed)
                    caption(((try? HybridTaskModel.bundled())?.settingHelp ?? "") + (hybrid.allowed ? " Each result says whether it ran on this \(Platform.deviceNoun) or in the cloud." : " Off: these features run only when Apple’s on-device model can, and otherwise don’t run."))
                }
                #if os(macOS)
                OrbitSettingsSection(title: "Screen") {
                    OrbitValueRow(label: "Screen access", value: screen.approved ? "On for this session" : "Off")
                    caption("Screen images and answers stay on this Mac. Orbit asks before each session.")
                }
                #else
                OrbitSettingsSection(title: "Screen") {
                    OrbitValueRow(label: "Screen access", value: "Not available on this device")
                    caption("Screen awareness isn’t available on iPhone or iPad yet. Use it on the Mac, web or Android app.")
                }
                #endif
                OrbitSettingsSection(title: "Google content") {
                    caption((try? GoogleModel.bundled().aboutText) ?? "")
                }
            }.padding(.horizontal, 20).padding(.vertical, 18)
            }
        }
        #if os(macOS)
        .frame(width: 500, height: 640)
        #endif
    }
}
