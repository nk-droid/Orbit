import SwiftUI
/// Pending changes (spec: parallel-tools §4.5): the reviews the assistant prepared together. Approve all covers the changes a tap can approve;
/// the others keep their own confirmation. Each change's own card keeps its buttons. Same labels and order as web `PendingChangesCard`
/// (shared/config/parallel.json `group`).
@MainActor private final class PendingChangesState: ObservableObject { @Published var busy = false }
struct PendingChangesCardView: View {
    @ObservedObject var group: ApprovalGroup
    @StateObject private var state = PendingChangesState()
    private let rules = ParallelRules.shared
    private static let stateLabel: [MemberState: String] = [.pending: "Waiting for you", .approved: "Approved", .rejected: "Rejected", .failed: "Failed", .done: "Decided"]
    var body: some View {
        let pending = group.entries.filter { $0.state == .pending }
        VStack(alignment: .leading, spacing: 10) {
            Text(rules.groupIntro).font(OrbitTypography.body(12)).foregroundStyle(.secondary)
            ForEach(Array(group.entries.enumerated()), id: \.element.id) { index, entry in
                VStack(alignment: .leading, spacing: 3) {
                    HStack(spacing: 6) {
                        Text("\(index + 1).").font(OrbitTypography.body(12)).foregroundStyle(.secondary)
                        Text(rules.sourceLabel(entry.member.source.rawValue)).font(OrbitTypography.mono(8)).padding(.horizontal, 6).padding(.vertical, 2).background(.primary.opacity(0.07), in: Capsule())
                        Text(entry.member.summary).font(OrbitTypography.body(13)).fontWeight(.semibold)
                    }
                    Text((entry.member.targets.prefix(3).joined(separator: ", ").isEmpty ? "" : entry.member.targets.prefix(3).joined(separator: ", ") + " · ")
                         + (Self.stateLabel[entry.state] ?? entry.state.rawValue)
                         + (entry.state == .pending && !entry.member.tap ? " · " + rules.ownConfirmation : "")).font(OrbitTypography.body(11)).foregroundStyle(.secondary)
                    if let error = entry.error { Text(error).font(OrbitTypography.body(12)).foregroundStyle(.red).textSelection(.enabled) }
                }
            }
            if !pending.isEmpty {
                HStack {
                    Button(rules.approveAll) { run { await group.approveAll() } }.disabled(state.busy || !pending.contains { $0.member.tap })
                    Button(rules.rejectAll) { run { await group.rejectAll() } }.disabled(state.busy)
                }.controlSize(.small)
            }
        }
    }
    private func run(_ work: @escaping @MainActor () async -> Void) { state.busy = true; Task { await work(); state.busy = false } }
}
