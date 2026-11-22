import Combine
import Foundation

/// Approval groups (spec: .kiro/specs/parallel-tools §4.5); mirrors frontends/web/src/lib/approval-group.ts and the `group` vectors in
/// shared/fixtures/voice-approval.json. The reviews the assistant prepares in one model turn, from any integration, form a group of at
/// most `group.max`. The user's next own words seal it: no more reviews join, and a later review starts a new group. A sealed or open
/// group can still be answered: a short yes or no (shared voiceApproval rule) decides only the members whose integration accepts a
/// spoken answer (Notion); Approve all and Reject all on the Pending changes card decide the members a tap can approve. The model never decides anything.
enum GroupSource: String, Sendable { case notion, github, google }
enum MemberState: String, Sendable { case pending, approved, rejected, failed, done }
struct GroupMember: Sendable {
    var source: GroupSource
    var id: String
    var summary: String
    var targets: [String]
    /// Accepts the user's own spoken or typed yes or no.
    var voice: Bool
    /// A tap on Approve all is enough (not GitHub high tier, not a Gmail send).
    var tap: Bool
    /// Seconds since the epoch; an expired review can't be decided by a spoken answer.
    var expiresAt: Double?
    var key: String { "\(source.rawValue):\(id)" }
}
struct GroupEntry: Sendable, Identifiable {
    var member: GroupMember
    var state: MemberState = .pending
    var error: String?
    var id: String { member.key }
}
struct GroupView: Sendable { var id: Int; var entries: [GroupEntry]; var sealed: Bool }
/// How one integration approves or rejects a member without its card (no busy guard); errors are thrown so a member fails alone.
struct MemberActions {
    var approve: @MainActor (GroupMember, String) async throws -> Void
    var reject: @MainActor (GroupMember) async throws -> Void
}

/// The question the assistant asks once for a group of two or more (exact text pinned by the shared vectors).
func groupPrompt(_ members: [GroupMember], rules: ParallelRules = .shared) -> String {
    let items = members.map { member -> String in
        var summary = member.summary.trimmingCharacters(in: .whitespacesAndNewlines)
        if summary.hasSuffix(".") { summary.removeLast() }
        return summary + (member.targets.first.map { $0.isEmpty ? "" : " “\($0)”" } ?? "")
    }
    let voice = members.filter(\.voice), card = members.count - voice.count
    var text = "\(members.count) changes are ready: \(items.joined(separator: "; "))."
    if !voice.isEmpty {
        let which: String
        if voice.count == members.count { which = members.count == 2 ? "both" : "all \(members.count)" }
        else {
            var labels: [String] = []
            for member in voice { let label = rules.sourceLabel(member.source.rawValue); if !labels.contains(label) { labels.append(label) } }
            which = "the \(voice.count == 1 ? "" : "\(voice.count) ")\(labels.joined(separator: " and ")) change\(voice.count == 1 ? "" : "s")"
        }
        text += " Should I go ahead with \(which)? Say yes or no."
    }
    if card > 0 { text += card == 1 ? " One needs a tap on its card." : " \(card) need a tap on their cards." }
    return text
}

@MainActor final class ApprovalGroup: ObservableObject {
    @Published private(set) var entries: [GroupEntry] = []
    @Published private(set) var sealed = false
    @Published private(set) var id = 0
    /// Set by the app: one group shared by every integration. Without it a decision for that source fails alone.
    var actions: [GroupSource: MemberActions]
    /// Called after every change, so the Pending changes card can follow the group.
    var onChange: (@MainActor (GroupView) -> Void)?
    private let parallel: ParallelRules
    private let rules: () -> VoiceApproval
    init(actions: [GroupSource: MemberActions] = [:], parallel: ParallelRules = .shared, rules: @escaping () -> VoiceApproval = { (try? NotionModel.bundled().voiceApproval) ?? VoiceApproval([:]) }) {
        self.actions = actions; self.parallel = parallel; self.rules = rules
    }
    func view() -> GroupView { GroupView(id: id, entries: entries, sealed: sealed) }
    private func emit() { onChange?(view()) }
    /// A review the assistant just prepared. Returns false when the group is full (it still has its own card).
    @discardableResult func add(_ member: GroupMember) -> Bool {
        if sealed || !entries.contains(where: { $0.state == .pending }) { entries = []; sealed = false; id += 1 }
        if entries.contains(where: { $0.member.key == member.key }) { return true }
        if entries.count >= parallel.groupMax { return false }
        entries.append(GroupEntry(member: member)); emit(); return true
    }
    func has(_ source: GroupSource, _ id: String) -> Bool { entries.contains { $0.member.source == source && $0.member.id == id } }
    var size: Int { entries.count }
    func members() -> [GroupMember] { entries.filter { $0.state == .pending }.map(\.member) }
    func prompt() -> String? { entries.count >= 2 ? groupPrompt(entries.map(\.member), rules: parallel) : nil }
    /// The user spoke or typed: the group takes no more members.
    func seal() { if !entries.isEmpty { sealed = true; emit() } }
    /// Decided somewhere else (its own card, another device, expiry).
    func settle(_ source: GroupSource, _ id: String, status: String) {
        guard let at = entries.firstIndex(where: { $0.member.source == source && $0.member.id == id }), entries[at].state == .pending, status != "pending" else { return }
        entries[at].state = status == "cancelled" || status == "rejected" ? .rejected : .done; emit()
    }
    func clear() { entries = []; sealed = false; id += 1; emit() }

