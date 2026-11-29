import Combine
import SwiftUI

@MainActor private final class GoogleCardState: ObservableObject {
    @Published var services: Set<String> = Set(googleServiceLabels.keys)
    @Published var labels: [String: String] = [:]
    @Published var values: [String: String] = [:]
    @Published var flags: [String: Bool] = [:]
}
struct GoogleAccountsCardView: View {
    @ObservedObject var store: WorkspaceStore
    let stopVoice: () -> Void
    @StateObject private var form = GoogleCardState()
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(store.status["message"] as? String ?? "Loading Google connection status…").font(OrbitTypography.body(13))
            if let notice = store.status["disclosure"] as? [String: Any], notice["accepted"] as? Bool != true {
                VStack(alignment: .leading, spacing: 8) {
                    Text(notice["title"] as? String ?? "About Google content").font(OrbitTypography.body(13)).fontWeight(.medium)
                    Text(notice["text"] as? String ?? "").font(OrbitTypography.body(12))
                    OrbitButton(notice["accept"] as? String ?? "I understand") { store.acceptDisclosure() }.orbitPrimary().controlSize(.small).disabled(store.busy)
                }.orbitInset(tone: OrbitGlassDesign.color("accent"))
            }
            Text("Connect Google accounts independently of your Orbit sign-in. Choose an account before a task.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted"))
            VStack(alignment: .leading, spacing: 12) {
            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], alignment: .leading, spacing: 10) {
                ForEach(googleServiceLabels.keys.sorted(), id: \.self) { id in
                    OrbitToggle(googleServiceLabels[id] ?? id, isOn: Binding(get: { form.services.contains(id) }, set: { if $0 { form.services.insert(id) } else { form.services.remove(id) } }))
                }
            }
            OrbitFlow {
                OrbitButton("Add Google account") { store.connect(Array(form.services)) }.orbitPrimary().disabled(!store.configured || form.services.isEmpty || store.busy || (store.status["disclosure"] as? [String: Any])?["accepted"] as? Bool == false)
            }.controlSize(.small)
            }.orbitInset()
            ForEach(store.connections.compactMap { $0["id"] as? String }, id: \.self) { id in
                if let row = store.connections.first(where: { $0["id"] as? String == id }) { account(row, id) }
            }
            if let url = store.authorizationURL {
                OrbitButton("Continue with Google ↗") { stopVoice(); Platform.open(url) }.orbitPrimary()
                Text("Return here after consent and refresh. This link expires in ten minutes.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            }
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
        }
        // Status refreshes when the card appears (and when the app returns to the foreground); there is no Refresh button.
        .task { await store.refresh(show: false) }
    }
    private func account(_ row: [String: Any], _ id: String) -> some View {
        VStack(alignment: .leading, spacing: 11) {
            Toggle(isOn: Binding(get: { store.selected == id }, set: { if $0 { store.selected = id } })) { Text(row["label"] as? String ?? "Google account").font(OrbitTypography.title(14)) }
            Text(row["email"] as? String ?? "").font(OrbitTypography.body(12)).textSelection(.enabled)
            Text((row["services"] as? [String] ?? []).map { googleServiceLabels[$0] ?? $0 }.joined(separator: " · ")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            DisclosureGroup("Manage") {
                VStack(alignment: .leading, spacing: 11) {
                    HStack {
                        TextField("Account label", text: Binding(get: { form.labels[id] ?? row["label"] as? String ?? "" }, set: { form.labels[id] = String($0.prefix(80)) }))
                        OrbitButton("Save label") { store.rename(id, label: form.labels[id] ?? row["label"] as? String ?? "") }.disabled(store.busy)
                    }.controlSize(.small)
                    OrbitFlow {
                        OrbitButton("Reconnect") { store.connect(Array(form.services), id: id) }.disabled(store.busy || form.services.isEmpty)
                        Spacer(minLength: 0)
                        OrbitButton("Disconnect") { store.disconnect(id) }.orbitDestructive().disabled(store.busy)
                    }.controlSize(.small)
                }.padding(.top, 8)
            }.font(OrbitTypography.body(12))
        }.orbitInset(tone: store.selected == id ? OrbitGlassDesign.color("accent") : nil)
    }
}
struct WorkspaceActionCardView: View {
    let row: [String: Any]
    @ObservedObject var store: WorkspaceStore
    let stopVoice: () -> Void
    @StateObject private var form = GoogleCardState()
    private var status: String { row["status"] as? String ?? "unknown" }
    private var confirmation: [String: Any]? { row["confirmation"] as? [String: Any] }
    var body: some View {
        if row["readOnly"] as? Bool != true, status != "confirmation_required", row["service"] as? String == "gmail", (row["preview"] as? [String: Any])?["emailPreview"] != nil { EmailReviewView(row: row, store: store) }
        else if row["readOnly"] as? Bool != true, status != "confirmation_required", row["service"] as? String == "chat", (row["preview"] as? [String: Any])?["chatPreview"] != nil { ChatReviewView(row: row, store: store) }
        else { generic }
    }
    private var failure: String {
        let result = row["result"] as? [String: Any]
        let text = (result?["message"] as? String) ?? ((result?["content"] as? [[String: Any]])?.first?["text"] as? String) ?? ""
        return text.isEmpty ? "Google refused this change. Nothing was changed." : text
    }
    private var generic: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("\(googleServiceLabels[row["service"] as? String ?? ""] ?? "Google") · \(row["label"] as? String ?? "") · \(row["account"] as? String ?? "")").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")).textSelection(.enabled)
            Text(GoogleModel.view(of: row).map(GoogleModel.viewTitle) ?? row["tool"] as? String ?? "Google task").font(OrbitTypography.body(13)).fontWeight(.medium)
            Text(status.replacingOccurrences(of: "_", with: " ").capitalized).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted"))
            if status == "pending" {
                Text("Review this exact change. It runs only after you approve here.").font(OrbitTypography.body(12))
                VoiceHint()
                if let expiry = row["expiresAt"] as? Double { Text("Review expires \(Date(timeIntervalSince1970: expiry).formatted(date: .omitted, time: .shortened))").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            }
            if status == "failed" { Text(failure).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
            if status == "unknown" { Text("The outcome is unknown. Check Google before requesting another change.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            if let view = GoogleModel.view(of: row) { GoogleReadView(view: view) }
            // The raw change and the raw Google response share one collapsed disclosure; the approve controls stay visible.
            let hasResult = GoogleModel.view(of: row) == nil && row["result"] != nil && !(row["result"] is NSNull)
            if row["readOnly"] as? Bool != true || hasResult {
                DisclosureGroup("Details") {
                    VStack(alignment: .leading, spacing: 8) {
                        if row["readOnly"] as? Bool != true {
                            Text("Change to review").font(OrbitTypography.body(12)).fontWeight(.medium)
                            if let preview = row["preview"] as? [String: Any], !preview.isEmpty { dataBlock(preview) }
                            dataBlock(row["arguments"] ?? [:])
                        }
                        if hasResult, let result = row["result"] { Text("Google response").font(OrbitTypography.body(12)).fontWeight(.medium); dataBlock(result) }
                    }.padding(.top, 8)
                }.font(OrbitTypography.body(12))
            }
            if status == "pending" {
                OrbitFlow { OrbitButton("Approve change") { store.action(row, "approve") }.orbitPrimary(); OrbitButton("Cancel") { store.action(row, "cancel") } }.controlSize(.small).disabled(store.busy)
            }
            if status == "confirmation_required", let confirmation { confirmationView(confirmation) }
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
            Text("Content from Google is shown as data. Dismissing this card does not cancel the task.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        }
    }
    private func dataBlock(_ value: Any) -> some View {
        ScrollView { JSONCodeView(text: workspaceJSON(value)) }.frame(maxHeight: 220)
    }
    @ViewBuilder private func confirmationView(_ value: [String: Any]) -> some View {
        let schema = value["requestedSchema"] as? [String: Any] ?? [:]
        let fields = schema["properties"] as? [String: [String: Any]] ?? [:]
        VStack(alignment: .leading, spacing: 12) {
            Text("Google needs confirmation").font(OrbitTypography.body(13)).fontWeight(.medium)
            Text(value["message"] as? String ?? "").font(OrbitTypography.body(12)).textSelection(.enabled)
            if Confirm.google(row).voice { VoiceHint() }
            if value["mode"] as? String == "url" {
                if let raw = value["url"] as? String, let url = safeGoogleURL(raw) { OrbitButton("Open Google confirmation ↗") { stopVoice(); Platform.open(url) } }
                Text("Finish on Google, then continue here.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            } else {
                ForEach(fields.keys.sorted(), id: \.self) { key in
                    if let field = fields[key] { fieldView(key, field) }
                }
            }
            OrbitFlow {
                OrbitButton(value["mode"] as? String == "url" ? "I finished on Google" : "Confirm with Google") {
                    var content: [String: Any] = [:]
                    for (key, field) in fields {
                        let type = field["type"] as? String
                        if type == "boolean" { content[key] = form.flags[key] ?? false }
                        else if let raw = form.values[key], !raw.isEmpty { if type == "integer" { content[key] = Int(raw) } else if type == "number" { content[key] = Double(raw) } else { content[key] = raw } }
                    }
                    store.confirm(row, choice: "accept", content: content)
                }
                OrbitButton("Decline") { store.confirm(row, choice: "decline") }
            }.controlSize(.small).disabled(store.busy)
        }.orbitInset(tone: OrbitGlassDesign.color("accent"))
    }
    @ViewBuilder private func fieldView(_ key: String, _ field: [String: Any]) -> some View {
        let title = field["title"] as? String ?? key
        if field["type"] as? String == "boolean" {
            OrbitToggle(title, isOn: Binding(get: { form.flags[key] ?? false }, set: { form.flags[key] = $0 })).font(OrbitTypography.body(12))
        } else if let choices = field["enum"] as? [String] {
            Picker(title, selection: Binding(get: { form.values[key] ?? "" }, set: { form.values[key] = $0 })) { Text("Choose…").tag(""); ForEach(choices, id: \.self) { Text($0).tag($0) } }.font(OrbitTypography.body(12))
        } else { TextField(title, text: Binding(get: { form.values[key] ?? "" }, set: { form.values[key] = String($0.prefix(4000)) })).font(OrbitTypography.body(12)) }
        if let description = field["description"] as? String { Text(description).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
    }
}
