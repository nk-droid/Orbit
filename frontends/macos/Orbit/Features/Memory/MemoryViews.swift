import Combine
import SwiftUI

/// Local form state (the command-line toolchain here can't expand @State, so views keep it in an ObservableObject).
@MainActor final class MemoryFormState: ObservableObject {
    @Published var busy = false
    @Published var error = ""
    @Published var undone: Set<String> = []
    @Published var query = ""
    @Published var adding = ""
    @Published var editing: (id: String, text: String)?
    @Published var confirm = ""
    @Published var title: (text: String, source: String)?
    /// A short title for the continue card from the conversation's last turns. On failure the card keeps its default text.
    func loadTitle(_ conversationId: String, store: MemoryStore) async {
        let turns = await store.peek(conversationId)
        guard !turns.isEmpty, let model = try? HybridTaskModel.bundled() else { return }
        let text = turns.map { "\($0["role"] as? String == "user" ? "User" : "Orbit"): \($0["text"] as? String ?? "")" }.joined(separator: "\n")
        if let result = try? await HybridTask.run("continue_title", prompt: model.framed(text)), let value = result.value as? String { title = (value, result.source) }
    }
    func run(_ work: @escaping @MainActor () async throws -> Void) {
        busy = true; error = ""
        Task { @MainActor in
            do { try await work() } catch { self.error = error.orbitMessage }
            self.busy = false
        }
    }
}
private func caption(_ text: String) -> some View { Text(text).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")).fixedSize(horizontal: false, vertical: true) }

/// The body of a memory card: offer, continue, saved, suggestion, learned or forgotten. Buttons call the store; the model has no path to them.
struct MemoryCardView: View {
    let data: [String: Any]
    @ObservedObject var store: MemoryStore
    var onContinue: (Bool) -> Void
    var onReview: () -> Void
    @StateObject private var form = MemoryFormState()
    var body: some View {
        let key = data["key"] as? String ?? "", memory = data["memory"] as? [String: Any]
        VStack(alignment: .leading, spacing: 8) {
            if let resolved = data["resolved"] as? String { Text(resolved).font(OrbitTypography.body(12)) }
            else if key == "offer" {
                Text("Orbit can remember your conversations for 24 hours so you can carry on from another device, keep facts you ask it to, and learn lasting facts about you from what you say.").font(OrbitTypography.body(12))
                caption("Stored encrypted on Orbit’s server and sent to Gemini through Firebase AI Logic at the start of each conversation. See, edit and delete everything in Settings → Memory.")
                OrbitFlow { OrbitButton("Turn on memory") { form.run { try await store.configure(enabled: true, offered: true) } }; OrbitButton("Not now") { form.run { try await store.configure(offered: true) } } }.controlSize(.small).disabled(form.busy)
            } else if key == "continue" {
                let conversation = data["conversation"] as? [String: Any]
                Text(conversation.map { MemoryModel.continuedLine($0).replacingOccurrences(of: "Continued from", with: "Carry on the conversation from") + "?" } ?? "Carry on your last conversation?").font(OrbitTypography.body(12))
                if let title = form.title { HStack(spacing: 6) { caption("“\(title.text)”"); HybridSourceBadge(source: title.source) } }
                HStack { OrbitButton("Continue") { onContinue(true) }; OrbitButton("Start fresh") { onContinue(false) } }.controlSize(.small)
                    .offersCardCommands(["continue", "startFresh"], enabled: !form.busy) { command in onContinue(command == "continue") }
                    .task(id: conversation?["id"] as? String) { if let id = conversation?["id"] as? String { await form.loadTitle(id, store: store) } }
            } else if key.hasPrefix("suggestion:"), let memory, let id = memory["id"] as? String {
                Text("“\(memory["text"] as? String ?? "")”").font(OrbitTypography.body(12)); caption("Nothing is saved unless you tap Save or say yes."); VoiceHint()
                OrbitFlow { OrbitButton("Save") { form.run { try await store.confirm(id) } }; OrbitButton("Not now") { form.run { try await store.dismiss(id) } } }.controlSize(.small).disabled(form.busy)
            } else if key.hasPrefix("saved:") || key.hasPrefix("forgot:"), let memory, let id = memory["id"] as? String {
                Text("“\(memory["text"] as? String ?? "")”").font(OrbitTypography.body(12)); caption(key.hasPrefix("saved:") ? "Saved to memory on all your devices." : "Removed from memory on all your devices.")
                OrbitButton("Undo") { form.run { try await store.undo(id, card: key) } }.controlSize(.small).disabled(form.busy)
            } else if key == "learned" {
                ForEach(Array((data["items"] as? [[String: Any]] ?? []).enumerated()), id: \.offset) { _, item in
                    let id = item["id"] as? String ?? ""
                    HStack {
                        Text(item["text"] as? String ?? "").font(OrbitTypography.body(12)).strikethrough(form.undone.contains(id))
                        Spacer()
                        if !form.undone.contains(id) { OrbitButton("Undo") { form.run { try await store.undo(id); form.undone.insert(id) } }.controlSize(.small).disabled(form.busy) }
                    }
                }
                caption("Learned from what you said. Health, money, beliefs, credentials and exact addresses are never learned.")
                OrbitButton("Review", action: onReview).controlSize(.small)
            }
            if !form.error.isEmpty { Text(form.error).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("alert")) }
        }
    }
}

