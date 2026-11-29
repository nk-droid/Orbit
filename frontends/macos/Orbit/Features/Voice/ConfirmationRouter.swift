import SwiftUI
/// Card commands the visible cards offer right now (docs/features/confirmations.md): Summarize, Shorter, Friendlier, Continue and Start fresh.
/// A card registers an action while its button is available and withdraws it when the button goes away or the card leaves the stage, so a
/// spoken or typed command runs only when exactly one visible card offers it, through the same code as the button.
@MainActor final class CardCommandRegistry {
    static let shared = CardCommandRegistry()
    private var offers: [String: [String: () -> Void]] = [:]
    func offer(_ command: String, owner: String, _ action: @escaping () -> Void) { offers[command, default: [:]][owner] = action }
    func withdraw(owner: String) { for command in offers.keys { offers[command]?[owner] = nil } }
    func count(_ command: String) -> Int { offers[command]?.count ?? 0 }
    /// Runs the command's only offer. Returns false (and does nothing) when no card or several cards offer it.
    @discardableResult func run(_ command: String) -> Bool {
        guard let only = offers[command], only.count == 1, let action = only.values.first else { return false }
        action(); return true
    }
}
/// "Say yes or no, or use the buttons." under a review that can be answered by voice or typing.
struct VoiceHint: View {
    var text = ConfirmationRules.voiceHint
    var body: some View { Text(text).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
}
@MainActor final class CardOfferToken: ObservableObject { let id = UUID().uuidString }
private struct CardCommandOffer: ViewModifier {
    let commands: [String]
    let enabled: Bool
    let action: (String) -> Void
    @StateObject private var token = CardOfferToken()
    func body(content: Content) -> some View {
        content.onAppear { sync() }.onChange(of: enabled) { sync() }.onDisappear { CardCommandRegistry.shared.withdraw(owner: token.id) }
    }
    private func sync() {
        CardCommandRegistry.shared.withdraw(owner: token.id)
        guard enabled else { return }
        for command in commands { CardCommandRegistry.shared.offer(command, owner: token.id) { action(command) } }
    }
}
extension View {
    /// This view offers `commands` to a spoken or typed card command while `enabled`; `action` receives the command that was said.
    func offersCardCommands(_ commands: [String], enabled: Bool = true, _ action: @escaping (String) -> Void) -> some View { modifier(CardCommandOffer(commands: commands, enabled: enabled, action: action)) }
}
/// What the user's own words do beyond answering an approval question: the status line for an answer that decided nothing, card commands, and
/// the buttons, toggles and settings they name ("Snooze 10 min", "turn off learning", "delete all memories").
/// Typed messages and speech transcripts only; the message still goes to the model, which only acknowledges.
@MainActor final class ConfirmationRouter {
    private let group: ApprovalGroup
    private weak var cards: TaskCardStore?
    private weak var voice: VoiceSession?
    private let registry: CardCommandRegistry
    private let controls: VoiceControlRegistry
    private let session: VoiceControlSession
    init(group: ApprovalGroup, cards: TaskCardStore, voice: VoiceSession, registry: CardCommandRegistry = .shared, controls: VoiceControlRegistry = .shared, session: VoiceControlSession = VoiceControlSession()) {
        self.group = group; self.cards = cards; self.voice = voice; self.registry = registry; self.controls = controls; self.session = session
    }
    /// Returns what the words decided ("yes", "no", …), or nil.
    @discardableResult func heard(_ text: String, via: String) async -> String? {
        voice?.setNote(nil)
        // The answer to a destructive control's question (Delete all memories, Sign out) belongs to that question, not to a pending review.
        if session.asking { runControls(text); return nil }
        let decision = await group.hear(text, via: via)
        if let line = group.reply(for: decision) { voice?.setNote(line) }
        if let command = VoiceApproval.cardCommand(text) {
            switch command {
            case "approveAll": if singlePendingChangesCard() { await group.approveAll(via: via) }; return decision
            case "rejectAll": if singlePendingChangesCard() { await group.rejectAll(via: via) }; return decision
            case "undo": if let cards, cards.notice.undoCount > 0 { cards.undo() }; return decision
            default: if registry.run(command) { return decision } // card commands win; with none or several offers the words may still name a control
            }
        }
        if decision == nil { runControls(text) }
        return decision
    }
    private func runControls(_ text: String) {
        if let line = session.hear(text, controls: controls.controls(), run: { [controls] control, action in controls.run(control, action) }) { voice?.setNote(line) }
    }
    /// Approve all and Reject all exist on exactly one visible Pending changes card that still waits for the user.
    private func singlePendingChangesCard() -> Bool { (cards?.visible ?? []).filter { $0.kind == "pending_changes" && $0.status == "pending" }.count == 1 }
}
