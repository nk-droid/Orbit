import Combine
import SwiftUI

@MainActor private final class CardViewState: ObservableObject {
    @Published var error: String?
    /// The card being dragged by its header and how far it has moved (points).
    @Published var drag: (id: String, offset: CGSize)?
}
/// Entry and exit: grows out of, and shrinks into, the Orbit logo.
private struct PopFromLogo: ViewModifier {
    var dx: Double, dy: Double, active: Bool
    func body(content: Content) -> some View { content.scaleEffect(active ? 0.15 : 1).offset(x: active ? dx : 0, y: active ? dy : 0).opacity(active ? 0 : 1) }
}
struct TaskCardsView: View {
    @ObservedObject var store: TaskCardStore
    @ObservedObject var reminders: ReminderStore
    @ObservedObject var workspace: WorkspaceStore
    var stopVoice: () -> Void
    var notion: NotionStore? = nil
    var github: GitHubStore? = nil
    var group: ApprovalGroup? = nil
    var browse: BrowserSessionStore? = nil
    var workflows: WorkflowStore? = nil
    var tasks: TaskStore? = nil
    var onSources: () -> Void = {}
    var devices: DeviceCommandStore? = nil
    var memory: MemoryStore? = nil
    var onMemoryContinue: (Bool) -> Void = { _ in }
    var onMemoryReview: () -> Void = {}
    @StateObject private var state = CardViewState()
    var stage = false
    /// Offscreen renders (`--check-stage`): ImageRenderer can't draw scroll views, so card bodies are drawn directly.
    var scrolls = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    var body: some View {
        if stage { stageBody } else { listBody }
    }
    private var listBody: some View {
        VStack(spacing: 14) {
            if let error = state.error { Text(error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            if let big = store.maximizedId, store.cards.count > 1 {
                HStack { Text("+\(store.cards.count - 1) more card\(store.cards.count == 2 ? "" : "s") · press Esc or Restore size to see them").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")); Spacer() }
                Button("") { store.unmaximize() }.keyboardShortcut(.cancelAction).opacity(0).frame(width: 0, height: 0).accessibilityHidden(true).id(big)
            }
            ForEach(store.maximizedId.flatMap { id in store.cards.first { $0.id == id }.map { [$0] } } ?? Array(store.visible.reversed())) { card in
                cardView(card, box: nil)
            }
        }.frame(maxWidth: 520)
    }
    /// Cards pop out of the logo and travel to slots at the screen edges (spec: card-layout). Each card is independent:
    /// pressing it brings it to the front and dragging its header moves it anywhere on the stage.
    private var stageBody: some View {
        let layout = store.layoutState, orb = layout.orb
        return ZStack(alignment: .topLeading) {
            if store.maximizedId != nil { Button("") { store.unmaximize() }.keyboardShortcut(.cancelAction).opacity(0).frame(width: 0, height: 0).accessibilityHidden(true) }
            ForEach(layout.placements.filter { !$0.hidden && $0.rect != nil }) { place in
                if let rect = place.rect, let card = store.cards.first(where: { $0.id == place.id }) {
                    let dx = Double(orb.x) - Double(rect.x + rect.w / 2), dy = Double(orb.y) - Double(rect.y + rect.h / 2)
                    let offset = state.drag?.id == place.id ? state.drag!.offset : .zero
                    cardView(card, box: rect)
                    .frame(width: CGFloat(rect.w), height: CGFloat(rect.h))
                    .position(x: CGFloat(rect.x) + CGFloat(rect.w) / 2, y: CGFloat(rect.y) + CGFloat(rect.h) / 2)
                    .offset(offset)
                    .simultaneousGesture(DragGesture(minimumDistance: 0).onChanged { _ in store.raise(card.id) })
                    .zIndex(Double(place.z))
                    .transition(reduceMotion ? .opacity : .modifier(active: PopFromLogo(dx: dx, dy: dy, active: true), identity: PopFromLogo(dx: dx, dy: dy, active: false)))
                }
            }
            if let error = state.error { Text(error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).padding(8).background(.regularMaterial).zIndex(1000) }
        }
        .animation(reduceMotion ? nil : .easeOut(duration: 0.28), value: layout)
    }
    /// Dragging a card's header moves it; on release the card stays where it was dropped (the layout clamps it to the stage).
    private func headerDrag(_ card: OrbitTaskCard, box: StageBox?) -> some Gesture {
        DragGesture(minimumDistance: LayoutSettings.shared.num("animation", "dragThreshold"))
            .onChanged { value in
                guard box != nil, store.maximizedId == nil else { return }
                var still = Transaction(); still.disablesAnimations = true
                withTransaction(still) { state.drag = (card.id, value.translation) }
            }
            .onEnded { value in
                guard let box, store.maximizedId == nil else { state.drag = nil; return }
                var still = Transaction(); still.disablesAnimations = true
                withTransaction(still) {
                    store.move(card.id, x: Double(box.x) + value.translation.width, y: Double(box.y) + value.translation.height)
                    state.drag = nil
                }
            }
    }
    @ViewBuilder private func cardView(_ card: OrbitTaskCard, box: StageBox?) -> some View {
        let tone = cardTone(card)
        let big = card.id == store.maximizedId, fixed = box != nil
        let attention = store.needsAttention(card)
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .center, spacing: 11) {
                Image(systemName: card.kind == "chart" ? "chart.xyaxis.line" : card.kind == "checklist" ? "checkmark" : card.kind.hasPrefix("reminder") ? "bell" : card.kind == "google_accounts" ? "person.crop.circle" : card.kind == "workspace" ? "arrow.up.right" : card.kind == "browser_session" ? "globe" : card.kind.hasPrefix("workflow") ? "arrow.triangle.2.circlepath" : card.kind == "task" ? "checklist" : card.kind == "device_request" ? "laptopcomputer.and.arrow.down" : card.kind == "memory" ? "brain" : card.kind == "places" ? "mappin.and.ellipse" : card.kind == "route" ? "arrow.triangle.turn.up.right.diamond" : card.kind == "weather" ? "cloud.sun" : card.kind.hasPrefix("mail") ? "envelope" : card.kind == "chat_messages" ? "bubble.left" : card.kind.hasPrefix("notion") ? "n.square" : card.kind == "pending_changes" ? "checklist.checked" : card.kind.hasPrefix("github") ? "chevron.left.forwardslash.chevron.right" : "text.alignleft").font(.system(size: 13, weight: .medium)).foregroundStyle(tone).frame(width: 32, height: 32)
                    .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(LinearGradient(colors: [tone.opacity(0.2), tone.opacity(0.06)], startPoint: .topLeading, endPoint: .bottomTrailing)))
                    .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).strokeBorder(tone.opacity(0.35), lineWidth: 1)).shadow(color: tone.opacity(0.25), radius: 8)
                VStack(alignment: .leading, spacing: 3) {
                    Text(card.kind == "device_request" ? "FROM YOUR OTHER DEVICE" : card.kind == "memory" ? "MEMORY · ALL YOUR DEVICES" : ["places", "route", "weather"].contains(card.kind) ? "GOOGLE MAPS" : card.kind == "mail_list" || card.kind == "mail_thread" ? "GMAIL · UNTRUSTED CONTENT" : card.kind == "chat_messages" ? "GOOGLE CHAT · UNTRUSTED CONTENT" : card.kind == "task" ? "TASK · CONTINUES ON ANY OF YOUR DEVICES" : card.kind == "workflow_draft" ? "WORKFLOW DRAFT · REVIEW BEFORE SAVING" : card.kind == "workflow_run" ? "WORKFLOW RUN" : card.kind == "workflows" ? "SAVED WORKFLOWS" : card.kind == "browser_session" ? "ORBIT BROWSER · SIGNED OUT, ON ORBIT’S SERVER" : card.kind == "workspace" || card.kind == "google_accounts" ? "GOOGLE WORKSPACE" : card.kind == "notion_accounts" ? "NOTION" : card.kind == "notion_review" ? "NOTION · REVIEW BEFORE IT CHANGES" : card.kind == "notion_list" || card.kind == "notion_page" || card.kind == "notion_pages" ? "NOTION · UNTRUSTED CONTENT" : card.kind == "pending_changes" ? "REVIEW BEFORE ANYTHING CHANGES" : card.kind == "github_accounts" ? "GITHUB" : card.kind == "github_review" ? "GITHUB · REVIEW BEFORE IT CHANGES" : card.kind.hasPrefix("github") ? "GITHUB · UNTRUSTED CONTENT" : card.kind == "chart" ? "GRAPH · THIS SESSION" : card.kind == "checklist" ? "SUGGESTED CHECKLIST · THIS SESSION" : card.kind == "note" ? "NOTE · THIS SESSION" : card.kind == "result" ? "ACTION RESULT" : "REMINDERS").font(OrbitTypography.mono(8.5)).tracking(1.2).foregroundStyle(OrbitGlassDesign.color("muted")).lineLimit(1)
                    Text(card.title).font(OrbitTypography.title(15)).foregroundStyle(OrbitGlassDesign.color("ink")).lineLimit(1)
                }
                Spacer()
                if attention { OrbitBadge(text: "Needs you", tone: OrbitGlassDesign.color("warm")) }
                Button { big ? store.unmaximize() : store.maximize(card.id) } label: { Image(systemName: big ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right")}.buttonStyle(OrbitHeaderButtonStyle()).accessibilityLabel(big ? "Restore \(card.title) to normal size" : "Maximize \(card.title)").help(big ? "Restore size (Esc)" : "Maximize")
                Button { store.minimize(card.id) } label: { Image(systemName: "minus") }.buttonStyle(OrbitHeaderButtonStyle()).accessibilityLabel("Minimize \(card.title) card")
                Button { store.dismiss(card.id) } label: { Image(systemName: "xmark") }.buttonStyle(OrbitHeaderButtonStyle()).accessibilityLabel("Close \(card.title) card").help("Close card")
            }.padding(.leading, 16).padding(.trailing, 10).padding(.vertical, 13).overlay(alignment: .bottom) { LinearGradient(colors: [.white.opacity(0.02), .white.opacity(0.1), .white.opacity(0.02)], startPoint: .leading, endPoint: .trailing).frame(height: 1) }
            .contentShape(Rectangle()).gesture(headerDrag(card, box: box), including: stage && fixed && !big ? .all : .subviews)
            #if os(macOS)
            .onHover { inside in guard stage, fixed, !big else { return }; if inside { NSCursor.openHand.push() } else { NSCursor.pop() } }
            #endif
            let inner = VStack(alignment: .leading, spacing: 12) {
            if card.kind == "browser_session", let browse { BrowserSessionCardView(store: browse) }
            if card.kind == "workflow_draft", let workflows, let ref = card.workflowRef { WorkflowDraftCardView(store: workflows, draftId: ref) }
            if card.kind == "workflow_run", let workflows, let ref = card.workflowRef { WorkflowRunCardView(store: workflows, runId: ref) }
            if card.kind == "workflows", let workflows { WorkflowListCardView(store: workflows) }
                    if card.kind == "task", let tasks, let ref = card.taskRef { TaskPlanView(store: tasks, taskId: ref) { id in store.recordReminder(["action": "create"], ["status": "synced", "reminder": ["id": id]], reminders) } }
            if let data = card.data, ["places", "route", "weather"].contains(card.kind) { MapsResultCardView(data: data, onSources: onSources) }
            if let data = card.data, card.kind == "device_request", let devices { DeviceRequestView(data: data, store: devices) }
            if let data = card.data, card.kind == "memory", let memory { MemoryCardView(data: data, store: memory, onContinue: onMemoryContinue, onReview: onMemoryReview) }
            if let data = card.data, card.kind == "mail_list" { MailListCardView(data: data) }
            if let data = card.data, card.kind == "mail_thread" { MailThreadCardView(data: data) }
            if let data = card.data, card.kind == "chat_messages" { ChatMessagesCardView(data: data) }
            if card.kind == "reminder_draft" { ReminderDraftCardView(card: card, store: store, reminders: reminders) }
            if card.kind == "google_accounts" { GoogleAccountsCardView(store: workspace, stopVoice: stopVoice) }
            if card.kind == "notion_accounts", let notion { NotionAccountsCardView(store: notion, stopVoice: stopVoice) }
            if card.kind == "notion_review", let row = card.notion, let notion { NotionReviewCardView(row: row, store: notion, stopVoice: stopVoice).id(row["id"] as? String ?? card.id) }
            if let data = card.data, card.kind == "notion_list" { NotionListCardView(data: data, stopVoice: stopVoice) }
            if let data = card.data, card.kind == "notion_page" { NotionPageCardView(data: data, stopVoice: stopVoice) }
            if let data = card.data, card.kind == "notion_pages" { NotionPagesCardView(data: data, stopVoice: stopVoice) }
            if card.kind == "pending_changes", let group { PendingChangesCardView(group: group) }
            if card.kind == "github_accounts", let github { GitHubAccountsCardView(store: github, stopVoice: stopVoice) }
            if card.kind == "github_review", let row = card.github, let github { GitHubReviewCardView(row: row, store: github, stopVoice: stopVoice).id(row["id"] as? String ?? card.id) }
            if let data = card.data, card.kind == "github_list" { GitHubListCardView(data: data, stopVoice: stopVoice) }
            if let data = card.data, card.kind == "github_item" { GitHubItemCardView(data: data, stopVoice: stopVoice) }
            if let data = card.data, card.kind == "github_code" { GitHubCodeCardView(data: data, stopVoice: stopVoice) }
            if card.kind == "workspace", let row = card.workspace { WorkspaceActionCardView(row: row, store: workspace, stopVoice: stopVoice).id((row["confirmation"] as? [String: Any])?["challengeId"] as? String ?? card.id) }
            if !card.body.isEmpty {
                if ["note", "checklist", "chart"].contains(card.kind) { LightTextView(text: card.body) }
                else { Text(card.body).font(OrbitTypography.body(13)).textSelection(.enabled).foregroundStyle(card.status == "error" || card.status == "conflict" ? .red : .primary) }
            }
            if card.kind == "chart", let graph = card.chart { ChartCardView(graph: graph) }
            if card.kind == "checklist" {
                ForEach(card.items.indices, id: \.self) { index in
                    Toggle(isOn: Binding(get: { card.checked.contains(index) }, set: { _ in store.toggle(card.id, index) })) {
                        Text(card.items[index]).font(OrbitTypography.body(13)).strikethrough(card.checked.contains(index)).foregroundStyle(card.checked.contains(index) ? .secondary : .primary)
                    }
                }
                Text("\(card.checked.count) of \(card.items.count) checked · this session").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            }
            if card.kind == "reminder" || card.kind == "reminder_list" {
                if card.kind == "reminder_list" { Text(card.status == "synced" && reminders.online && reminders.queue.isEmpty ? "Account snapshot" : "Device cache").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
                let rows = card.reminderIds.compactMap { id in reminders.items.first { $0.id == id } }
                if rows.isEmpty && card.kind == "reminder" { Text("This reminder is no longer in this device’s current view.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted")) }
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) { ForEach(rows) { item in reminderRow(item, compact: card.kind == "reminder_list") } }
                }.frame(maxHeight: card.kind == "reminder_list" ? 250 : 180)
                Text(reminders.alertStatus).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
                if let offset = card.nextOffset { Button("Next page") { Task {
                    let args: [String: Any] = ["action": "list", "includeHistory": card.includeHistory, "offset": offset]
                    let result = await reminders.tool(args); store.recordReminder(args, result, reminders)
                } }.disabled(reminders.syncing).controlSize(.small) }
            }
            }.padding(.horizontal, 18).padding(.vertical, 16).font(OrbitTypography.body(13)).foregroundStyle(OrbitGlassDesign.color("ink")).orbitCardControls()
            if fixed && scrolls { OrbitCardScroll { inner } } else { inner }
            // A footer only for cards that have one (Maps sources). It stays put while the body scrolls.
            if let data = card.data, ["places", "route", "weather"].contains(card.kind) {
                MapsSourcesFooter(data: data, onSources: onSources)
                    .padding(.horizontal, 18).padding(.top, 10).padding(.bottom, 12)
                    .overlay(alignment: .top) { LinearGradient(colors: [.white.opacity(0.02), .white.opacity(0.1), .white.opacity(0.02)], startPoint: .leading, endPoint: .trailing).frame(height: 1) }
            }
        }.frame(maxWidth: .infinity, minHeight: big && !fixed ? 420 : nil, alignment: .topLeading).modifier(OrbitCardShell(tone: tone, lifted: state.drag?.id == card.id || big))
        .accessibilityElement(children: .contain).accessibilityLabel(big ? "\(card.title), maximized" : card.title)
        .accessibilityAction(named: big ? "Restore \(card.title) to normal size" : "Maximize \(card.title)") { big ? store.unmaximize() : store.maximize(card.id) }
        .accessibilityAction(named: "Minimize \(card.title)") { store.minimize(card.id) }
        .accessibilityAction(named: "Close \(card.title)") { store.dismiss(card.id) }

    }
    private func cardTone(_ card: OrbitTaskCard) -> Color {
        let status = card.workspace?["status"] as? String ?? card.status ?? ""
        if card.kind == "device_request" { return OrbitGlassDesign.color((card.data?["state"] as? String ?? "waiting") == "waiting" ? "warm" : card.data?["state"] as? String == "done" ? "ok" : "accent") }
        if card.kind == "task" { return OrbitGlassDesign.color(["awaiting_approval", "needs_attention"].contains(status) ? "warm" : status == "completed" ? "ok" : ["expired", "cancelled"].contains(status) ? "alert" : "accent") }
        return OrbitGlassDesign.color((card.kind == "workspace" || card.kind == "browser_session") && ["pending", "confirmation_required"].contains(status) ? "warm" : card.kind.hasPrefix("workflow") && ["waiting_user", "waiting_approval", "needs_review", "paused"].contains(status) ? "warm" : ["notion_review", "github_review", "pending_changes"].contains(card.kind) && ["pending", "unknown"].contains(status) ? "warm" : ["error", "conflict", "failed", "unknown"].contains(status) ? "alert" : ["succeeded", "synced", "completed", "saved"].contains(status) ? "ok" : "accent")
    }
    private func reminderRow(_ item: OrbitReminder, compact: Bool) -> some View {
        let pending = reminders.queue.filter { $0.id == item.id }, conflict = pending.first { $0.error != nil }
        return VStack(alignment: .leading, spacing: 8) {
            Divider()
            HStack(alignment: .top) { Text(item.title).font(OrbitTypography.title(15)); Spacer(); Text(conflict != nil ? "Needs review" : !pending.isEmpty ? "Sync pending" : item.status == "pending" ? item.date <= Date() ? "Overdue" : "Upcoming" : item.status.capitalized).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            Text(item.localLabel(reminders.deviceTimezone)).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted"))
            Text(conflict?.error ?? (!pending.isEmpty ? "Saved on this device · awaiting sync" : reminders.online ? "Saved to your account" : "Device copy · offline")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            OrbitFlow {
                if conflict != nil { Button("Use latest saved version") { attempt { try reminders.discard(item.id) } } }
                else if item.status == "pending" {
                    Button("Done") { change("complete", item) }.accessibilityLabel("Complete \(item.title)")
                    if !compact {
                        Button("Snooze 10 min") { change("snooze", item) }
                        Button("Cancel reminder") { change("cancel", item) }
                    }
                } else { Button("Reopen") { change("reopen", item) } }
            }.controlSize(.small)
        }
    }
    private func attempt(_ action: () throws -> Void) { do { try action(); state.error = nil } catch { state.error = error.localizedDescription } }
    private func change(_ action: String, _ item: OrbitReminder) { attempt {
        try reminders.enqueue(action, id: item.id, revision: item.revision, due: action == "snooze" ? Date().addingTimeInterval(600) : nil, timezone: action == "snooze" ? reminders.deviceTimezone : nil)
    } }
}

/// Undo for the last close, and deck notices.
struct CardUndoView: View {
    @ObservedObject var store: TaskCardStore
    var body: some View {
        let notice = store.notice
        if notice.undoCount > 0 || !notice.text.isEmpty {
            HStack {
                Text(notice.undoCount > 1 ? "Closed \(notice.undoCount) cards" : notice.undoCount == 1 ? "Closed ‘\(notice.undoTitle ?? "card")’" : notice.text).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted"))
                Spacer()
                if notice.undoCount > 0 { Button("Undo") { store.undo() }.keyboardShortcut("z", modifiers: [.command, .shift]) } else { Button("Dismiss") { store.clearNotice() } }
            }.controlSize(.small).padding(.horizontal, 24).padding(.vertical, 8).background(OrbitGlassDesign.color("surface")).accessibilityElement(children: .combine)
        }
    }
}

struct TaskCardShelfView: View {
    @ObservedObject var store: TaskCardStore
    var body: some View {
        let background = store.cards.filter(\.minimized)
        let waiting = background.filter { store.needsAttention($0) }.count
        if !background.isEmpty {
            ScrollView(.horizontal) {
                HStack(spacing: 8) {
                    Text("IN BACKGROUND · \(background.count)" + (waiting > 0 ? " · \(waiting) NEED\(waiting == 1 ? "S" : "") YOU" : "")).font(OrbitTypography.mono(9)).foregroundStyle(waiting > 0 ? OrbitGlassDesign.color("warm") : .secondary).padding(.trailing, 8)
                    ForEach(background) { card in
                        let attention = store.needsAttention(card)
                        HStack(spacing: 2) {
                            Button { store.restore(card.id) } label: { HStack(spacing: 12) { Text((attention ? "● " : "") + card.title).lineLimit(1); Image(systemName: "arrow.up.right").font(.system(size: 9)) }.font(OrbitTypography.body(11)).padding(.horizontal, 12).padding(.vertical, 8).background(OrbitGlassDesign.color("surface"), in: RoundedRectangle(cornerRadius: 4)).overlay(RoundedRectangle(cornerRadius: 4).stroke(OrbitGlassDesign.color("muted").opacity(0.25), lineWidth: 1)) }.buttonStyle(.plain).accessibilityLabel("Restore \(card.title) card" + (attention ? ", needs you" : ""))
                            Button { store.maximize(card.id) } label: { Image(systemName: "arrow.up.left.and.arrow.down.right").font(.system(size: 10)).frame(width: max(24, Platform.headerControlSize - 2), height: max(28, Platform.headerControlSize)).contentShape(Rectangle()) }.buttonStyle(.plain).foregroundStyle(OrbitGlassDesign.color("muted")).accessibilityLabel("Maximize \(card.title)").help("Maximize")
                            Button { store.dismiss(card.id) } label: { Image(systemName: "xmark").font(.system(size: 10)).frame(width: max(24, Platform.headerControlSize - 2), height: max(28, Platform.headerControlSize)).contentShape(Rectangle()) }.buttonStyle(.plain).foregroundStyle(OrbitGlassDesign.color("muted")).accessibilityLabel("Close \(card.title) card").help("Close")
                        }
                    }
                    if background.count > 1 { Button("Restore all") { store.restoreAll() }.controlSize(.small) }
                }.padding(.horizontal, 24).padding(.vertical, 12)
            }.frame(maxHeight: 58)
        }
    }
}