/// Settings → Memory: the two switches, everything remembered, and deletion.
struct MemorySettingsView: View {
    @ObservedObject var store: MemoryStore
    @StateObject private var form = MemoryFormState()
    var body: some View {
        if !store.loaded { Text("Loading memory settings…") }
        else if !store.available { caption("Memory isn’t set up on this Orbit server yet. It needs an encryption key (ORBIT_DATA_KEY).") }
        else {
            OrbitToggle("Remember conversations and facts across my devices", isOn: Binding(get: { store.enabled }, set: { on in form.run { try await store.configure(enabled: on, offered: true); if on { try await store.refresh() } } }))
            if store.enabled { OrbitToggle("Learn from conversations", isOn: Binding(get: { store.learn }, set: { on in form.run { try await store.configure(learn: on) } })) }
            caption("Conversations are kept 24 hours so you can continue on another device; facts stay until you delete them. Stored encrypted on Orbit’s server and sent to Gemini through Firebase AI Logic at the start of each conversation. With learning on, what you said is read once more afterwards to find lasting facts: on this \(Platform.deviceNoun) when Apple’s model can, otherwise by Gemini in the cloud. Health, money, beliefs, credentials and exact addresses are never learned automatically.")
            if !store.enabled { caption("Memory is off. Anything already saved stays until you delete it.") }
            if store.enabled {
                HStack {
                    TextField("Search memories", text: $form.query).onSubmit { form.run { try await store.refresh(query: form.query) } }
                    Picker("Show", selection: Binding(get: { store.filter }, set: { value in store.filter = value; form.run { try await store.refresh(query: form.query) } })) { Text("All").tag(""); Text("Learned").tag("learned"); Text("Suggestions").tag("suggested") }.labelsHidden().frame(width: 130)
                }
                if store.items.isEmpty { caption("Nothing remembered yet.") }
                ForEach(Array(store.items.enumerated()), id: \.offset) { _, item in row(item) }
                HStack { TextField("Add something to remember", text: $form.adding); OrbitButton("Add") { let text = form.adding.trimmingCharacters(in: .whitespaces); guard !text.isEmpty else { return }; form.run { try await store.add(String(text.prefix(300))); form.adding = "" } } }
            }
            OrbitFlow {
                if form.confirm == "memories" { OrbitButton("Delete all memories") { form.run { try await store.removeAll(); form.confirm = "" } }.orbitDestructive(); OrbitButton("Keep them") { form.confirm = "" } }
                else if form.confirm == "conversations" { OrbitButton("Delete conversation history") { form.run { try await store.forgetAllConversations(); form.confirm = "" } }.orbitDestructive(); OrbitButton("Keep it") { form.confirm = "" } }
                else {
                    Menu("Delete…") {
                        Button("Delete all memories…") { form.confirm = "memories" }
                        Button("Delete conversation history…") { form.confirm = "conversations" }
                    }.fixedSize()
                }
            }.controlSize(.small)
            if !form.error.isEmpty { Text(form.error).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("alert")) }
        }
    }
    @ViewBuilder private func row(_ item: [String: Any]) -> some View {
        let id = item["id"] as? String ?? "", suggested = item["status"] as? String == "suggested", pinned = item["pinned"] as? Bool == true
        let source = item["source"] as? [String: Any]
        VStack(alignment: .leading, spacing: 3) {
            if form.editing?.id == id {
                HStack {
                    TextField("Memory", text: Binding(get: { form.editing?.text ?? "" }, set: { form.editing = (id, String($0.prefix(300))) }))
                    OrbitButton("Save") { let text = form.editing?.text ?? ""; form.run { try await store.edit(id, text: text); form.editing = nil } }; OrbitButton("Cancel") { form.editing = nil }
                }
            } else { Text((pinned ? "📌 " : "") + (item["text"] as? String ?? "")).font(OrbitTypography.body(12)) }
            caption((suggested ? "Suggested · not saved yet" : item["label"] as? String ?? "") + (source?["by"] as? String == "learned" ? ((source?["inference"] as? String).map { " " + ((try? HybridTaskModel.bundled())?.label($0) ?? $0).lowercased() } ?? "") : "") + ((source?["deviceName"] as? String).map { " · from \($0)" } ?? "") + " · " + String((item["createdAt"] as? String ?? "").prefix(10)))
            OrbitFlow {
                if suggested { OrbitButton("Save") { form.run { try await store.confirm(id) } }; OrbitButton("Not now") { form.run { try await store.dismiss(id) } } }
                else { OrbitButton("Edit") { form.editing = (id, item["text"] as? String ?? "") }; OrbitButton(pinned ? "Unpin" : "Pin") { form.run { try await store.edit(id, pinned: !pinned) } }; OrbitButton("Delete") { form.run { try await store.remove(id) } }.orbitDestructive() }
            }.controlSize(.small)
        }
    }
}
