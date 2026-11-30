import Combine
import SwiftUI

/// Notion cards (spec §9). Labels come from shared/config/notion-intents.json so web, Android and macOS show the same words in the same order.
private let notionModel = try? NotionModel.bundled()
private func L(_ key: String) -> String { notionModel?.label(key) ?? key }
private func notionBadge(_ text: String) -> some View {
    OrbitBadge(text: text, tone: OrbitGlassDesign.color("muted"))
}
/// Open in Notion: only for URLs that pass `safeNotionURL`.
private struct OpenInNotionButton: View {
    let url: Any?
    let stopVoice: () -> Void
    var body: some View {
        if let safe = notionModel?.safeNotionURL(url) {
            OrbitButton(L("openInNotion") + " ↗") { stopVoice(); Platform.open(safe) }.orbitQuiet().controlSize(.small)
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
                    OrbitButton(notice["accept"] as? String ?? "I understand") { store.acceptDisclosure() }.orbitPrimary().controlSize(.small).disabled(store.busy)
                }.orbitInset(tone: OrbitGlassDesign.color("accent"))
            }
            Text(L("intro")).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted"))
            ForEach(store.connections.compactMap { $0["id"] as? String }, id: \.self) { id in
                if let row = store.connections.first(where: { $0["id"] as? String == id }) { workspace(row, id) }
            }
            VStack(alignment: .leading, spacing: 12) {
            OrbitToggle(L("readOnly"), isOn: $form.readOnly)
            OrbitFlow {
                OrbitButton(L("connect")) { store.connect(readOnly: form.readOnly) }.orbitPrimary().disabled(!store.configured || store.busy || store.disclosure?["accepted"] as? Bool == false)
            }.controlSize(.small)
            }.orbitInset()
            if let url = store.authorizationURL {
                OrbitButton(L("continue")) { stopVoice(); Platform.open(url) }.orbitPrimary()
                Text(L("continueHint")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            }
            Text(L("removeHint")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
        }
        // Status refreshes when the card appears and when the app returns to the foreground; there is no Refresh button.
        .task { await store.refresh(show: false) }
    }
    private func workspace(_ row: [String: Any], _ id: String) -> some View {
        let connected = row["status"] as? String == "connected"
        let current = form.labels[id] ?? row["label"] as? String ?? ""
        let user = row["userName"] as? String ?? ""
        return VStack(alignment: .leading, spacing: 11) {
            Toggle(isOn: Binding(get: { store.selected == id }, set: { if $0 { store.select(id) } })) { Text(row["label"] as? String ?? "Notion").font(OrbitTypography.title(14)) }.disabled(!connected)
            Text((row["workspaceName"] as? String ?? "") + (user.isEmpty ? "" : ", \(user)")).font(OrbitTypography.body(12)).textSelection(.enabled)
            if row["status"] as? String == "reconnect_required" { Text(L("reconnectNote")).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            DisclosureGroup("Manage") {
                VStack(alignment: .leading, spacing: 11) {
                    OrbitToggle(L("readOnly"), isOn: Binding(get: { row["readOnly"] as? Bool == true }, set: { store.setReadOnly(id, $0) })).disabled(store.busy)
                    HStack {
                        TextField(L("labelPlaceholder"), text: Binding(get: { current }, set: { form.labels[id] = String($0.prefix(80)) }))
                        OrbitButton(L("saveLabel")) { store.rename(id, label: current) }.disabled(store.busy || current.trimmingCharacters(in: .whitespaces).isEmpty)
                    }.controlSize(.small)
                    OrbitFlow {
                        OrbitButton(L("reconnect")) { store.connect(connectionId: id) }.disabled(store.busy)
                        OrbitButton(L("check")) { store.checkConnection(id) }.disabled(store.busy || !connected)
                        Spacer(minLength: 0)
                        OrbitButton(L("disconnect")) { store.disconnect(id) }.orbitDestructive().disabled(store.busy)
                    }.controlSize(.small)
                }.padding(.top, 8)
            }.font(OrbitTypography.body(12))
        }.orbitInset(tone: store.selected == id ? OrbitGlassDesign.color("accent") : nil)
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
            Text(NotionModel.reviewSource(row)).font(OrbitTypography.mono(9)).foregroundStyle(OrbitGlassDesign.color("muted"))
            HStack(spacing: 6) {
                Text(preview["summary"] as? String ?? "").font(OrbitTypography.body(13)).fontWeight(.semibold)
                notionBadge(notionModel?.tierLabel(tier) ?? tier); notionBadge(notionModel?.statusLabel(status) ?? status)
            }
            ForEach(Array((preview["targets"] as? [[String: Any]] ?? []).enumerated()), id: \.offset) { _, target in
                VStack(alignment: .leading, spacing: 2) {
                    Text(((target["title"] as? String) ?? (target["id"] as? String) ?? "")
                         + (NotionModel.pathText(target["path"]).isEmpty ? "" : ", " + NotionModel.pathText(target["path"]))
                         + ", " + (notionModel?.locationLabel(target["location"] as? String) ?? "")).font(OrbitTypography.body(12))
                    OpenInNotionButton(url: target["url"], stopVoice: stopVoice)
                }
            }
            ForEach(preview["warnings"] as? [String] ?? [], id: \.self) { Text($0).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            if let body = preview["body"] as? String, !body.isEmpty { DocOrText(doc: preview["bodyDoc"], text: body, open: { stopVoice(); RichOpen.standard($0) }) }
            if let properties = preview["properties"] as? [String: Any] { JSONCodeView(text: workspaceJSON(properties)) }
            if let attendees = preview["attendees"] as? [String], !attendees.isEmpty { Text("Attendees: " + attendees.joined(separator: ", ")).font(OrbitTypography.body(12)) }
            if row["intent"] as? String == "trash" { Text(L("restorable")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if status == "pending" {
                Text(L("pendingNote") + expiry).font(OrbitTypography.body(12))
                if let prompt = row["approvalPrompt"] as? String, !prompt.isEmpty { Text("“\(prompt)”").font(OrbitTypography.body(12)).italic().textSelection(.enabled) }
                Text(L("voiceHint")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
                OrbitFlow {
                    OrbitButton(L("approve")) { store.approve(row, via: "card") }.orbitPrimary().disabled(store.busy)
                    OrbitButton(L("reject")) { store.cancel(row) }.disabled(store.busy)
                }.controlSize(.small)
            }
            if let done = row["result"] as? [String: Any], let message = done["message"] as? String, !message.isEmpty {
                if status == "succeeded" {
                    Text(message).font(OrbitTypography.body(13)).textSelection(.enabled)
                    OpenInNotionButton(url: done["url"], stopVoice: stopVoice)
                }
                if status == "failed" { Text(message).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
            }
            if status != "pending", let via = row["approvedVia"] as? String, !via.isEmpty { Text(notionModel?.approvedViaLabel(via) ?? via).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            if status == "unknown" {
                Text(L("unknownNote")).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert"))
                OrbitButton(L("checkNotion")) { store.check(row) }.controlSize(.small).disabled(store.busy)
            }
            // The raw arguments and the raw result share one collapsed disclosure; the approve controls stay visible.
            DisclosureGroup("Details") {
                VStack(alignment: .leading, spacing: 8) {
                    Text(L("exactArguments")).font(OrbitTypography.body(12)).fontWeight(.medium)
                    JSONCodeView(text: workspaceJSON(row["arguments"] as? [String: Any] ?? [:]))
                    if let result = row["result"], !(result is NSNull) {
                        Text(L("result")).font(OrbitTypography.body(12)).fontWeight(.medium)
                        JSONCodeView(text: workspaceJSON(result))
                    }
                }.padding(.top, 8)
            }.font(OrbitTypography.body(12))
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
            Text(L("untrusted")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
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
        VStack(alignment: .leading, spacing: 6) {
            if items.isEmpty { Text(data["text"] as? String ?? "Nothing found.").font(OrbitTypography.body(13)) }
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                let place = [item["section"] as? String ?? "", NotionModel.pathText(item["path"])].filter { !$0.isEmpty }
                let properties = (item["properties"] as? [String: Any] ?? [:]).sorted { $0.key < $1.key }.prefix(4).map { "\($0.key): \($0.value)" }
                OrbitListRow(title: item["title"] as? String ?? "Untitled", detail: (place + properties).joined(separator: ", "), open: notionModel?.safeNotionURL(item["url"]).map { url in { stopVoice(); Platform.open(url) } })
            }
            Text(L("untrusted")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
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
            if !path.isEmpty || !edited.isEmpty { Text([path, edited.isEmpty ? "" : "edited \(edited)"].filter { !$0.isEmpty }.joined(separator: ", ")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            DocOrText(doc: data["doc"], text: data["markdown"] as? String, open: { stopVoice(); RichOpen.standard($0) }, moreHint: L("openInNotion"))
            ForEach(Array(comments.enumerated()), id: \.offset) { _, comment in
                Text("\(comment["byYou"] as? Bool == true ? "You" : comment["author"] as? String ?? "Someone"): \(comment["text"] as? String ?? "")").font(OrbitTypography.body(12))
            }
            OpenInNotionButton(url: data["url"], stopVoice: stopVoice)
            Text(L("untrusted")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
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
                        if !path.isEmpty || !edited.isEmpty { Text([path, edited.isEmpty ? "" : "edited \(edited)"].filter { !$0.isEmpty }.joined(separator: ", ")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
                        DocOrText(doc: item["doc"], text: item["markdown"] as? String, open: { stopVoice(); RichOpen.standard($0) }, moreHint: L("openInNotion"))
                    } else {
                        Text(L("pageFailed") + ((item["message"] as? String).flatMap { $0.isEmpty ? nil : ": \($0)" } ?? ".")).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert"))
                    }
                    OpenInNotionButton(url: item["url"], stopVoice: stopVoice)
                }
            }
            Text(L("untrusted")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        }
    }
}
