#if os(macOS)
import SwiftUI

struct ScreenAwarenessView: View {
    @ObservedObject var screen: ScreenAwareness
    let stopCloud: () -> Void
    private var busy: Bool { ["choosing", "analyzing"].contains(screen.phase) }
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack { Text(screen.pending == nil ? "Local screen awareness" : "Allow screen access for this session?").font(.headline); Spacer(); OrbitButton("Close", action: screen.finish) }
            Text("On this Mac · no cloud processing").font(.caption).foregroundStyle(.secondary)
            Text("Apple on-device model + local OCR. Reads visible text; pictures, icons, and chart shapes are not interpreted. Requires Apple Intelligence.").font(.caption).foregroundStyle(.secondary)
            if let consent = screen.pending {
                Text("Allow Orbit to analyze the screen/window you choose for this app session? Later screenshot and watch requests reuse this approval and source.")
                Text("Cloud voice stops before analysis. Images and local answers are not uploaded or saved to history. Answers are read aloud with the Mac’s own voice, not the cloud. Done keeps access; Stop screen access revokes it.").font(.caption)
                questionField
                modelButton
                Text(ConfirmationRules.voiceHint + " The macOS picker still needs a click.").font(.caption).foregroundStyle(.secondary)
                HStack { OrbitButton("Cancel", action: screen.finish); OrbitButton("Allow screen access for this session") { screen.approve(consent.id, stopCloud: stopCloud) }.disabled(!screen.ready || screen.checking) }
            } else {
                Text(screen.phase == "choosing" ? "Choose a source in the macOS picker." : screen.phase == "analyzing" ? "Analyzing locally…" : screen.phase == "sharing" ? "Watching locally. Done pauses analysis and keeps session access." : screen.phase == "result" ? "Local answer · session screen access stays available." : screen.sourceReady ? "Screen access is ready for another question." : "Session approval is remembered. Choose an OS source to reconnect.")
                questionField
                if !screen.ready { modelButton }
                if !screen.answer.isEmpty { Text(screen.answer).textSelection(.enabled) }
                OrbitToggle("Read answers aloud on this Mac", isOn: $screen.readAloud).toggleStyle(.checkbox).font(.caption)
                if screen.sourceReady {
                    HStack { OrbitButton("Analyze screen") { screen.run("snapshot") }; OrbitButton("Watch screen") { screen.run("stream") } }.disabled(busy || !screen.ready)
                } else { OrbitButton("Choose screen source") { screen.chooseSource() }.disabled(busy || !screen.ready) }
                Text("Local models can miss small text. Analysis cannot execute actions. The menu-bar screen-access control stays visible until you stop access.").font(.caption).foregroundStyle(.secondary)
                HStack { OrbitButton("Done · keep screen access", action: screen.finish); OrbitButton("Stop screen access", action: screen.stop) }
            }
            if !screen.error.isEmpty { Text(screen.error).foregroundStyle(.orange).font(.caption).textSelection(.enabled) }
        }.padding(22).frame(maxWidth: 560).background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 18))
        // The Apple model check runs when the panel opens; there is no button for it.
        .onAppear { if !screen.ready && !screen.checking { screen.checkModel() } }
    }
    private var questionField: some View { TextField("Question for the local model", text: $screen.question).textFieldStyle(.roundedBorder).disabled(busy).accessibilityLabel("Local screen question") }
    private var modelButton: some View { Text(screen.checking ? "Checking Apple’s local model…" : screen.ready ? "Apple local model ready" : "Apple’s local model isn’t ready. Reopen this panel to check again.").font(.caption).foregroundStyle(.secondary) }
}
#endif
