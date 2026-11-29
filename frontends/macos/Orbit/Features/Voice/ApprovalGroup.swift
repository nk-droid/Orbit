import Combine
import Foundation

/// Approval groups (spec: .kiro/specs/parallel-tools §4.5); mirrors frontends/web/src/lib/approval-group.ts and the `group` vectors in
/// shared/fixtures/voice-approval.json. The reviews the assistant prepares in one model turn, from any integration, form a group of at
/// most `group.max`. The user's next own words seal it: no more reviews join, and a later review starts a new group. A sealed or open
/// group can still be answered: a short yes or no (shared voiceApproval rule) decides only the members whose integration accepts a
/// spoken answer; Approve all and Reject all on the Pending changes card decide the members a tap can approve. The model never decides anything.
/// Spoken and typed confirmations (docs/features/confirmations.md): every kind of review can join, a change that needs its name typed
/// (`confirmText`) takes only the typed name, and a change with its own question (`ownQuestion`, a Gmail send) takes a yes or no only when it is alone.
enum GroupSource: String, Sendable { case notion, github, google, browser, tasks, workflow, memory, screen, settings }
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
    /// Only a typed message equal to this (ignoring case and surrounding spaces) approves; a spoken or other yes gets `typed_needed`. A no rejects.
    var confirmText: String?
    /// The review has its own question (a Gmail send): a yes or no decides it only when it is the only member of its group.
    var ownQuestion = false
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
    /// Receives how the user said no (`card`, `voice` or `typed`).
    var reject: @MainActor (GroupMember, String) async throws -> Void
}

