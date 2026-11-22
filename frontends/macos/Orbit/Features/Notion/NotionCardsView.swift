import AppKit
import Combine
import SwiftUI

/// Notion cards (spec §9). Labels come from shared/config/notion-intents.json so web, Android and macOS show the same words in the same order.
private let notionModel = try? NotionModel.bundled()
private func L(_ key: String) -> String { notionModel?.label(key) ?? key }
private func notionBadge(_ text: String) -> some View {
    Text(text).font(OrbitTypography.mono(8)).padding(.horizontal, 6).padding(.vertical, 2).background(.primary.opacity(0.07), in: Capsule())
}
/// Open in Notion: only for URLs that pass `safeNotionURL`.
private struct OpenInNotionButton: View {
    let url: Any?
    let stopVoice: () -> Void
    var body: some View {
        if let safe = notionModel?.safeNotionURL(url) {
            Button(L("openInNotion")) { stopVoice(); NSWorkspace.shared.open(safe) }.buttonStyle(.link).controlSize(.small)
        }
    }
}
@MainActor private final class NotionAccountsFormState: ObservableObject {
    @Published var labels: [String: String] = [:]
    @Published var readOnly = false
}
struct NotionAccountsCardView: View {
    @ObservedObject var store: NotionStore
    let stopVoice: () -> Void
    @StateObject private var form = NotionAccountsFormState()
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(store.status["message"] as? String ?? "Loading Notion connection status…").font(OrbitTypography.body(13))
            if let notice = store.disclosure, notice["accepted"] as? Bool != true, store.configured {
                VStack(alignment: .leading, spacing: 8) {
                    Text(notice["title"] as? String ?? "").font(OrbitTypography.body(13)).fontWeight(.medium)
                    Text(notice["text"] as? String ?? "").font(OrbitTypography.body(12))
                    Button(notice["accept"] as? String ?? "I understand") { store.acceptDisclosure() }.controlSize(.small).disabled(store.busy)
                }.padding(12).background(.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 12))
            }
            Text(L("intro")).font(OrbitTypography.body(12)).foregroundStyle(.secondary)
            ForEach(store.connections.compactMap { $0["id"] as? String }, id: \.self) { id in
                if let row = store.connections.first(where: { $0["id"] as? String == id }) { workspace(row, id) }
            }
            Toggle(L("readOnly"), isOn: $form.readOnly).toggleStyle(.checkbox).font(OrbitTypography.body(12))
            HStack {
                Button(L("connect")) { store.connect(readOnly: form.readOnly) }.disabled(!store.configured || store.busy || store.disclosure?["accepted"] as? Bool == false)
                Button(L("refresh")) { Task { await store.refresh(show: true) } }.disabled(store.busy)
            }.controlSize(.small)
            if let url = store.authorizationURL {
                Button(L("continue")) { stopVoice(); NSWorkspace.shared.open(url) }
                Text(L("continueHint")).font(OrbitTypography.body(10)).foregroundStyle(.secondary)
            }
            Text(L("removeHint")).font(OrbitTypography.body(10)).foregroundStyle(.secondary)
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(.red).textSelection(.enabled) }
        }
    }
    private func workspace(_ row: [String: Any], _ id: String) -> some View {
        let connected = row["status"] as? String == "connected"
        let current = form.labels[id] ?? row["label"] as? String ?? ""
        let user = row["userName"] as? String ?? ""
        return VStack(alignment: .leading, spacing: 10) {
            Divider()
            Toggle(isOn: Binding(get: { store.selected == id }, set: { if $0 { store.select(id) } })) { Text(row["label"] as? String ?? "Notion").fontWeight(.medium) }.toggleStyle(.checkbox).disabled(!connected)
            Text((row["workspaceName"] as? String ?? "") + (user.isEmpty ? "" : " · \(user)")).font(OrbitTypography.body(12)).textSelection(.enabled)
            if row["status"] as? String == "reconnect_required" { Text(L("reconnectNote")).font(OrbitTypography.body(12)).foregroundStyle(.red) }
            Toggle(L("readOnly"), isOn: Binding(get: { row["readOnly"] as? Bool == true }, set: { store.setReadOnly(id, $0) })).toggleStyle(.checkbox).font(OrbitTypography.body(12)).disabled(store.busy)
            HStack {
                TextField(L("labelPlaceholder"), text: Binding(get: { current }, set: { form.labels[id] = String($0.prefix(80)) })).textFieldStyle(.roundedBorder)
                Button(L("saveLabel")) { store.rename(id, label: current) }.disabled(store.busy || current.trimmingCharacters(in: .whitespaces).isEmpty)
            }.controlSize(.small)
            HStack {
                Button(L("reconnect")) { store.connect(connectionId: id) }.disabled(store.busy)
                Button(L("check")) { store.checkConnection(id) }.disabled(store.busy || !connected)
                Button(L("disconnect")) { store.disconnect(id) }.disabled(store.busy)
            }.controlSize(.small)
        }
    }
}
struct NotionReviewCardView: View {
    let row: [String: Any]
    @ObservedObject var store: NotionStore
    let stopVoice: () -> Void
    var body: some View {
        let preview = row["preview"] as? [String: Any] ?? [:]
        let status = row["status"] as? String ?? ""
        let tier = row["tier"] as? String ?? ""
        VStack(alignment: .leading, spacing: 10) {
            Text(NotionModel.reviewSource(row)).font(OrbitTypography.mono(9)).foregroundStyle(.secondary)
            HStack(spacing: 6) {
                Text(preview["summary"] as? String ?? "").font(OrbitTypography.body(13)).fontWeight(.semibold)
                notionBadge(notionModel?.tierLabel(tier) ?? tier); notionBadge(notionModel?.statusLabel(status) ?? status)
            }
            ForEach(Array((preview["targets"] as? [[String: Any]] ?? []).enumerated()), id: \.offset) { _, target in
                VStack(alignment: .leading, spacing: 2) {
                    Text(((target["title"] as? String) ?? (target["id"] as? String) ?? "")
                         + (NotionModel.pathText(target["path"]).isEmpty ? "" : " · " + NotionModel.pathText(target["path"]))
                         + " · " + (notionModel?.locationLabel(target["location"] as? String) ?? "")).font(OrbitTypography.body(12))
                    OpenInNotionButton(url: target["url"], stopVoice: stopVoice)
                }
            }
            ForEach(preview["warnings"] as? [String] ?? [], id: \.self) { Text($0).font(OrbitTypography.body(12)).foregroundStyle(.red) }
            if let body = preview["body"] as? String, !body.isEmpty { Text(body).font(OrbitTypography.mono(10)).textSelection(.enabled) }
            if let properties = preview["properties"] as? [String: Any] { Text(workspaceJSON(properties)).font(OrbitTypography.mono(10)).textSelection(.enabled) }
            if let attendees = preview["attendees"] as? [String], !attendees.isEmpty { Text("Attendees: " + attendees.joined(separator: ", ")).font(OrbitTypography.body(12)) }
            if row["intent"] as? String == "trash" { Text(L("restorable")).font(OrbitTypography.body(10)).foregroundStyle(.secondary) }
            if status == "pending" {
                Text(L("pendingNote") + expiry).font(OrbitTypography.body(12))
                if let prompt = row["approvalPrompt"] as? String, !prompt.isEmpty { Text("“\(prompt)”").font(OrbitTypography.body(12)).italic().textSelection(.enabled) }
                Text(L("voiceHint")).font(OrbitTypography.body(10)).foregroundStyle(.secondary)
                HStack {
                    Button(L("approve")) { store.approve(row, via: "card") }.disabled(store.busy)
                    Button(L("reject")) { store.cancel(row) }.disabled(store.busy)
                }.controlSize(.small)
            }
            if status != "pending", let via = row["approvedVia"] as? String, !via.isEmpty { Text(notionModel?.approvedViaLabel(via) ?? via).font(OrbitTypography.body(10)).foregroundStyle(.secondary) }
            if status == "unknown" {
                Text(L("unknownNote")).font(OrbitTypography.body(12)).foregroundStyle(.red)
                Button(L("checkNotion")) { store.check(row) }.controlSize(.small).disabled(store.busy)
            }
            DisclosureGroup(L("exactArguments")) { Text(workspaceJSON(row["arguments"] as? [String: Any] ?? [:])).font(OrbitTypography.mono(10)).textSelection(.enabled) }.font(OrbitTypography.body(12))
            if let result = row["result"], !(result is NSNull) {
                DisclosureGroup(L("result"), isExpanded: .constant(status != "succeeded")) { Text(workspaceJSON(result)).font(OrbitTypography.mono(10)).textSelection(.enabled) }.font(OrbitTypography.body(12))
            }
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(.red).textSelection(.enabled) }
            Text(L("untrusted")).font(OrbitTypography.body(10)).foregroundStyle(.secondary)
        }
    }
    private var expiry: String {
        guard let seconds = (row["expiresAt"] as? NSNumber)?.doubleValue else { return "" }
        return " Review expires " + Date(timeIntervalSince1970: seconds).formatted(date: .omitted, time: .standard) + "."
    }
}
struct NotionListCardView: View {
    let data: [String: Any]
    let stopVoice: () -> Void
    var body: some View {
        let items = data["items"] as? [[String: Any]] ?? []
        VStack(alignment: .leading, spacing: 10) {
            if items.isEmpty { Text(data["text"] as? String ?? "Nothing found.").font(OrbitTypography.body(13)) }
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                VStack(alignment: .leading, spacing: 2) {
                    Text((item["title"] as? String ?? "Untitled") + ((item["section"] as? String).map { " · " + $0 } ?? "") + (NotionModel.pathText(item["path"]).isEmpty ? "" : " · " + NotionModel.pathText(item["path"]))).font(OrbitTypography.body(13)).fontWeight(.medium)
                    if let properties = item["properties"] as? [String: Any], !properties.isEmpty {
                        Text(properties.sorted { $0.key < $1.key }.prefix(4).map { "\($0.key): \($0.value)" }.joined(separator: " · ")).font(OrbitTypography.body(10)).foregroundStyle(.secondary)
                    }
                    OpenInNotionButton(url: item["url"], stopVoice: stopVoice)
                }
            }
            Text(L("untrusted")).font(OrbitTypography.body(10)).foregroundStyle(.secondary)
        }
    }
}
struct NotionPageCardView: View {
    let data: [String: Any]
    let stopVoice: () -> Void
    var body: some View {
        let comments = data["comments"] as? [[String: Any]] ?? []
        let path = NotionModel.pathText(data["path"]), edited = data["lastEdited"] as? String ?? ""
        VStack(alignment: .leading, spacing: 10) {
            if !path.isEmpty || !edited.isEmpty { Text(path + (edited.isEmpty ? "" : " · edited \(edited)")).font(OrbitTypography.body(10)).foregroundStyle(.secondary) }
            if let markdown = data["markdown"] as? String, !markdown.isEmpty { Text(markdown).font(OrbitTypography.mono(10)).textSelection(.enabled) }
            ForEach(Array(comments.enumerated()), id: \.offset) { _, comment in
                Text("\(comment["byYou"] as? Bool == true ? "You" : comment["author"] as? String ?? "Someone"): \(comment["text"] as? String ?? "")").font(OrbitTypography.body(12))
            }
            OpenInNotionButton(url: data["url"], stopVoice: stopVoice)
            Text(L("untrusted")).font(OrbitTypography.body(10)).foregroundStyle(.secondary)
        }
    }
}
/// intent=pages: one section per page, read in parallel (spec: parallel-tools §4.4). Failed pages show their message. Same order as web `NotionPagesCard`.
struct NotionPagesCardView: View {
    let data: [String: Any]
    let stopVoice: () -> Void
    var body: some View {
        let items = data["items"] as? [[String: Any]] ?? []
        VStack(alignment: .leading, spacing: 10) {
            ForEach(Array(items.enumerated()), id: \.offset) { index, item in
                let path = NotionModel.pathText(item["path"]), edited = item["lastEdited"] as? String ?? ""
                VStack(alignment: .leading, spacing: 4) {
                    if index > 0 { Divider() }
                    Text((item["title"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? (item["id"] as? String) ?? "Notion page").font(OrbitTypography.body(13)).fontWeight(.semibold)
                    if item["status"] as? String == "succeeded" {
                        if !path.isEmpty || !edited.isEmpty { Text(path + (edited.isEmpty ? "" : " · edited \(edited)")).font(OrbitTypography.body(10)).foregroundStyle(.secondary) }
                        if let markdown = item["markdown"] as? String, !markdown.isEmpty { Text(markdown).font(OrbitTypography.mono(10)).textSelection(.enabled) }
                    } else {
                        Text(L("pageFailed") + ((item["message"] as? String).flatMap { $0.isEmpty ? nil : ": \($0)" } ?? ".")).font(OrbitTypography.body(12)).foregroundStyle(.red)
                    }
                    OpenInNotionButton(url: item["url"], stopVoice: stopVoice)
                }
            }
            Text(L("untrusted")).font(OrbitTypography.body(10)).foregroundStyle(.secondary)
        }
    }
}