    private func decide(_ keys: [String], approve: Bool, via: String) async {
        let lane = Lane(keys: keys, approve: approve, via: via, group: self), workers = min(max(1, parallel.clientCalls), keys.count)
        let running = (0..<workers).map { _ in Task { @MainActor in await lane.worker() } }
        for task in running { await task.value }
    }
    /// The members still to decide, shared by at most `clientCalls` workers.
    @MainActor private final class Lane {
        private var next = 0
        private let keys: [String], approve: Bool, via: String
        private unowned let group: ApprovalGroup
        init(keys: [String], approve: Bool, via: String, group: ApprovalGroup) { self.keys = keys; self.approve = approve; self.via = via; self.group = group }
        func worker() async { while next < keys.count { let key = keys[next]; next += 1; await group.decideOne(key, approve: approve, via: via) } }
    }
    private func decideOne(_ key: String, approve: Bool, via: String) async {
        guard let entry = entries.first(where: { $0.member.key == key }), entry.state == .pending, let handler = actions[entry.member.source] else { return }
        var state = approve ? MemberState.approved : .rejected, message: String?
        do { if approve { try await handler.approve(entry.member, via) } else { try await handler.reject(entry.member) } }
        catch { state = .failed; message = error.localizedDescription.isEmpty ? "This change could not be decided." : error.localizedDescription } // fails alone
        if let at = entries.firstIndex(where: { $0.member.key == key }) { entries[at].state = state; entries[at].error = message }
        emit()
    }
    /// Approve all on the card: every pending member a tap can approve.
    func approveAll() async { await decide(entries.filter { $0.state == .pending && $0.member.tap }.map(\.member.key), approve: true, via: "card") }
    func rejectAll() async { await decide(entries.filter { $0.state == .pending }.map(\.member.key), approve: false, via: "card") }
    /// The user's own words (speech transcript or typed message, never model output). A yes or no decides the voice members;
    /// anything else decides nothing. Either way the group is sealed. Returns "yes", "no" or nil.
    @discardableResult func hear(_ text: String, via: String, now: Date = Date()) async -> String? {
        let voice = entries.filter { $0.state == .pending && $0.member.voice && !(($0.member.expiresAt ?? 0) > 0 && ($0.member.expiresAt ?? 0) * 1000 < now.timeIntervalSince1970 * 1000) }.map(\.member.key)
        seal()
        guard !voice.isEmpty else { return nil }
        let decision = rules().decide(text)
        if let decision { await decide(voice, approve: decision == "yes", via: via) }
        return decision
    }

    /// Two or more reviews prepared in this turn: the last one carries the group's question, the others say to ask it once (spec §4.5).
    /// The question is built on this device from the reviews; the model can't approve anything. `items` are the batch's fresh results in request order.
    func annotate(_ items: inout [(name: String, output: [String: Any])]) {
        guard let prompt = prompt() else { return }
        let sources: [String: GroupSource] = ["notion": .notion, "github": .github, "google_workspace": .google]
        let members = items.indices.filter { index in
            guard let source = sources[items[index].name] else { return false }
            let output = items[index].output
            let id = output["taskId"] as? String ?? (output["action"] as? [String: Any])?["id"] as? String
            return id.map { has(source, $0) } ?? false
        }
        for (position, index) in members.enumerated() {
            if position == members.count - 1 { items[index].output["groupPrompt"] = prompt; items[index].output["groupSize"] = size; items[index].output["message"] = parallel.groupMessage }
            else { items[index].output["groupSize"] = size; items[index].output["message"] = "Part of a group of changes. Ask the groupPrompt once; it comes with the last change." }
            items[index].output.removeValue(forKey: "approvalPrompt")
        }
    }
}
