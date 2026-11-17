import Combine
import SwiftUI

@MainActor private final class CardViewState: ObservableObject { @Published var error: String? }
struct TaskCardsView: View {
    @ObservedObject var store: TaskCardStore
    @ObservedObject var reminders: ReminderStore
    @ObservedObject var workspace: WorkspaceStore
    var stopVoice: () -> Void
    @StateObject private var state = CardViewState()
    var body: some View {
        VStack(spacing: 14) {
            if let error = state.error { Text(error).font(OrbitTypography.body(12)).foregroundStyle(.red) }
            ForEach(Array(store.visible.reversed())) { card in
                let tone = cardTone(card)
                VStack(alignment: .leading, spacing: 0) {
                    HStack(alignment: .center, spacing: 11) {
                        Image(systemName: card.kind == "chart" ? "chart.xyaxis.line" : card.kind == "checklist" ? "checkmark" : card.kind.hasPrefix("reminder") ? "bell" : card.kind == "google_accounts" ? "person.crop.circle" : card.kind == "workspace" ? "arrow.up.right" : "text.alignleft").font(.system(size: 12)).foregroundStyle(tone).frame(width: 28, height: 28).background(tone.opacity(0.06), in: RoundedRectangle(cornerRadius: 4)).overlay(RoundedRectangle(cornerRadius: 4).stroke(tone.opacity(0.4), lineWidth: 1))
                        VStack(alignment: .leading, spacing: 6) {
                            Text(card.kind == "workspace" || card.kind == "google_accounts" ? "GOOGLE WORKSPACE" : card.kind == "chart" ? "GRAPH · THIS SESSION" : card.kind == "checklist" ? "SUGGESTED CHECKLIST · THIS SESSION" : card.kind == "note" ? "NOTE · THIS SESSION" : card.kind == "result" ? "ACTION RESULT" : "REMINDERS").font(OrbitTypography.mono(8)).tracking(1).foregroundStyle(.secondary)
                            Text(card.title).font(OrbitTypography.title(13))
                        }
                        Spacer()
                        Button { store.minimize(card.id) } label: { Image(systemName: "minus").font(OrbitTypography.body(12)).frame(width: 28, height: 28) }.buttonStyle(.plain).foregroundStyle(.secondary).accessibilityLabel("Minimize \(card.title) card")
                        Button { store.dismiss(card.id) } label: { Image(systemName: "xmark").font(OrbitTypography.body(12)).frame(width: 28, height: 28) }.buttonStyle(.plain).foregroundStyle(.secondary).accessibilityLabel("Dismiss \(card.title) card")
                    }.padding(.horizontal, 15).padding(.vertical, 12).overlay(alignment: .bottom) { Rectangle().fill(OrbitGlassDesign.color("muted").opacity(0.16)).frame(height: 1) }
                    VStack(alignment: .leading, spacing: 12) {
                    if card.kind == "google_accounts" { GoogleAccountsCardView(store: workspace, stopVoice: stopVoice) }
                    if card.kind == "workspace", let row = card.workspace { WorkspaceActionCardView(row: row, store: workspace, stopVoice: stopVoice).id((row["confirmation"] as? [String: Any])?["challengeId"] as? String ?? card.id) }
                    if !card.body.isEmpty { Text(card.body).font(OrbitTypography.body(13)).textSelection(.enabled).foregroundStyle(card.status == "error" || card.status == "conflict" ? .red : .primary) }
                    if card.kind == "chart", let graph = card.chart { ChartCardView(graph: graph) }
                    if card.kind == "checklist" {
                        ForEach(card.items.indices, id: \.self) { index in
                            Toggle(isOn: Binding(get: { card.checked.contains(index) }, set: { _ in store.toggle(card.id, index) })) {
                                Text(card.items[index]).font(OrbitTypography.body(13)).strikethrough(card.checked.contains(index)).foregroundStyle(card.checked.contains(index) ? .secondary : .primary)
                            }.toggleStyle(.checkbox)
                        }
                        Text("\(card.checked.count) of \(card.items.count) checked · this session").font(OrbitTypography.body(10)).foregroundStyle(.secondary)
                    }
                    if card.kind == "reminder" || card.kind == "reminder_list" {
                        if card.kind == "reminder_list" { Text(card.status == "synced" && reminders.online && reminders.queue.isEmpty ? "Account snapshot" : "Device cache").font(OrbitTypography.body(10)).foregroundStyle(.secondary) }
                        let rows = card.reminderIds.compactMap { id in reminders.items.first { $0.id == id } }
                        if rows.isEmpty && card.kind == "reminder" { Text("This reminder is no longer in this device’s current view.").font(OrbitTypography.body(12)).foregroundStyle(.secondary) }
                        ScrollView {
                            VStack(alignment: .leading, spacing: 14) { ForEach(rows) { item in reminderRow(item, compact: card.kind == "reminder_list") } }
                        }.frame(maxHeight: card.kind == "reminder_list" ? 250 : 180)
                        Text(reminders.alertStatus).font(OrbitTypography.body(10)).foregroundStyle(.secondary)
                        if let offset = card.nextOffset { Button("Next page") { Task {
                            let args: [String: Any] = ["action": "list", "includeHistory": card.includeHistory, "offset": offset]
                            let result = await reminders.tool(args); store.recordReminder(args, result, reminders)
                        } }.disabled(reminders.syncing).controlSize(.small) }
                    }
                    }.padding(20)
                }.frame(maxWidth: .infinity, alignment: .leading).modifier(OrbitGlassPanel()).overlay(OrbitCornerFrame().stroke(tone.opacity(0.7), lineWidth: 1).allowsHitTesting(false))
            }
        }.frame(maxWidth: 520)
    }
    private func cardTone(_ card: OrbitTaskCard) -> Color {
        let status = card.workspace?["status"] as? String ?? card.status ?? ""
        return OrbitGlassDesign.color(card.kind == "workspace" && ["pending", "confirmation_required"].contains(status) ? "warm" : ["error", "conflict", "failed", "unknown"].contains(status) ? "alert" : ["succeeded", "synced"].contains(status) ? "ok" : "accent")
    }
    private func reminderRow(_ item: OrbitReminder, compact: Bool) -> some View {
        let pending = reminders.queue.filter { $0.id == item.id }, conflict = pending.first { $0.error != nil }
        return VStack(alignment: .leading, spacing: 8) {
            Divider()
            HStack(alignment: .top) { Text(item.title).font(OrbitTypography.title(15)); Spacer(); Text(conflict != nil ? "Needs review" : !pending.isEmpty ? "Sync pending" : item.status == "pending" ? item.date <= Date() ? "Overdue" : "Upcoming" : item.status.capitalized).font(OrbitTypography.body(10)).foregroundStyle(.secondary) }
            Text(item.localLabel(reminders.deviceTimezone)).font(OrbitTypography.body(12)).foregroundStyle(.secondary)
            Text(conflict?.error ?? (!pending.isEmpty ? "Saved on this device · awaiting sync" : reminders.online ? "Saved to your account" : "Device copy · offline")).font(OrbitTypography.body(10)).foregroundStyle(.secondary)
            HStack {
                if conflict != nil { Button("Use latest saved version") { attempt { try reminders.discard(item.id) } } }
                else if item.status == "pending" {
                    Button("Done") { change("complete", item) }.accessibilityLabel("Complete \(item.title)")
                    if !compact {
                        Button("Snooze 10 min") { change("snooze", item) }
                        Button("Cancel reminder") { change("cancel", item) }
                    }
                } else { Button("Reopen") { change("reopen", item) } }
            }.buttonStyle(.bordered).controlSize(.small)
        }
    }
    private func attempt(_ action: () throws -> Void) { do { try action(); state.error = nil } catch { state.error = error.localizedDescription } }
    private func change(_ action: String, _ item: OrbitReminder) { attempt {
        try reminders.enqueue(action, id: item.id, revision: item.revision, due: action == "snooze" ? Date().addingTimeInterval(600) : nil, timezone: action == "snooze" ? reminders.deviceTimezone : nil)
    } }
}

struct TaskCardShelfView: View {
    @ObservedObject var store: TaskCardStore
    var body: some View {
        let background = store.cards.filter(\.minimized)
        if !background.isEmpty {
            ScrollView(.horizontal) {
                HStack(spacing: 8) {
                    Text("IN BACKGROUND · \(background.count)").font(OrbitTypography.mono(9)).foregroundStyle(.secondary).padding(.trailing, 8)
                    ForEach(background) { card in Button { store.restore(card.id) } label: { HStack(spacing: 12) { Text(card.title).lineLimit(1); Image(systemName: "arrow.up.right").font(.system(size: 9)) }.font(OrbitTypography.body(11)).padding(.horizontal, 12).padding(.vertical, 8).background(OrbitGlassDesign.color("surface"), in: RoundedRectangle(cornerRadius: 4)).overlay(RoundedRectangle(cornerRadius: 4).stroke(OrbitGlassDesign.color("muted").opacity(0.25), lineWidth: 1)) }.buttonStyle(.plain).accessibilityLabel("Restore \(card.title) card") }
                }.padding(.horizontal, 24).padding(.vertical, 12)
            }.frame(maxHeight: 58)
        }
    }
}
