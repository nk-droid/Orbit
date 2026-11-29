import SwiftUI

struct OnboardingView: View {
    let name: String
    @ObservedObject var store: SetupStore
    @ObservedObject var workspace: WorkspaceStore
    @ObservedObject var reminders: ReminderStore
    @ObservedObject var voice: VoiceSession
    @ObservedObject var screen: ScreenAwareness
    @ObservedObject var cards: TaskCardStore
    @Binding var input: String
    let notice: String
    let onVoice: () -> Void
    let onSend: () -> Void
    let onSignOut: () -> Void
    let onLater: () -> Void
    var onLocate: () -> Void = {}
    private var canTalk: Bool { !screen.privateMode && (!voice.busy || voice.micOn) }
    var body: some View {
        WelcomeLayout(phase: screen.privateMode ? "approval" : voice.phase, caption: store.step?.id == "welcome" && !name.isEmpty ? "Good to have you, \(name.split(separator: " ").first.map(String.init) ?? name)." : nil, actionLabel: voice.micOn ? "Stop listening" : "Talk with Orbit", orbitEnabled: canTalk, onOrbit: onVoice) {
            // Orbit says its reply aloud, so the transcript isn't repeated here.
            OrbitButton(voice.micOn ? "Stop listening" : "Talk with Orbit", action: onVoice).disabled(!canTalk)
            if let error = voice.error { Text(error).foregroundStyle(OrbitGlassDesign.color("alert")) }
        } content: {
            VStack(alignment: .leading, spacing: 18) {
                HStack { Text("\(store.progress.index + 1) / \(store.definition?.steps.count ?? 7)").font(OrbitTypography.mono(10)).foregroundStyle(.secondary); Spacer(); OrbitButton("Sign out", action: onSignOut); OrbitButton("Set up later", action: onLater) }.font(.caption).buttonStyle(.plain)
                ProgressView(value: Double(store.progress.index + 1), total: Double(max(1, store.definition?.steps.count ?? 7)))
                #if os(macOS)
                if screen.privateMode { ScreenAwarenessView(screen: screen, stopCloud: voice.stop) }
                else { setupContent }
                #else
                setupContent
                #endif
                if !notice.isEmpty { Text(notice).font(.caption).foregroundStyle(.secondary) }
                HStack {
                    TextField("Or tell Orbit…", text: $input).textFieldStyle(.roundedBorder).onSubmit(onSend).disabled(screen.privateMode).accessibilityLabel("Reply to Orbit during onboarding")
                    OrbitButton("Send", action: onSend).disabled(screen.privateMode || voice.connecting || OrbitText.isBlank(input))
                }.controlSize(.large).padding(.top, 8)
                if let counter = OrbitComposer.counter(input) { Text(counter).font(.caption.monospaced()).foregroundStyle(OrbitComposer.isOver(input) ? Color.red : Color.secondary).frame(maxWidth: .infinity, alignment: .trailing) }
            }
        }
    }
    @ViewBuilder private var setupContent: some View {
                    SetupCardView(store: store, workspace: workspace, reminders: reminders, voice: voice, screen: screen, cards: cards, onVoice: onVoice, onLocate: onLocate)
                    if !cards.visible.isEmpty { TaskCardsView(store: cards, reminders: reminders, workspace: workspace, stopVoice: voice.stop) }
    }
}
