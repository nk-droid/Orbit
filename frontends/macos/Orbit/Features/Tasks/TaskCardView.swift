import Combine
import SwiftUI
@MainActor private final class TaskCardState: ObservableObject { @Published var error = "" }
private let stepWords = ["planned": "Planned", "awaiting_approval": "Waiting for approval", "applying": "Creating…", "succeeded": "Reminder created", "failed": "Not created", "cancelled": "Cancelled", "done": "Done", "skipped": "Skipped"]
private func whenText(_ value: String?) -> String {
    guard let value, let date = DeviceTime.parse(value) else { return "" }
    let format = DateFormatter(); format.dateStyle = .medium; format.timeStyle = .short
    return format.string(from: date)
}
/// One task on every device: status, where it started and continues, who approved, and each step's real result.
struct TaskPlanView: View {
    @ObservedObject var store: TaskStore
    let taskId: String
    var showReminder: (String) -> Void
    @StateObject private var state = TaskCardState()
    var body: some View {
        if let task = store.tasks.first(where: { $0["id"] as? String == taskId }), let model = store.model { content(task, model) }
        else { Text("This task is no longer on this device.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted")) }
    }
    private func act(_ run: () throws -> Void) { do { try run(); state.error = "" } catch { state.error = error.localizedDescription } }
    private func verb(_ command: TaskCommand) -> String { command.type == "approve" ? "Approval" : command.type == "reject" ? "Rejection" : command.type == "cancel" ? "Cancel" : command.type == "focus" ? "Continue here" : "Your change" }
    @ViewBuilder private func content(_ task: [String: Any], _ model: TaskModel) -> some View {
        let lines = model.indicators(task), status = task["status"] as? String ?? "", approval = task["approval"] as? [String: Any]
        let steps = task["steps"] as? [[String: Any]] ?? []
        let queued = store.pending(taskId), failed = queued.first { $0.errorCode != nil }
        let waiting = status == "awaiting_approval" && approval?["decision"] as? String == "pending"
        let open = !["completed", "cancelled", "expired", "executing"].contains(status)
        let toCreate = steps.filter { $0["kind"] as? String == "reminder.create" && $0["status"] as? String != "succeeded" }.count
        let focusCurrent = (task["focusDevice"] as? [String: Any])?["current"] as? Bool == true
        VStack(alignment: .leading, spacing: 8) {
            Text(lines.label + ((task["summary"] as? String).flatMap { $0.isEmpty ? nil : " · " + $0 } ?? "")).font(OrbitTypography.body(13))
            Text(lines.origin).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            if let focus = lines.focus { Text(focus).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if let line = lines.approval { Text(line + ((approval?["decidedAt"] as? String).map { " · " + whenText($0) } ?? "")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if waiting, let by = approval?["requestedByDevice"] as? [String: Any] { Text("Requested on \(TaskModel.deviceLabel(by)) · expires \(whenText(approval?["expiresAt"] as? String))").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            ForEach(steps.indices, id: \.self) { index in
                let step = steps[index], id = step["id"] as? String ?? "", stepStatus = step["status"] as? String ?? "", title = step["title"] as? String ?? ""
                if step["kind"] as? String == "checklist" {
                    Toggle(isOn: Binding(get: { stepStatus == "done" }, set: { done in act { try store.setStep(taskId, id, done: done) } })) {
                        Text(title).font(OrbitTypography.body(13)).strikethrough(stepStatus == "done").foregroundStyle(stepStatus == "done" ? .secondary : .primary)
                    }.disabled(!open || !queued.isEmpty)
                } else {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(title).font(OrbitTypography.body(13))
                        Text(TaskModel.stepTime(step)).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
                        let result = (step["result"] as? [String: Any])?["error"] as? String
                        Text((stepWords[stepStatus] ?? stepStatus) + (result.map { " — " + $0 } ?? "")).font(OrbitTypography.body(11)).foregroundStyle(stepStatus == "failed" ? .red : .secondary)
                        if stepStatus == "succeeded", let reminderId = (step["result"] as? [String: Any])?["reminderId"] as? String { Button("Show reminder") { showReminder(reminderId) }.buttonStyle(OrbitLinkButtonStyle()).font(OrbitTypography.body(11)) }
                    }
                }
            }
            if waiting, toCreate > 0 { Text("Approving creates \(toCreate) reminder\(toCreate == 1 ? "" : "s") on your account.").font(OrbitTypography.body(12)) }
            if let first = queued.first, failed == nil {
                Text(store.online ? "\(verb(first)) is sending from this device…" : "\(verb(first)) is saved on this device and will send when Orbit is online.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")).accessibilityLabel("Pending change")
            }
            if let failed { Text(failed.errorMessage ?? "").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")); Button("Discard my change") { store.discard(taskId) }.controlSize(.small) }
            if !store.online { Text("Last confirmed \(store.lastConfirmed.map { $0.formatted(date: .abbreviated, time: .shortened) } ?? "never").").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if !state.error.isEmpty { Text(state.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            OrbitFlow {
                if waiting { Button("Approve") { act { try store.approve(taskId) } }.orbitPrimary().disabled(!queued.isEmpty).keyboardShortcut(.defaultAction); Button("Reject") { act { try store.reject(taskId) } }.disabled(!queued.isEmpty) }
                if open && !focusCurrent { Button("Continue here") { act { try store.continueHere(taskId) } }.disabled(!queued.isEmpty) }
                if open { Button("Cancel task") { act { try store.cancel(taskId) } }.disabled(!queued.isEmpty) }
            }.controlSize(.small)
        }
    }
}
