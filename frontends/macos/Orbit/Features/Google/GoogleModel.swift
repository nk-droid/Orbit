import Foundation
/// Pure Maps, mail and chat rules shared by the stores, the cards and scripts/check-google.swift (spec: google-workspace-and-maps).
struct GoogleModel {
    let maps: [String: Any]
    let intents: [String: Any]
    init(maps: [String: Any], intents: [String: Any]) { self.maps = maps; self.intents = intents }
    init(mapsURL: URL, intentsURL: URL) throws {
        guard let m = try JSONSerialization.jsonObject(with: Data(contentsOf: mapsURL)) as? [String: Any], let i = try JSONSerialization.jsonObject(with: Data(contentsOf: intentsURL)) as? [String: Any] else { throw Self.failure("The Google settings are unreadable. Rebuild Orbit.") }
        maps = m; intents = i
    }
    static func bundled() throws -> GoogleModel {
        guard let m = Bundle.main.url(forResource: "Maps", withExtension: "json"), let i = Bundle.main.url(forResource: "WorkspaceIntents", withExtension: "json") else { throw failure("The Google settings are missing. Rebuild Orbit.") }
        return try GoogleModel(mapsURL: m, intentsURL: i)
    }
    static func failure(_ message: String) -> NSError { NSError(domain: "OrbitGoogle", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }
    var mapsName: String { maps["name"] as? String ?? "google_maps" }
    var mapsDescription: String { maps["description"] as? String ?? "" }
    var mapsInstruction: String { maps["instruction"] as? String ?? "" }
    var mapsOperations: [String] { maps["operations"] as? [String] ?? [] }
    var mapsModes: [String] { maps["modes"] as? [String] ?? [] }
    var weatherKinds: [String] { maps["weatherKinds"] as? [String] ?? [] }
    private var hosts: [String] { maps["mapsHosts"] as? [String] ?? [] }
    private var disclosure: [String: String] { maps["disclosure"] as? [String: String] ?? [:] }
    var spokenDisclosure: String { disclosure["spoken"] ?? "" }
    var aboutText: String { disclosure["about"] ?? "" }
    var sourceLabel: String { disclosure["label"] ?? "From Google Maps" }
    /// The weather condition group ("clear", "rain", …) for a Google condition type, from maps.json conditionGroups.
    func conditionGroup(_ type: String?) -> String? {
        guard let type else { return nil }
        return (maps["conditionGroups"] as? [String: [String]] ?? [:]).first { $0.value.contains(type) }?.key
    }
    /// A source title without the trailing " - Google Maps": the card footer already says the content is from Google Maps.
    func shortSourceTitle(_ title: String) -> String {
        for suffix in maps["sourceTitleSuffixes"] as? [String] ?? [] where title.hasSuffix(suffix) && title.count > suffix.count { return String(title.dropLast(suffix.count)) }
        return title
    }
    var intentNames: [String] { Array(((intents["intents"] as? [String: Any]) ?? [:]).keys).sorted() }
    static let mapsFields = ["operation", "query", "origin", "destination", "stops", "mode", "departAt", "arriveAt", "traffic", "details", "pageSize", "nearMe", "kinds", "place", "placeUrl"]
    static func text(_ value: Any?, _ key: String) -> String? { (value as? [String: Any])?[key] as? String }
    // MARK: File previews (spec: file-preview-spec.md). Card-only: bytes, text and docs are rendered, never sent anywhere.
    struct FilePreview: Equatable {
        let previewId: String, name: String, mimeType: String, kind: String, size: Int?, source: String, openUrl: URL?
    }
    static let previewKinds: Set<String> = ["image", "pdf", "doc", "other"]
    /// Parses a backend `preview` record or a `file` view. An unknown kind becomes "other"; a record without an ID is refused.
    static func filePreview(_ value: Any?) -> FilePreview? {
        guard let p = value as? [String: Any], let id = p["previewId"] as? String, !id.isEmpty else { return nil }
        let kind = p["kind"] as? String ?? "other", source = p["source"] as? String ?? "drive"
        let name = (p["name"] as? String).map(OrbitText.removingHidden).flatMap { OrbitText.isBlank($0) ? nil : $0 } ?? "File"
        return FilePreview(previewId: id, name: name, mimeType: p["mimeType"] as? String ?? "",
                           kind: previewKinds.contains(kind) ? kind : "other", size: previewSize(p["size"]), source: source == "gmail" ? "gmail" : "drive", openUrl: viewLink(p["openUrl"]))
    }
    /// A finite, non-negative whole number of bytes up to 1e15; a Bool, string, fraction, NaN or anything larger is dropped.
    static func previewSize(_ value: Any?) -> Int? {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID() else { return nil }
        let size = number.doubleValue
        guard size.isFinite, size >= 0, size <= 1e15, size == size.rounded() else { return nil }
        return Int(size)
    }
    static func fileSizeLabel(_ bytes: Int?) -> String? {
        guard let bytes, bytes >= 0 else { return nil }
        if bytes < 1024 { return "\(bytes) B" }
        if bytes < 1024 * 1024 { return String(format: "%.1f KB", Double(bytes) / 1024) }
        return String(format: "%.1f MB", Double(bytes) / 1_048_576)
    }
    static func fileKindLabel(_ kind: String, mimeType: String = "") -> String {
        switch kind {
        case "image": return "Image"
        case "pdf": return mimeType.contains("pdf") ? "PDF" : "Document"
        case "doc": return "Text"
        default: return "File"
        }
    }
    /// "PDF · 2.0 MB" under the file name.
    static func fileDetail(_ preview: FilePreview) -> String { [fileKindLabel(preview.kind, mimeType: preview.mimeType), fileSizeLabel(preview.size)].compactMap { $0 }.joined(separator: " · ") }
    static func fileOpenLabel(_ source: String) -> String { source == "gmail" ? "Open in Gmail" : "Open in Google Drive" }
    static func fileSymbol(mimeType: String, name: String = "") -> String {
        let type = mimeType.lowercased(), lower = name.lowercased()
        if type.hasPrefix("image/") { return "photo" }
        if type.contains("pdf") || lower.hasSuffix(".pdf") { return "doc.richtext" }
        if type.hasPrefix("text/") || lower.hasSuffix(".md") || lower.hasSuffix(".txt") { return "doc.text" }
        if type.contains("sheet") || type.contains("excel") || type.contains("csv") { return "tablecells" }
        return "doc"
    }
    /// The backend's message for a failed preview or content request (`{detail:{code,message}}`); a validation error has no message.
    static func previewError(status: Int, body: Any?) -> String {
        if let detail = (body as? [String: Any])?["detail"] as? [String: Any], let message = detail["message"] as? String, !message.isEmpty { return message }
        switch status {
        case 404: return "This preview has expired. Ask Orbit to show the file again."
        case 413: return "This file is larger than 20 MB, so it can't be previewed."
        case 415: return "Orbit can't preview this type of file."
        default: return "Orbit couldn't preview this file."
        }
    }
    /// A Gmail attachment chip from `message.files`; entries without both IDs can't be previewed and are skipped.
    struct MailFile: Equatable { let name: String, mimeType: String, size: Int?, messageId: String, attachmentId: String }
    static func mailFiles(_ message: [String: Any]) -> [MailFile] {
        (message["files"] as? [[String: Any]] ?? []).compactMap { f in
            guard let m = f["messageId"] as? String, let a = f["attachmentId"] as? String, !m.isEmpty, !a.isEmpty else { return nil }
            return MailFile(name: (f["name"] as? String).map(OrbitText.removingHidden).flatMap { OrbitText.isBlank($0) ? nil : $0 } ?? "Attachment", mimeType: f["mimeType"] as? String ?? "", size: previewSize(f["size"]), messageId: m, attachmentId: a)
        }
    }
    /// Only https links on Google Maps hosts. Every link that opens Maps goes through this.
    func mapsUrl(_ value: String?) -> URL? {
        guard let value, let url = URL(string: value), url.scheme == "https", url.user == nil, url.password == nil, url.port == nil || url.port == 443, let host = url.host?.lowercased(), hosts.contains(host) else { return nil }
        if ["www.google.com", "google.com"].contains(host), !(url.path == "/maps" || url.path.hasPrefix("/maps/")) { return nil }
        return url
    }
    /// Google read views (backend workspace/views.py) the cards render instead of raw JSON.
    static let viewKinds: Set<String> = ["mail_list", "mail_thread", "chat_messages", "rows", "text", "table", "file"]
    static func view(of action: [String: Any]) -> [String: Any]? {
        guard action["status"] as? String == "succeeded", let view = (action["result"] as? [String: Any])?["view"] as? [String: Any],
              let kind = view["kind"] as? String, viewKinds.contains(kind) else { return nil }
        return view
    }
    static func viewTitle(_ view: [String: Any]) -> String {
        switch view["kind"] as? String {
        case "mail_list": return "Mail"
        case "mail_thread": return ((view["messages"] as? [[String: Any]])?.first?["subject"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "Email"
        case "chat_messages": return "Chat messages"
        case "file": return (view["name"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "File"
        default: return (view["title"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "Google result"
        }
    }
    /// Links in a view open only on these Google hosts, over https, with no user info or custom port.
    static let viewHosts: Set<String> = ["calendar.google.com", "www.google.com", "docs.google.com", "drive.google.com", "mail.google.com", "meet.google.com"]
    /// The backend's empty-state text for a Google list (`empty`), else `fallback`.
    static func emptyText(_ view: [String: Any], _ fallback: String) -> String {
        guard let text = view["empty"] as? String, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, text.count <= 200 else { return fallback }
        return text
    }
    static func viewLink(_ value: Any?) -> URL? {
        guard let text = value as? String, let url = URL(string: text), url.scheme == "https", url.user == nil, url.password == nil,
              url.port == nil || url.port == 443, let host = url.host?.lowercased(), viewHosts.contains(host) else { return nil }
        return url
    }
    /// The approval body: the digest the card displayed and how the user said yes (`card`, `voice` or `typed`). The backend checks the digest.
    static func approvalBody(_ row: [String: Any], via: String) -> [String: Any] { ["digest": row["digest"] as? String ?? "", "via": via] }
    /// The model already gets the raw result; the view is only for the card.
    static func withoutView(_ response: [String: Any]) -> [String: Any] {
        guard var action = response["action"] as? [String: Any], var result = action["result"] as? [String: Any], result["view"] != nil else { return response }
        result["view"] = nil; action["result"] = result
        var copy = response; copy["action"] = action; return copy
    }
    static func mailUrl(_ value: String?) -> URL? {
        guard let value, let url = URL(string: value), url.scheme == "https", url.host == "mail.google.com", url.user == nil, url.port == nil || url.port == 443 else { return nil }
        return url
    }
    /// About 1.1 km: never more precise than two decimals.
    static func roundCoarse(_ value: Double) -> Double { (value * 100).rounded() / 100 }
    func checkMapsArgs(_ args: [String: Any]) throws {
        guard Set(args.keys).isSubset(of: Set(Self.mapsFields)), let operation = args["operation"] as? String, mapsOperations.contains(operation) else { throw Self.failure("Unsupported Maps operation or field.") }
    }
    /// The assistant may read and prepare. There is no approve, send, connect or confirm operation (requirement 1.2).
    func checkWorkspaceArgs(_ args: [String: Any]) throws {
        guard Set(args.keys).isSubset(of: ["operation", "service", "connectionId", "toolName", "argumentsJson", "taskId", "intent", "paramsJson"]), let operation = args["operation"] as? String, ["status", "connections", "tools", "call", "task", "intent"].contains(operation) else { throw Self.failure("Unsupported Google operation. Approval is available only on a review card.") }
        if operation == "intent" { guard let name = args["intent"] as? String, intentNames.contains(name) else { throw Self.failure("Unknown intent. Use one of: " + intentNames.joined(separator: ", ")) } }
        if let raw = args["paramsJson"] {
            guard let text = raw as? String, text.utf8.count <= 160000, let data = text.data(using: .utf8), (try? JSONSerialization.jsonObject(with: data)) is [String: Any] else { throw Self.failure("paramsJson must be a JSON object.") }
        }
    }
    /// What the assistant hears about a Maps answer: names and facts, never links to repeat.
    func mapsModelView(_ card: [String: Any], summary: String?, first: Bool) -> [String: Any] {
        var view: [String: Any] = ["status": "ok", "kind": card["kind"] as? String ?? "", "sourcesOnCard": true, "untrustedData": true, "discloseOnce": first]
        if let summary { view["summary"] = summary }
        if let places = card["places"] as? [[String: Any]] {
            view["places"] = places.map { p -> [String: Any] in
                var row: [String: Any] = ["n": p["citation"] as? Int ?? 0, "name": p["name"] as? String ?? "", "address": p["address"] as? String ?? ""]
                for key in ["rating", "openNow", "detour"] { if let value = p[key], !(value is NSNull) { row[key] = value } }
                return row
            }
        }
        if card["kind"] as? String == "route" { for key in ["distance", "duration", "mode"] { view[key] = card[key] as? String ?? "" } }
        if let facts = card["facts"] { view["facts"] = facts }
        if first { view["say"] = spokenDisclosure }
        return view
    }
    struct EmailReview: Equatable { var canSend = false, canCancel = false, canUndo = false; var undoLeft = 0; var canCheck = false; var message = ""; var openUrl: URL? }
    /// The live state of an email review card from its status and result, so the countdown and buttons are testable.
    static func emailReview(_ action: [String: Any], now: Double) -> EmailReview {
        let status = action["status"] as? String ?? "", result = action["result"] as? [String: Any]
        let left = (result?["undoUntil"] as? Double ?? 0) - now
        let url = mailUrl(result?["openUrl"] as? String)
        switch status {
        case "pending": return EmailReview(canSend: true, canCancel: true)
        case "sending_scheduled": return EmailReview(canUndo: left > 0, undoLeft: max(0, Int(ceil(left))))
        case "sending": return EmailReview(message: "Sending…")
        case "succeeded": return EmailReview(message: result?["sent"] as? Bool == false || action["tool"] as? String == "create_draft" ? (result?["message"] as? String ?? "Draft created in Gmail.") : "Sent.", openUrl: url)
        case "cancelled": return EmailReview(message: "Cancelled. Nothing was sent.")
        case "failed": return EmailReview(message: result?["message"] as? String ?? "This email wasn’t sent.", openUrl: url)
        case "unknown": return EmailReview(canCheck: true, message: (result?["message"] as? String ?? "Orbit isn’t sure this email was sent.") + " It will not be sent again automatically.")
        default: return EmailReview()
        }
    }
    static func firstTime(_ action: [String: Any]) -> [String] { (action["preview"] as? [String: Any])?["firstTime"] as? [String] ?? [] }
}
/// The current voice session's transcripts, verbatim, with the cards shown where they appeared. Memory only: cleared when the session ends.
struct SessionRecord: Equatable {
    /// `device` and `replayed` mark turns replayed from another device; role `divider` separates them from this session.
    struct Entry: Equatable, Identifiable { let id: Int; let role: String; var text: String; var device: String? = nil; var replayed = false }
    private(set) var entries: [Entry] = []
    private var open: String?
    /// Ids only grow (also across clear()), so a memory upload tracked by id is never confused by replayed entries.
    private var counter = 0
    private mutating func next() -> Int { counter += 1; return counter }
    private mutating func add(_ role: String, _ text: String) {
        guard !text.isEmpty else { return }
        if let last = entries.last, last.role == role, open == role, !last.replayed { entries[entries.count - 1].text += text }
        else { entries.append(Entry(id: next(), role: role, text: text)) }
        open = role
    }
    mutating func input(_ text: String) { add("user", text) }
    mutating func output(_ text: String) { add("orbit", text) }
    /// A typed message (voice input arrives as transcription instead).
    mutating func typed(_ text: String) { open = nil; add("user", text); open = nil }
    mutating func card(_ title: String) { entries.append(Entry(id: next(), role: "card", text: title)); open = nil }
    mutating func endTurn() { open = nil }
    /// Earlier turns, shown above a divider and never uploaded again.
    mutating func replay(_ turns: [(role: String, text: String, device: String?)], line: String) {
        var earlier = turns.map { Entry(id: next(), role: $0.role, text: $0.text, device: $0.device, replayed: true) }
        earlier.append(Entry(id: next(), role: "divider", text: line, replayed: true))
        entries = earlier + entries; open = nil
    }
    mutating func clear() { entries = []; open = nil }
}

extension GoogleModel {
    /// Which intent rebuilds a pending email or Chat draft with new text, and the draft's current text (hybrid-inference slice 2).
    struct RewriteTarget { let intent: String; let text: String; let params: (String) -> [String: Any] }
    static func rewriteTarget(_ row: [String: Any]) -> RewriteTarget? {
        let args = row["arguments"] as? [String: Any] ?? [:], preview = row["preview"] as? [String: Any] ?? [:], tool = row["tool"] as? String ?? ""
        if row["service"] as? String == "gmail", preview["emailPreview"] != nil, ["gmail.send", "create_draft"].contains(tool), let subject = args["subject"] as? String, let body = args["body"] as? String {
            return RewriteTarget(intent: tool == "gmail.send" ? "mail.send" : "mail.draft", text: body) { text in
                var params: [String: Any] = ["to": args["to"] as? [String] ?? [], "subject": subject, "body": text]
                if let cc = args["cc"] as? [String], !cc.isEmpty { params["cc"] = cc }
                if let reply = args["replyToMessageId"] as? String, !reply.isEmpty { params["replyToMessageId"] = reply }
                return params
            }
        }
        if row["service"] as? String == "chat", preview["chatPreview"] != nil, tool == "send_message", let text = args["messageText"] as? String, let conversation = args["conversationId"] as? String {
            return RewriteTarget(intent: "chat.send", text: text) { value in
                var params: [String: Any] = ["conversationId": conversation, "text": value]
                if let thread = args["threadId"] as? String, !thread.isEmpty { params["threadId"] = thread }
                return params
            }
        }
        return nil
    }
}
