import SwiftUI

struct SetupCardView: View {
    @ObservedObject var store: SetupStore
    @ObservedObject var workspace: WorkspaceStore
    @ObservedObject var reminders: ReminderStore
    @ObservedObject var voice: VoiceSession
    @ObservedObject var screen: ScreenAwareness
    @ObservedObject var cards: TaskCardStore
    let onVoice: () -> Void
    var onLocate: () -> Void = {}
    var body: some View {
        if store.progress.active, let step = store.step {
            VStack(alignment: .leading, spacing: 14) {
                Text(step.title).font(.title2)
                Text(step.prompt)
                if step.id == "google" { googleChoices }
                if step.id == "notifications" {
                    Text("Reminder times follow this device’s timezone.").foregroundStyle(.secondary)
                    OrbitButton("Enable notifications") { store.choose("prepare"); Task { await reminders.enableAlerts(); if reminders.alertsEnabled, store.step?.id == "notifications" { store.choose("next") } } }
                    Text(reminders.alertStatus).font(.caption).foregroundStyle(.secondary)
                }
                if step.id == "voice" {
                    Text("Voice uses cloud AI. The microphone starts when you choose it.").foregroundStyle(.secondary)
                    OrbitButton("Use voice", action: onVoice)
                }
                if step.id == "screen" {
                    Text("Images and answers stay on this \(Platform.deviceNoun). Opening setup does not approve capture.").foregroundStyle(.secondary)
                    OrbitButton("Open screen setup") { store.choose("prepare"); _ = screen.tool(["action": "snapshot"]) }
                }
                if step.id == "location" {
                    Text("Orbit asks your Mac for an approximate location only when you say things like near me. It is rounded to about a kilometre and never saved. You can skip this and name a city instead.").foregroundStyle(.secondary)
                    OrbitButton("Allow approximate location", action: onLocate)
                }
                if step.id == "browser" {
                    Text("Use the current Chrome window, a named profile, or Guest. Profile discovery may need access to Chrome’s profile folder.").foregroundStyle(.secondary)
                    OrbitButton("Open Chrome") { ChromeActions.shared.openFromMenu() }
                    OrbitButton("Choose Chrome profiles") { ChromeActions.shared.showProfiles(cards) }
                    OrbitButton("Allow Chrome profile access…") { voice.stop(); ChromeActions.shared.allowProfileAccess(cards) }
                }
                if step.id == "done" { Text("Connected Google accounts: \(workspace.connections.count). You can add accounts or revisit integrations from your account menu whenever you like.") }
                if store.actionRequested { Text("Use the button above to finish. Google consent and OS permissions need your interaction.").font(.caption) }
                HStack {
                    if store.progress.index > 0 { OrbitButton("Back") { store.choose("back") } }
                    if store.canContinue() { OrbitButton(step.id == "done" ? "Start using Orbit" : step.id == "welcome" ? "Connect my apps" : "Continue") { store.choose("next") }.orbitPrimary() }
                    if step.id != "done" { OrbitButton("Skip for now") { store.choose("skip") } }
                }
                if !store.error.isEmpty { Text(store.error).font(.caption).foregroundStyle(.orange) }
            }.frame(maxWidth: .infinity, alignment: .leading)
        }
    }
    private var googleChoices: some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(store.definition?.services ?? [], id: \.self) { id in
                OrbitToggle(googleServiceLabels[id] ?? id, isOn: Binding(get: { store.progress.services.contains(id) }, set: { selected in
                    let services = selected ? store.progress.services + [id] : store.progress.services.filter { $0 != id }
                    store.tool(["action": "services", "step": "google", "services": services])
                })).platformCheckbox()
            }
            Text(workspace.status["configured"] == nil ? "Google availability is not known yet. Keep the shared backend running, refresh, or skip for now." : workspace.configured ? "\(workspace.connections.count) Google account(s) connected. You can add more." : "Google is not configured yet. You can skip this step.").foregroundStyle(.secondary)
            OrbitButton("Connect Google account") { store.choose("prepare"); workspace.connect(store.progress.services) }.disabled(!workspace.configured || workspace.busy || store.progress.services.isEmpty)
            if let url = workspace.authorizationURL, Set(workspace.authorizationServices) == Set(store.progress.services) { OrbitButton("Continue with Google ↗") { voice.stop(); Platform.open(url) } }
            if !workspace.error.isEmpty { Text(workspace.error).foregroundStyle(.orange).font(.caption) }
        }
        // Google status refreshes when this step appears (and when the app returns to the foreground).
        .task { await workspace.refresh(reportErrors: true) }
    }
}
