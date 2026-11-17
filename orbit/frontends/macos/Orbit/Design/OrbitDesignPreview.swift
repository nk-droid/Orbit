#if DEBUG
import Combine
import SwiftUI

/// Isolated visual QA: never creates an account, opens audio, or activates a backend store.
@MainActor private final class OrbitPreviewModel: ObservableObject {
    @Published var input = ""
    let cards = TaskCardStore()
    let reminders = ReminderStore()
    let workspace = WorkspaceStore()
    init() {
        _ = cards.present(["kind": "note", "title": "A quieter workspace", "body": "Keep the assistant in view. Cards appear beside Orbit when there is room, and stack below it on a smaller screen."])
        _ = cards.present(["kind": "checklist", "title": "Ready for your day", "body": "A suggested checklist. These steps stay in this preview.", "items": ["Review your schedule", "Choose one thing to focus on", "Leave a little room to think"]])
    }
}
struct OrbitDesignPreviewApp: App {
    var body: some Scene { WindowGroup("Orbit · Design Preview") { OrbitDesignPreview().preferredColorScheme(.dark).font(OrbitTypography.body()).foregroundStyle(OrbitGlassDesign.color("ink")).tint(OrbitGlassDesign.color("accent")) }.defaultSize(width: 1100, height: 760) }
}
private struct OrbitDesignPreview: View {
    @StateObject private var model = OrbitPreviewModel()
    private var phase: String { CommandLine.arguments.contains("--approval") ? "approval" : "standby" }
    private func hero(compact: Bool = false) -> some View {
        VStack(spacing: 24) {
            if !compact { Text("PERSONAL ASSISTANT").font(OrbitTypography.mono(9)).tracking(2.5).foregroundStyle(.secondary) }
            OrbitPresence(phase: phase).frame(width: compact ? 112 : 250, height: compact ? 112 : 250)
            Text(phase == "approval" ? "AWAITING REVIEW" : "STANDBY").font(OrbitTypography.title(13)).tracking(3).foregroundStyle(OrbitGlassDesign.color(phase == "approval" ? "warm" : "accent"))
            Text("Type a thought. Or tap Orbit to talk.").font(OrbitTypography.body(14)).foregroundStyle(.secondary)
        }.frame(maxWidth: .infinity).padding(24)
    }
    var body: some View {
        GeometryReader { geometry in
            VStack(spacing: 0) {
                HStack(spacing: 12) { OrbitLogo().frame(width: 26, height: 26); Text("ORBIT").font(OrbitTypography.title(12)).tracking(2.4); Spacer(); Text("LOCAL DESIGN PREVIEW").font(OrbitTypography.mono(9)).foregroundStyle(.secondary) }.padding(.horizontal, 22).frame(height: 54)
                Divider()
                if geometry.size.width >= 900 {
                    HStack(spacing: 36) { hero(); ScrollView { TaskCardsView(store: model.cards, reminders: model.reminders, workspace: model.workspace, stopVoice: {}).padding(.vertical, 24) }.frame(maxWidth: 560) }.padding(.horizontal, 32).frame(maxHeight: .infinity)
                } else {
                    ScrollView { VStack(spacing: 24) { hero(compact: true); TaskCardsView(store: model.cards, reminders: model.reminders, workspace: model.workspace, stopVoice: {}) }.padding(24) }
                }
                TaskCardShelfView(store: model.cards)
                Divider()
                HStack(spacing: 17) {
                    if geometry.size.width > 700 { OrbitPresence(phase: phase, small: true).frame(width: 46, height: 46); Text("MICROPHONE OFF").font(OrbitTypography.mono(9)).foregroundStyle(.secondary) }
                    TextField("Type to Orbit, or just say it…", text: $model.input).textFieldStyle(.plain).padding(16).overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(OrbitGlassDesign.color("accent").opacity(0.28), lineWidth: 1))
                }.padding(.horizontal, 22).padding(.vertical, 13)
            }
        }.background { OrbitGlassBackdrop() }.frame(minWidth: 400, minHeight: 520)
    }
}
#endif
