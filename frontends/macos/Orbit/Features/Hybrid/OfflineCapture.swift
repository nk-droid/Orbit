import FirebaseAILogic
import Foundation
import SwiftUI

/// Offline reminder capture (hybrid-inference slice 3): while Orbit can't connect, a typed reminder request is read by
/// Apple's on-device model only. The result is a draft the user saves; nothing is sent anywhere.
@MainActor enum OfflineCapture {
    static func draft(_ text: String, now: Date = Date(), zone: TimeZone = .autoupdatingCurrent) async throws -> [String: Any]? {
        let clock = DeviceTime.clock(now: now, zone: zone)
        let prompt = "Current local time: \(clock["localNow"] ?? "") (\(clock["weekday"] ?? ""), \(zone.identifier)).\nThe user typed: \(text)"
        let schema = Schema.object(properties: ["isReminder": .boolean(), "title": .string(), "delayMinutes": .double(), "dueLocal": .string()], optionalProperties: ["title", "delayMinutes", "dueLocal"])
        let result = try await HybridTask.run("offline_reminder", prompt: prompt, schema: schema, validate: { ($0 as? [String: Any])?["isReminder"] is Bool })
        guard result.source == "on_device", let value = result.value as? [String: Any] else { throw HybridTaskModel.failure("This needs Apple’s on-device model.") }
        return try OfflineCaptureModel.draft(from: value, text: text, now: now, zone: zone)
    }
}

/// A reminder read offline by Apple's model. Save queues it in the outbox; it syncs when Orbit reconnects.
struct ReminderDraftCardView: View {
    let card: OrbitTaskCard
    @ObservedObject var store: TaskCardStore
    @ObservedObject var reminders: ReminderStore
    @StateObject private var form = ReminderDraftForm()
    var body: some View {
        let draft = card.data ?? [:]
        VStack(alignment: .leading, spacing: 8) {
            if card.status == "discarded" { Text("Discarded. Nothing was saved.").font(OrbitTypography.body(12)) }
            else if card.status == "saved" {
                let pending = reminders.queue.contains { $0.id == card.reminderIds.first }
                Text(pending ? "Saved on this \(Platform.deviceNoun). It will sync when Orbit reconnects." : "Saved and synced.").font(OrbitTypography.body(12))
            } else {
                Text("Orbit can’t connect, so this \(Platform.deviceNoun)’s own model read your request. Check it before saving.").font(OrbitTypography.body(12))
                TextField("Remind me to", text: Binding(get: { form.title ?? draft["title"] as? String ?? "" }, set: { form.title = String($0.prefix(80)) }))
                HStack(spacing: 6) { Text(DeviceTime.parse(draft["dueAt"] as? String ?? "").map { $0.formatted(date: .abbreviated, time: .shortened) } ?? "").font(OrbitTypography.body(12)).fontWeight(.medium); HybridSourceBadge(source: "on_device") }
                HStack {
                    OrbitButton("Save") { form.save(card: card, draft: draft, store: store, reminders: reminders) }.disabled(form.busy || (form.title ?? draft["title"] as? String ?? "").trimmingCharacters(in: .whitespaces).isEmpty)
                    OrbitButton("Discard") { store.settleReminderDraft(card.id, status: "discarded") }.disabled(form.busy)
                }.controlSize(.small)
                if !form.error.isEmpty { Text(form.error).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            }
        }
    }
}
@MainActor final class ReminderDraftForm: ObservableObject {
    @Published var title: String?
    @Published var busy = false
    @Published var error = ""
    func save(card: OrbitTaskCard, draft: [String: Any], store: TaskCardStore, reminders: ReminderStore) {
        busy = true; error = ""
        var args: [String: Any] = ["action": "create", "title": (title ?? draft["title"] as? String ?? "").trimmingCharacters(in: .whitespaces)]
        if let delay = draft["delayMinutes"] { args["delayMinutes"] = delay } else if let local = draft["dueLocal"] { args["dueLocal"] = local }
        Task {
            defer { busy = false }
            let result = await reminders.tool(args)
            if result["status"] as? String == "error" { error = result["error"] as? String ?? "The reminder wasn’t saved."; return }
            store.settleReminderDraft(card.id, status: "saved", reminderId: (result["reminder"] as? [String: Any])?["id"] as? String)
        }
    }
}
