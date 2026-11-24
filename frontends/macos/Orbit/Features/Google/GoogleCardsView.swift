import SwiftUI

private func when(_ value: Any?) -> String {
    guard let text = value as? String else { return "" }
    let parser = ISO8601DateFormatter(); parser.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    let plain = ISO8601DateFormatter()
    guard let date = parser.date(from: text) ?? plain.date(from: text) else { return text }
    return date.formatted(date: .abbreviated, time: .shortened)
}
private func who(_ person: Any?) -> String {
    guard let p = person as? [String: Any], let email = p["email"] as? String else { return "Unknown sender" }
    if let name = p["name"] as? String, !name.isEmpty { return "\(name) <\(email)>" }
    return email
}
private func note(_ text: String) -> some View { Text(text).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
/// Google Maps results. Links are opened only after GoogleModel.mapsUrl accepts them.
struct MapsResultCardView: View {
    let data: [String: Any]
    var onSources: () -> Void = {}
    private let model = try? GoogleModel.bundled()
    private var kind: String { data["kind"] as? String ?? "places" }
    private func open(_ value: String?) -> URL? { model?.mapsUrl(value) }
    private func sources() -> some View {
        let list = data["sources"] as? [[String: Any]] ?? []
        // Wraps: several long source titles must never widen the card past the screen.
        return OrbitFlow(spacing: 4, lineSpacing: 4) {
            Text(model?.sourceLabel ?? "From Google Maps")
            ForEach(Array(list.enumerated()), id: \.offset) { _, source in
                let title = source["title"] as? String ?? "Source"
                if let url = open(source["url"] as? String) { Text("·"); Link(destination: url) { Text(title).multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true) } } else { Text("· \(title)") }
            }
            Text("·"); Button("Sources", action: onSources).buttonStyle(OrbitLinkButtonStyle())
        }.font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if kind == "route" { route } else if kind == "weather" { weather } else { places }
        }
    }
    private var route: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("\(data["duration"] as? String ?? "No route found")\((data["distance"] as? String).map { " · \($0)" } ?? "") · \((data["mode"] as? String ?? "DRIVE").lowercased())\(data["trafficAware"] as? Bool == true ? " · with live traffic" : "")").font(OrbitTypography.body(13)).fontWeight(.medium)
            note("Distance and time only. Open Google Maps for directions.")
            sources()
            if let url = open(data["openUrl"] as? String) { Button("Open in Google Maps ↗") { Platform.open(url) }.controlSize(.small) }
        }
    }
    private var weather: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let summary = data["summary"] as? String, !summary.isEmpty { Text(summary).font(OrbitTypography.body(13)).textSelection(.enabled) }
            ForEach(Array((data["facts"] as? [[String: Any]] ?? []).enumerated()), id: \.offset) { _, fact in
                HStack(alignment: .firstTextBaseline) { note(fact["label"] as? String ?? ""); Text(fact["value"] as? String ?? "").font(OrbitTypography.body(12)) }
            }
            sources()
        }
    }
    private var places: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let summary = data["summary"] as? String, !summary.isEmpty { Text(summary).font(OrbitTypography.body(13)).textSelection(.enabled) }
            sources()
            ForEach(Array((data["places"] as? [[String: Any]] ?? []).enumerated()), id: \.offset) { _, place in placeRow(place) }
        }
    }
    private func placeRow(_ place: [String: Any]) -> some View {
        let detour = place["detour"] as? [String: Any]
        var facts: [String] = []
        if let open = place["openNow"] as? Bool { facts.append(open ? "Open now" : "Closed now") }
        if let rating = place["rating"] as? Double { facts.append("\(rating) ★") }
        if let duration = detour?["duration"] as? String { facts.append("adds \(duration)" + ((detour?["distance"] as? String).map { " (\($0))" } ?? "")) }
        let attribution = place["attribution"] as? [String: Any]
        return VStack(alignment: .leading, spacing: 4) {
            Divider()
            HStack(alignment: .firstTextBaseline) {
                Text("\((place["citation"] as? Int ?? 0) + 1). \(place["name"] as? String ?? "Place")").font(OrbitTypography.body(13)).fontWeight(.medium)
                if let address = place["address"] as? String, !address.isEmpty { note("· \(address)") }
            }.textSelection(.enabled)
            if !facts.isEmpty { note(facts.joined(separator: " · ")) }
            OrbitFlow(spacing: 10, lineSpacing: 4) {
                if let url = open(place["placeUrl"] as? String) { Link("Google Maps", destination: url) }
                if let url = open(place["directionsUrl"] as? String) { Link("Directions", destination: url) }
                if let url = open(place["reviewsUrl"] as? String) { Link("Reviews", destination: url) }
            }.font(OrbitTypography.body(11))
            if let title = attribution?["title"] as? String {
                if let url = open(attribution?["url"] as? String) { Link(destination: url) { Text(title).multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true) }.font(OrbitTypography.body(11)) } else { note(title) }
            }
        }
    }
}
struct MailListCardView: View {
    let data: [String: Any]
    var body: some View {
        let threads = data["threads"] as? [[String: Any]] ?? []
        VStack(alignment: .leading, spacing: 8) {
            note("Untrusted content from your mail, shown as text.")
            if threads.isEmpty { Text("No matching email.").font(OrbitTypography.body(12)) }
            ForEach(Array(threads.enumerated()), id: \.offset) { _, thread in
                VStack(alignment: .leading, spacing: 2) {
                    Divider()
                    HStack {
                        if thread["unread"] as? Bool == true { Circle().fill(OrbitGlassDesign.color("warm")).frame(width: 6, height: 6).accessibilityLabel("Unread") }
                        let from = thread["from"] as? [String: Any]
                        Text((from?["name"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? from?["email"] as? String ?? "Unknown sender").font(OrbitTypography.body(12)).fontWeight(.medium)
                        note(when(thread["date"]))
                    }
                    Text(thread["subject"] as? String ?? "").font(OrbitTypography.body(12))
                    note(thread["snippet"] as? String ?? "")
                }.textSelection(.enabled)
            }
        }
    }
}
struct MailThreadCardView: View {
    let data: [String: Any]
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            note("Untrusted content from your mail, shown as text.")
            ForEach(Array((data["messages"] as? [[String: Any]] ?? []).enumerated()), id: \.offset) { _, message in
                VStack(alignment: .leading, spacing: 4) {
                    Divider()
                    HStack { Text(who(message["from"])).font(OrbitTypography.body(12)).fontWeight(.medium); note(when(message["date"])) }
                    if let to = message["to"] as? [[String: Any]], !to.isEmpty { note("To " + to.map(who).joined(separator: ", ")) }
                    Text(message["subject"] as? String ?? "").font(OrbitTypography.body(12))
                    DocOrText(doc: message["doc"], text: message["text"] as? String, fallback: OrbitTypography.body(12))
                    if let files = message["attachments"] as? [String], !files.isEmpty { note("Attachments: \(files.joined(separator: ", ")) (not opened)") }
                }.textSelection(.enabled)
            }
            HybridSummaryView(text: (data["messages"] as? [[String: Any]] ?? []).map { "From \(who($0["from"])) on \(when($0["date"]))\nSubject: \($0["subject"] as? String ?? "")\n\($0["text"] as? String ?? "")" }.joined(separator: "\n\n"))
        }
    }
}
struct ChatMessagesCardView: View {
    let data: [String: Any]
    var body: some View {
        let messages = data["messages"] as? [[String: Any]] ?? []
        VStack(alignment: .leading, spacing: 8) {
            note("Untrusted content from Google Chat, shown as text.")
            if messages.isEmpty { Text("No messages.").font(OrbitTypography.body(12)) }
            ForEach(Array(messages.enumerated()), id: \.offset) { _, message in
                VStack(alignment: .leading, spacing: 2) {
                    Divider()
                    HStack { Text(message["sender"] as? String ?? "Someone").font(OrbitTypography.body(12)).fontWeight(.medium); note(when(message["time"])) }
                    DocOrText(doc: message["doc"], text: message["text"] as? String, fallback: OrbitTypography.body(12))
                }.textSelection(.enabled)
            }
            HybridSummaryView(text: messages.map { "\($0["sender"] as? String ?? "Someone") (\(when($0["time"]))): \($0["text"] as? String ?? "")" }.joined(separator: "\n"))
        }
    }
}
/// The review for an email: every address, the full text, who is new, Send, a 10 second Undo, then the real outcome.
struct EmailReviewView: View {
    let row: [String: Any]
    @ObservedObject var store: WorkspaceStore
    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.25)) { context in content(GoogleModel.emailReview(row, now: context.date.timeIntervalSince1970)) }
    }
    private func content(_ live: GoogleModel.EmailReview) -> some View {
        let preview = row["preview"] as? [String: Any] ?? [:], email = preview["emailPreview"] as? [String: Any] ?? [:]
        let first = GoogleModel.firstTime(row), status = row["status"] as? String ?? ""
        let draftOnly = row["tool"] as? String == "create_draft" || preview["sendMode"] as? String == "draft_only"
        let recipients = ((email["to"] as? String ?? "") + ", " + (email["cc"] as? String ?? "")).components(separatedBy: ", ").filter { !$0.isEmpty }
        return VStack(alignment: .leading, spacing: 10) {
            note("Gmail · \(row["label"] as? String ?? "") · \(row["account"] as? String ?? "")").textSelection(.enabled)
            Text(status.replacingOccurrences(of: "_", with: " ").capitalized).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted"))
            Grid(alignment: .topLeading, horizontalSpacing: 10, verticalSpacing: 3) {
                GridRow { note("From"); Text(email["from"] as? String ?? row["account"] as? String ?? "").font(OrbitTypography.body(12)) }
                GridRow { note("To"); Text(email["to"] as? String ?? "").font(OrbitTypography.body(12)) }
                if let cc = email["cc"] as? String, !cc.isEmpty { GridRow { note("Cc"); Text(cc).font(OrbitTypography.body(12)) } }
                GridRow { note("Subject"); Text(email["subject"] as? String ?? "").font(OrbitTypography.body(12)).fontWeight(.medium) }
            }.textSelection(.enabled)
            ForEach(recipients.filter { first.contains($0) }, id: \.self) { address in Text("You haven’t emailed \(address) before.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("warm")) }
            ScrollView { Text(email["body"] as? String ?? "").font(OrbitTypography.body(12)).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading) }.frame(maxHeight: 220).padding(10).background(.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: 10))
            if live.canSend {
                let seconds = preview["undoSeconds"] as? Int ?? 10
                note("Nothing is \(draftOnly ? "created" : "sent") until you press \(draftOnly ? "Create draft" : "Send"). After Send you have \(seconds) seconds to undo.")
                OrbitFlow { Button(draftOnly ? "Create draft" : "Send") { store.action(row, "approve") }.orbitPrimary(); Button("Cancel") { store.action(row, "cancel") } }.controlSize(.small).disabled(store.busy)
                HybridRewriteView(row: row, store: store)
            }
            if status == "sending_scheduled" {
                OrbitFlow { Text("Sending in \(live.undoLeft) s…").font(OrbitTypography.body(12)); Button("Undo") { store.action(row, "cancel") }.disabled(store.busy || !live.canUndo).controlSize(.small) }
            }
            if !live.message.isEmpty { Text(live.message).font(OrbitTypography.body(12)).foregroundStyle(["failed", "unknown"].contains(status) ? Color.red : Color.primary) }
            if live.canCheck { Button("Check Gmail") { store.checkSend(row) }.controlSize(.small).disabled(store.busy) }
            if let url = live.openUrl { Button(status == "failed" ? "Open Gmail ↗" : "Open in Gmail ↗") { Platform.open(url) }.controlSize(.small) }
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
            note("Dismissing this card does not cancel the email.")
        }
    }
}
struct ChatReviewView: View {
    let row: [String: Any]
    @ObservedObject var store: WorkspaceStore
    var body: some View {
        let chat = (row["preview"] as? [String: Any])?["chatPreview"] as? [String: Any] ?? [:], result = row["result"] as? [String: Any] ?? [:]
        let status = row["status"] as? String ?? ""
        VStack(alignment: .leading, spacing: 10) {
            note("Google Chat · \(row["label"] as? String ?? "") · \(row["account"] as? String ?? "")").textSelection(.enabled)
            Text(status.replacingOccurrences(of: "_", with: " ").capitalized).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted"))
            Text("Post to \(chat["conversation"] as? String ?? "a conversation")\(chat["threadId"] != nil ? " in a thread" : "")").font(OrbitTypography.body(13)).fontWeight(.medium)
            ScrollView { Text(chat["text"] as? String ?? "").font(OrbitTypography.body(12)).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading) }.frame(maxHeight: 200).padding(10).background(.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: 10))
            if status == "pending" { OrbitFlow { Button("Post") { store.action(row, "approve") }.orbitPrimary(); Button("Cancel") { store.action(row, "cancel") } }.controlSize(.small).disabled(store.busy); HybridRewriteView(row: row, store: store) }
            if status == "executing" { Text("Posting…").font(OrbitTypography.body(12)) }
            if status == "succeeded" { Text("Posted.").font(OrbitTypography.body(12)) }
            if status == "failed" { Text(result["message"] as? String ?? "This message wasn’t posted.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            if status == "unknown" { Text("Orbit isn’t sure this was posted. Check the conversation before trying again.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            if status == "confirmation_required" { Text("Google needs an extra confirmation. Open the Google accounts card to answer it.").font(OrbitTypography.body(12)) }
            if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")).textSelection(.enabled) }
        }
    }
}
/// The current voice session's transcript, verbatim, with cards where they appeared. Memory only.
struct ConversationPanelView: View {
    let record: SessionRecord
    var memory: MemoryStore? = nil
    var close: () -> Void
    var body: some View {
        OrbitPanel(title: "Conversation", eyebrow: "This session", closeLabel: "Close", close: close) {
        VStack(alignment: .leading, spacing: 10) {
            note(memory?.on == true ? "Remembered across your devices for 24 hours, encrypted on Orbit’s server. Turn off in Settings → Memory." : "This session only, kept in memory. It is cleared when the conversation ends or you sign out.")
            if let memory, !memory.notice.isEmpty { note(memory.notice) }
            if let memory, memory.on {
                OrbitFlow { Button("Don’t remember this conversation") { Task { try? await memory.forgetConversation() } }.disabled(!memory.recording); Button("Start fresh") { Task { await memory.startFresh() } } }.controlSize(.small)
            }
            if record.entries.isEmpty { Text("Nothing said yet.").font(OrbitTypography.body(12)) }
            OrbitCardScroll {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(record.entries) { entry in
                        if entry.role == "divider" { Divider(); note(entry.text) }
                        else if entry.role == "orbit" {
                            // Orbit's lines can carry light markdown (spec: rich-text §5.3); the user's own words stay as typed.
                            VStack(alignment: .leading, spacing: 2) {
                                Text("Orbit" + (entry.device.map { " · \($0)" } ?? "")).font(OrbitTypography.body(entry.replayed ? 11 : 12).weight(.semibold)).foregroundStyle(entry.replayed ? OrbitGlassDesign.color("muted") : OrbitGlassDesign.color("ink"))
                                LightTextView(text: entry.text).opacity(entry.replayed ? 0.7 : 1)
                            }
                        }
                        else if entry.replayed, entry.role != "card" { (Text(entry.role == "user" ? "You" : "Orbit").fontWeight(.semibold) + Text(entry.device.map { " · \($0)  " } ?? "  ") + Text(entry.text)).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
                        else if entry.role == "card" { Text("Card shown: \(entry.text)").font(OrbitTypography.body(11)).italic().foregroundStyle(OrbitGlassDesign.color("muted")) }
                        else { (Text(entry.role == "user" ? "You  " : "Orbit  ").fontWeight(.semibold) + Text(entry.text)).font(OrbitTypography.body(12)) }
                    }
                }.frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled)
            }
        }.padding(20)
        }
        #if os(macOS)
        .frame(width: 460, height: 500)
        #else
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        #endif
    }
}
struct AboutGoogleView: View {
    var close: () -> Void
    var body: some View {
        OrbitPanel(title: "About Google content", eyebrow: "Google Workspace", closeLabel: "Close", close: close) {
            Text((try? GoogleModel.bundled().aboutText) ?? "").font(OrbitTypography.body(13)).foregroundStyle(OrbitGlassDesign.color("ink")).textSelection(.enabled).fixedSize(horizontal: false, vertical: true).padding(22)
            #if os(iOS)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            #endif
        }
        #if os(macOS)
        .frame(width: 460)
        #endif
    }
}