/// The question the assistant asks once for a group of two or more (exact text pinned by the shared vectors).
func groupPrompt(_ members: [GroupMember], rules: ParallelRules = .shared, labels: ConfirmationRules = .shared) -> String {
    let items = members.map { member -> String in
        var summary = member.summary.trimmingCharacters(in: .whitespacesAndNewlines)
        if summary.hasSuffix(".") { summary.removeLast() }
        return summary + (member.targets.first.map { $0.isEmpty ? "" : " “\($0)”" } ?? "")
    }
    // The yes or no covers members that take a spoken answer in the group; a name to type and an own question are told apart.
    let voice = members.filter { $0.voice && $0.confirmText == nil && !$0.ownQuestion }, typed = members.filter { $0.confirmText != nil }
    let card = members.count - voice.count - typed.count
    var text = "\(members.count) changes are ready: \(items.joined(separator: "; "))."
    if !voice.isEmpty {
        let which: String
        if voice.count == members.count { which = members.count == 2 ? "both" : "all \(members.count)" }
        else {
            var names: [String] = []
            for member in voice { let label = labels.sourceLabel(member.source.rawValue); if !names.contains(label) { names.append(label) } }
            which = "the \(voice.count == 1 ? "" : "\(voice.count) ")\(names.joined(separator: " and ")) change\(voice.count == 1 ? "" : "s")"
        }
        text += " Should I go ahead with \(which)? Say yes or no."
    }
    if !typed.isEmpty { text += typed.count == 1 ? " One needs its name typed in the message box." : " \(typed.count) need their names typed in the message box." }
    if card > 0 { text += card == 1 ? " One needs a tap on its card." : " \(card) need a tap on their cards." }
    return text
}
/// What Orbit is told after the user answered a review. `speak`: Orbit says it aloud; otherwise it is only told.
struct OutcomeNote: Sendable { var text: String; var speak: Bool }
/// What happened to a review after the user answered (docs/features/confirmations.md); mirrors frontends/web/src/lib/outcomes.ts. The model only
/// ever prepares a change, so without this it never learns of a tap on Approve or Reject and keeps asking about changes the user already decided.
/// One note per review, only for reviews asked about on this device, only when the outcome is final. Notes carry no approval and can't cause one.
@MainActor final class Outcomes {
    private let rules: ConfirmationRules
    private var waiting: Set<String> = []
    /// Set by the voice session.
    var onNote: (@MainActor (OutcomeNote) -> Void)?
    private static let final = ["succeeded": "done", "sent": "done", "failed": "failed", "cancelled": "no", "rejected": "no", "undone": "no", "expired": "expired", "unknown": "unknown"]
    init(_ rules: ConfirmationRules) { self.rules = rules }
    /// Another account: nothing asked about before reaches it.
    func clear() { waiting = [] }
    func track(_ source: GroupSource, _ id: String) { waiting.insert("\(source.rawValue):\(id)") }
    func asked(_ source: GroupSource, _ id: String) -> Bool { waiting.contains("\(source.rawValue):\(id)") }
    func update(_ source: GroupSource, _ id: String, status: String, summary: String, message: String? = nil) {
        guard let kind = Self.final[status], let template = (rules.config["outcomes"] as? [String: String])?[kind], waiting.remove("\(source.rawValue):\(id)") != nil else { return }
        let text = template.replacingOccurrences(of: "{summary}", with: summary.trimmingCharacters(in: .whitespacesAndNewlines))
            .replacingOccurrences(of: "{message}", with: (message ?? "").trimmingCharacters(in: .whitespacesAndNewlines))
            .replacingOccurrences(of: " {2,}", with: " ", options: .regularExpression).trimmingCharacters(in: .whitespacesAndNewlines)
        onNote?(OutcomeNote(text: String(text.prefix(1200)), speak: kind != "no" && kind != "expired"))
    }
}
@MainActor final class ApprovalGroup: ObservableObject {
    @Published private(set) var entries: [GroupEntry] = []
    /// Reviews of earlier groups that are still pending. A yes or no never decides them; with nothing pending in the current group it gets `clarify`.
    @Published private(set) var older: [GroupEntry] = []
    @Published private(set) var sealed = false
    @Published private(set) var id = 0
    /// Set by the app: one group shared by every integration. Without it a decision for that source fails alone.
    var actions: [GroupSource: MemberActions]
    /// Where the outcomes of its members are told to the model (see `Outcomes`).
    let outcomes: Outcomes
    /// Called after every change, so the Pending changes card can follow the group.
    var onChange: (@MainActor (GroupView) -> Void)?
    private let parallel: ParallelRules
    private let confirm: ConfirmationRules
    private let rules: () -> VoiceApproval
    init(actions: [GroupSource: MemberActions] = [:], parallel: ParallelRules = .shared, confirm: ConfirmationRules = .shared, rules: @escaping () -> VoiceApproval = { (try? NotionModel.bundled().voiceApproval) ?? VoiceApproval([:]) }) {
        self.actions = actions; self.parallel = parallel; self.confirm = confirm; self.rules = rules; outcomes = Outcomes(confirm)
    }
    func view() -> GroupView { GroupView(id: id, entries: entries, sealed: sealed) }
    private func emit() { onChange?(view()) }
    /// A review the assistant just prepared. Returns false when the group is full (it still has its own card).
    @discardableResult func add(_ member: GroupMember) -> Bool {
        if sealed || !entries.contains(where: { $0.state == .pending }) {
            older = (older + entries).filter { $0.state == .pending && $0.member.key != member.key }
            entries = []; sealed = false; id += 1
        }
        older.removeAll { $0.member.key == member.key }
        if let at = entries.firstIndex(where: { $0.member.key == member.key }) {
            if entries[at].state != .pending { entries[at] = GroupEntry(member: member); emit() } // the same review asks again (a Google confirmation)
            return true
        }
        if entries.count >= parallel.groupMax { return false }
        entries.append(GroupEntry(member: member)); emit(); return true
    }
    func has(_ source: GroupSource, _ id: String) -> Bool { entries.contains { $0.member.source == source && $0.member.id == id } }
    var size: Int { entries.count }
    /// Pending members of one integration in this group and in earlier ones, so it can settle those that were decided elsewhere.
    func pendingMembers(_ source: GroupSource) -> [GroupMember] { (entries + older).filter { $0.state == .pending && $0.member.source == source }.map(\.member) }
    func members() -> [GroupMember] { entries.filter { $0.state == .pending }.map(\.member) }
    func prompt() -> String? { entries.count >= 2 ? groupPrompt(entries.map(\.member), rules: parallel, labels: confirm) : nil }
    /// The user spoke or typed: the group takes no more members.
    func seal() { if !entries.isEmpty { sealed = true; emit() } }
    /// Decided somewhere else (its own card, another device, expiry).
    func settle(_ source: GroupSource, _ id: String, status: String) {
        guard status != "pending" else { return }
        func state(_ status: String) -> MemberState { status == "cancelled" || status == "rejected" ? .rejected : .done }
        if let at = entries.firstIndex(where: { $0.member.source == source && $0.member.id == id }), entries[at].state == .pending { entries[at].state = state(status); emit() }
        if let at = older.firstIndex(where: { $0.member.source == source && $0.member.id == id }) { older[at].state = state(status); older.removeAll { $0.state != .pending } }
    }
    func clear() { entries = []; older = []; sealed = false; id += 1; outcomes.clear(); emit() }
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
        do { if approve { try await handler.approve(entry.member, via) } else { try await handler.reject(entry.member, via) } }
        catch { state = .failed; message = error.orbitMessage.isEmpty ? "This change could not be decided." : error.orbitMessage } // fails alone
        if let at = entries.firstIndex(where: { $0.member.key == key }) { entries[at].state = state; entries[at].error = message }
        emit()
    }
    /// Approve all on the card: every pending member a tap can approve.
    /// `via` is `card` for the button, or how the user said the card command ("approve all") when it was spoken or typed.
    func approveAll(via: String = "card") async { await decide(entries.filter { $0.state == .pending && $0.member.tap }.map(\.member.key), approve: true, via: via) }
    func rejectAll(via: String = "card") async { await decide(entries.filter { $0.state == .pending }.map(\.member.key), approve: false, via: via) }
    /// Lowercased letters and digits only, so a spoken "nk droid orbit v2" can be recognised as the name that must be typed.
    private static func compact(_ text: String) -> String { String(text.lowercased().unicodeScalars.filter { ($0.value >= 97 && $0.value <= 122) || ($0.value >= 48 && $0.value <= 57) }.map(Character.init)) }
    private static func sameTyped(_ text: String, _ name: String) -> Bool {
        let typed = text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased(), want = name.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return !want.isEmpty && typed == want
    }
    /// The user's own words (speech transcript or typed message, never model output). The current group's pending members that take an answer
    /// are decided: a yes approves, a no rejects (negation wins), and a member with `confirmText` is approved only by that exact name typed
    /// (a yes or the spoken name gets `typed_needed`). A review with its own question is decided only when it is alone in its group.
    /// Returns "yes" or "no" when something was decided or answered, "typed_needed" (a name must be typed), "clarify" (only reviews of earlier
    /// groups are pending; nothing is decided), "expired" (the only pending members expired), or nil. Either way the group is sealed.
    @discardableResult func hear(_ text: String, via: String, now: Date = Date()) async -> String? {
        let answer = rules().decide(text), nowMs = now.timeIntervalSince1970 * 1000
        let pending = entries.filter { $0.state == .pending }, alone = entries.count == 1
        seal()
        func expired(_ member: GroupMember) -> Bool { let at = member.expiresAt ?? 0; return at > 0 && at * 1000 < nowMs }
        let asked = pending.map(\.member).filter { $0.voice && (!$0.ownQuestion || alone) }, live = asked.filter { !expired($0) }
        let typedMatches = via == "typed" ? live.filter { $0.confirmText.map { Self.sameTyped(text, $0) } ?? false } : []
        if answer == nil && typedMatches.isEmpty {
            // The name said aloud, or typed wrongly, never approves.
            return live.contains { $0.confirmText.map { Self.compact(text) == Self.compact($0) && !Self.compact(text).isEmpty } ?? false } ? "typed_needed" : nil
        }
        let targets: [GroupMember]
        switch answer {
        case "no": targets = live
        case "yes": targets = live.filter { $0.confirmText == nil } + typedMatches
        default: targets = typedMatches
        }
        if !targets.isEmpty {
            await decide(targets.map(\.key), approve: answer != "no", via: via)
            return answer ?? "yes"
        }
        if !asked.isEmpty { return live.isEmpty ? "expired" : "typed_needed" } // only expired reviews, or only reviews that need their name typed
        if pending.isEmpty && older.contains(where: { $0.state == .pending }) { return "clarify" }
        return nil
    }
    /// The status line for what `hear` returned, or nil (confirmations.json `replies`). For `typed_needed` it names the text to type.
    func reply(for decision: String?) -> String? {
        let name = entries.first { $0.state == .pending && $0.member.confirmText != nil }?.member.confirmText
        return confirm.reply(for: decision, text: name)
    }
    /// Two or more reviews prepared in this turn: the last one carries the group's question, the others say to ask it once (spec §4.5).
    /// The question is built on this device from the reviews; the model can't approve anything. `items` are the batch's fresh results in request order.
    func annotate(_ items: inout [(name: String, output: [String: Any])]) {
        guard let prompt = prompt() else { return }
        let sources: [String: GroupSource] = ["notion": .notion, "github": .github, "google_workspace": .google, "browse_web": .browser, "manage_tasks": .tasks, "workflows": .workflow, "memory": .memory, "request_screen_awareness": .screen, "orbit_settings": .settings]
        let members = items.indices.filter { index in
            guard let source = sources[items[index].name] else { return false }
            let output = items[index].output
            let id = output["reviewId"] as? String ?? output["taskId"] as? String ?? (output["action"] as? [String: Any])?["id"] as? String
            return id.map { has(source, $0) } ?? false
        }
        for (position, index) in members.enumerated() {
            if position == members.count - 1 { items[index].output["groupPrompt"] = prompt; items[index].output["groupSize"] = size; items[index].output["message"] = parallel.groupMessage }
            else { items[index].output["groupSize"] = size; items[index].output["message"] = "Part of a group of changes. Ask the groupPrompt once; it comes with the last change." }
            items[index].output.removeValue(forKey: "approvalPrompt")
        }
    }
}
/// Builders for the group members of every kind of review, and the sentences the assistant asks (docs/features/confirmations.md).
/// Pure functions of a backend row, so scripts/check-tool-scheduler.swift can check each kind.
enum Confirm {
    static func summary(_ text: String, _ fallback: String) -> String { text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? fallback : text }
    /// How a decision body carries the way the user said yes or no.
    static func withVia(_ body: [String: Any] = [:], _ via: String) -> [String: Any] { body.merging(["via": via]) { $1 } }
    static func expires(_ row: [String: Any]) -> Double? { (row["expiresAt"] as? NSNumber)?.doubleValue }
    /// The question for a member when the backend gave none: the typed-name prompt, or the single prompt around the summary.
    static func question(_ member: GroupMember, rules: ConfirmationRules = .shared) -> String {
        if let text = member.confirmText { return rules.prompt("typed", ["text": text]) }
        return rules.prompt("single", ["summary": ConfirmationRules.sentence(member.summary)])
    }
    /// Adds the question and the model's instruction to a pending review's tool result: the backend's own prompt, else one built here.
    static func decorate(_ output: inout [String: Any], prompt: String?, fallback: GroupMember, rules: ConfirmationRules = .shared) {
        output["approvalPrompt"] = (prompt?.isEmpty == false ? prompt : nil) ?? question(fallback, rules: rules)
        output["message"] = rules.message
    }
    /// A Google review: writes take a yes or no; a Gmail send has its own question; a confirmation question (elicitation) takes a yes or no only without
    /// fields to fill in or a link to open.
    static func google(_ row: [String: Any]) -> GroupMember {
        let preview = row["preview"] as? [String: Any] ?? [:], confirmation = row["confirmation"] as? [String: Any]
        let tool = row["tool"] as? String ?? "", service = row["service"] as? String ?? ""
        let target = (preview["emailPreview"] as? [String: Any])?["subject"] as? String ?? (preview["chatPreview"] as? [String: Any])?["space"] as? String ?? preview["title"] as? String
        let labels = ["gmail": "Gmail", "chat": "Google Chat", "calendar": "Google Calendar", "docs": "Google Docs", "sheets": "Google Sheets", "drive": "Google Drive"]
        if let confirmation {
            let required = ((confirmation["requestedSchema"] as? [String: Any])?["required"] as? [Any]) ?? [], plain = confirmation["mode"] as? String != "url" && required.isEmpty
            return GroupMember(source: .google, id: row["id"] as? String ?? "", summary: summary(confirmation["message"] as? String ?? "", "Google needs your confirmation."), targets: [], voice: plain, tap: false, expiresAt: expires(row))
        }
        let text = summary(preview["summary"] as? String ?? "", "\(labels[service] ?? "Google") change (\(tool.replacingOccurrences(of: "_", with: " ")))")
        let send = tool == "gmail.send"
        return GroupMember(source: .google, id: row["id"] as? String ?? "", summary: text, targets: target.map { [$0] } ?? [], voice: true, tap: !send, expiresAt: expires(row), ownQuestion: send)
    }
    /// An Orbit browser action awaiting approval (click, type, select, press, a page dialog). `summary` is the card's own description.
    static func browserAction(_ action: [String: Any], summary text: String) -> GroupMember {
        let site = (action["origin"] as? String) ?? (action["url"] as? String) ?? ""
        return GroupMember(source: .browser, id: action["id"] as? String ?? "", summary: summary(text, "Run an action in the Orbit browser."), targets: site.isEmpty ? [] : [site], voice: true, tap: true, expiresAt: expires(action))
    }
    /// A workflow run's batch of browser actions approved as one.
    static func browserBatch(_ batch: [String: Any], actions: [[String: Any]]) -> GroupMember {
        let site = (actions.first?["origin"] as? String) ?? ""
        return GroupMember(source: .browser, id: "batch:" + (batch["id"] as? String ?? ""), summary: "Fill in \(actions.count) field\(actions.count == 1 ? "" : "s") in the Orbit browser.", targets: site.isEmpty ? [] : [site], voice: true, tap: true, expiresAt: expires(batch))
    }
    /// "Let Orbit see the Orbit browser" for the session.
    static func browserScreenshots(_ session: [String: Any]) -> GroupMember {
        GroupMember(source: .browser, id: "screenshots:" + (session["id"] as? String ?? ""), summary: "Let Orbit see the Orbit browser.", targets: [], voice: true, tap: true)
    }
    /// A cross-device task plan waiting for approval.
    static func task(_ task: [String: Any]) -> GroupMember {
        GroupMember(source: .tasks, id: task["id"] as? String ?? "", summary: "Approve the plan.", targets: [task["title"] as? String ?? ""].filter { !$0.isEmpty }, voice: true, tap: true,
                    expiresAt: ((task["approval"] as? [String: Any])?["expiresAt"] as? String).flatMap(isoSeconds))
    }
    private static func isoSeconds(_ text: String) -> Double? { ISO8601DateFormatter().date(from: text)?.timeIntervalSince1970 }
    /// A workflow draft: Save is the approval.
    static func workflowDraft(id: String, name: String) -> GroupMember {
        GroupMember(source: .workflow, id: id, summary: "Save a workflow.", targets: [name].filter { !$0.isEmpty }, voice: true, tap: true)
    }
    /// A memory suggestion: yes saves, no dismisses.
    static func memory(_ memory: [String: Any]) -> GroupMember {
        GroupMember(source: .memory, id: memory["id"] as? String ?? "", summary: "Remember a fact.", targets: [memory["text"] as? String ?? ""].filter { !$0.isEmpty }, voice: true, tap: true)
    }
    /// Screen access for this session. The OS picker still needs a tap.
    static func screen(requestId: String, expiresAt: Date) -> GroupMember {
        GroupMember(source: .screen, id: requestId, summary: "Look at your screen.", targets: [], voice: true, tap: true, expiresAt: expiresAt.timeIntervalSince1970)
    }
}
