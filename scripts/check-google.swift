// Compile with the macOS Google model and run from the repo root:
// swiftc -parse-as-library frontends/macos/Orbit/Features/Google/GoogleModel.swift scripts/check-google.swift -o .cache/check-google
import Foundation
@main struct CheckGoogle {
    static func load(_ path: String) -> [String: Any] { (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any] }
    static func main() throws {
        let model = try GoogleModel(mapsURL: URL(fileURLWithPath: "shared/config/maps.json"), intentsURL: URL(fileURLWithPath: "shared/config/workspace-intents.json"))
        let steps = load("shared/fixtures/google-contract.json")["steps"] as! [[String: Any]]
        func step(_ name: String) -> [String: Any] { steps.first { $0["name"] as? String == name }! }
        func response(_ name: String) -> [String: Any] { step(name)["response"] as! [String: Any] }
        func action(_ name: String) -> [String: Any] { response(name)["action"] as! [String: Any] }
        func code(_ name: String) -> String? { (response(name)["detail"] as? [String: Any])?["code"] as? String }
        // Maps: summary, sources, and only Google Maps links.
        let card = response("maps places")["card"] as! [String: Any]
        let places = card["places"] as! [[String: Any]]
        precondition(!places.isEmpty && places.allSatisfy { !(($0["name"] as? String) ?? "").isEmpty })
        for place in places { for key in ["placeUrl", "directionsUrl", "reviewsUrl"] { if let link = place[key] as? String { precondition(model.mapsUrl(link) != nil, link) } } }
        precondition(((card["sources"] as! [[String: Any]])[0]["title"] as? String) == "Google Maps")
        let route = response("maps route")["card"] as! [String: Any]
        precondition(route["duration"] as? String == "31 min" && route["distance"] as? String == "18.4 km" && model.mapsUrl(route["openUrl"] as? String) != nil)
        let weather = response("maps weather")["card"] as! [String: Any]
        precondition(weather["kind"] as? String == "weather")
        // Card footer and icon helpers shared with web and Android (maps.json conditionGroups, sourceTitleSuffixes).
        precondition(model.conditionGroup(weather["condition"] as? String) == "cloudy" && model.conditionGroup("LIGHT_RAIN") == "rain" && model.conditionGroup("UNKNOWN_TYPE") == nil)
        precondition(model.shortSourceTitle("Paper & Pie - Google Maps") == "Paper & Pie" && model.shortSourceTitle(" - Google Maps") == " - Google Maps")
        precondition((weather["facts"] as? [[String: Any]] ?? []).allSatisfy { $0["icon"] is String })
        // Google read views (backend workspace/views.py): only on succeeded reads, Google-host https links only, never sent to the model.
        let viewed: [String: Any] = ["status": "succeeded", "result": ["structuredContent": ["x": 1], "view": ["kind": "rows", "title": "Events", "rows": []]]]
        precondition(GoogleModel.view(of: viewed)?["kind"] as? String == "rows" && GoogleModel.viewTitle(GoogleModel.view(of: viewed)!) == "Events")
        precondition(GoogleModel.view(of: ["status": "failed", "result": ["view": ["kind": "rows"]]]) == nil && GoogleModel.view(of: ["status": "succeeded", "result": ["view": ["kind": "script"]]]) == nil)
        precondition(GoogleModel.viewLink("https://docs.google.com/document/d/x/edit") != nil && GoogleModel.viewLink("https://evil.example/x") == nil && GoogleModel.viewLink("http://docs.google.com/x") == nil && GoogleModel.viewLink("https://u@mail.google.com/") == nil)
        let forModel = GoogleModel.withoutView(["status": "task", "action": viewed])
        precondition(((forModel["action"] as? [String: Any])?["result"] as? [String: Any])?["view"] == nil && ((forModel["action"] as? [String: Any])?["result"] as? [String: Any])?["structuredContent"] != nil)
        // Readable facts from the live lookup_weather shape: words for labels, units on values.
        precondition((weather["facts"] as? [[String: Any]] ?? []).contains { $0["label"] as? String == "Temperature" && $0["value"] as? String == "21.9 °C" })
        precondition(code("maps places need an area") == "needs_area" && code("maps not configured") == "not_configured" && step("maps invalid")["status"] as? Int == 422)
        // The assistant hears names and facts, and the disclosure once.
        let summary = response("maps places")["summary"] as? String
        let first = model.mapsModelView(card, summary: summary, first: true), later = model.mapsModelView(card, summary: summary, first: false)
        precondition(first["discloseOnce"] as? Bool == true && first["say"] as? String == model.spokenDisclosure && later["discloseOnce"] as? Bool == false && later["say"] == nil)
        let heard = String(data: try JSONSerialization.data(withJSONObject: first), encoding: .utf8)!
        precondition(!heard.contains("https://"), "links are not given to the assistant")
        // Only https Google Maps links open.
        for ok in ["https://www.google.com/maps/place/?q=place_id:X", "https://maps.app.goo.gl/abc", "https://maps.google.com/?q=1", "https://google.com/maps"] { precondition(model.mapsUrl(ok) != nil, ok) }
        for bad in ["http://www.google.com/maps", "https://www.google.com/search?q=maps", "https://www.google.com.evil.example/maps", "https://evil.example/maps", "javascript:alert(1)", "https://user@www.google.com/maps", "https://www.google.com:8443/maps", "", "not a url"] { precondition(model.mapsUrl(bad) == nil, bad) }
        precondition(model.mapsUrl(nil) == nil && GoogleModel.mailUrl("https://evil.example/mail") == nil && GoogleModel.mailUrl("https://mail.google.com/mail/#all/abc") != nil)
        // Location is never more precise than two decimals.
        var seed: UInt64 = 7
        for _ in 0..<2000 { seed = seed &* 6364136223846793005 &+ 1442695040888963407; let lat = Double(seed >> 11) / Double(1 << 53) * 180 - 90; let rounded = GoogleModel.roundCoarse(lat); precondition(abs(rounded - lat) <= 0.005 + 1e-9); precondition(abs(rounded * 100 - (rounded * 100).rounded()) < 1e-6) }
        precondition(GoogleModel.roundCoarse(12.971599) == 12.97 && GoogleModel.roundCoarse(77.594566) == 77.59)
        // Tool arguments are checked before anything is sent; there is no approve or send.
        try model.checkMapsArgs(["operation": "places", "query": "cafe", "nearMe": true])
        for bad in [["operation": "places", "apiKey": "k"], ["operation": "delete"], ["operation": "places", "location": "1,2"]] as [[String: Any]] { do { try model.checkMapsArgs(bad); preconditionFailure("accepted \(bad)") } catch {} }
        try model.checkWorkspaceArgs(["operation": "intent", "intent": "mail.check", "paramsJson": "{}"])
        for bad in [["operation": "approve", "taskId": "x"], ["operation": "send"], ["operation": "intent", "intent": "mail.delete"], ["operation": "intent", "intent": "mail.send", "digest": "f"], ["operation": "intent", "intent": "mail.check", "paramsJson": "[]"], ["operation": "intent", "intent": "mail.check", "paramsJson": "nope"]] as [[String: Any]] { do { try model.checkWorkspaceArgs(bad); preconditionFailure("accepted \(bad)") } catch {} }
        precondition(Set(["mail.check", "mail.search", "mail.read", "mail.resolve_recipient", "mail.draft", "mail.send", "chat.spaces", "chat.read", "chat.search", "chat.send"]).isSubset(of: Set(model.intentNames)))
        // The email review: every address, flags and the right buttons.
        let review = action("mail send review"), email = (review["preview"] as! [String: Any])["emailPreview"] as! [String: Any]
        precondition(email["to"] as? String == "alex.kim@example.test, new.person@example.test" && email["from"] as? String == "me@example.invalid" && email["body"] as? String == "See you Friday.")
        precondition(GoogleModel.firstTime(review) == ["new.person@example.test"])
        let pending = GoogleModel.emailReview(review, now: 0); precondition(pending.canSend && pending.canCancel && !pending.canUndo)
        var scheduled = review; scheduled["status"] = "sending_scheduled"; scheduled["result"] = ["undoUntil": 104.0]
        let counting = GoogleModel.emailReview(scheduled, now: 100); precondition(!counting.canSend && counting.canUndo && counting.undoLeft == 4)
        precondition(!GoogleModel.emailReview(scheduled, now: 105).canUndo)
        var draft = action("mail send done"); draft["tool"] = "create_draft"; draft["result"] = ["draftId": "d1"]
        precondition(GoogleModel.emailReview(draft, now: 0).message == "Draft created in Gmail.", "a created draft is never called sent")
        let done = GoogleModel.emailReview(action("mail send done"), now: 0); precondition(done.message == "Sent." && done.openUrl != nil)
        var unknown = action("mail send two approved"); unknown["status"] = "unknown"; unknown["result"] = ["message": "The connection dropped."]
        let uncertain = GoogleModel.emailReview(unknown, now: 0); precondition(uncertain.canCheck && !uncertain.canSend && uncertain.message.contains("will not be sent again automatically"))
        precondition(GoogleModel.emailReview(action("mail send undone"), now: 0).message == "Cancelled. Nothing was sent.")
        precondition(action("mail send checked")["status"] as? String == "succeeded" && (action("mail send checked")["result"] as! [String: Any])["reconciled"] as? Bool == true)
        precondition(code("mail invalid email") == "invalid_email" && code("mail account choice") == "account_selection_required" && response("mail unsupported")["status"] as? String == "unsupported")
        // Mail and chat shapes.
        let list = response("mail check")["card"] as! [String: Any]; precondition(list["kind"] as? String == "mail_list")
        let thread = (list["threads"] as! [[String: Any]])[0]; precondition(!((thread["subject"] as? String) ?? "").isEmpty && thread["unread"] as? Bool == true)
        precondition((response("mail read")["card"] as! [String: Any])["kind"] as? String == "mail_thread")
        precondition(((response("mail recipients")["card"] as! [String: Any])["candidates"] as! [[String: Any]])[0]["email"] as? String == "alex.kim@example.test")
        precondition((response("chat read")["card"] as! [String: Any])["kind"] as? String == "chat_messages")
        let chat = (action("chat send review")["preview"] as! [String: Any])["chatPreview"] as! [String: Any]
        precondition(chat["conversation"] as? String == "Design" && chat["text"] as? String == "Running ten minutes late." && code("chat send unknown space") == "conversation_unknown" && action("chat send done")["status"] as? String == "succeeded")
        let notice = response("status")["disclosure"] as! [String: Any]
        precondition(notice["version"] as? String == "google_disclosure_v1" && (notice["text"] as! String).contains("never sends an email"))
        // The session record is verbatim, in memory, and clears at the end.
        var record = SessionRecord(); record.input("Find "); record.input("coffee near me"); record.endTurn(); record.output("There are two "); record.output("cafés nearby."); record.card("Places")
        precondition(record.entries.map { "\($0.role):\($0.text)" } == ["user:Find coffee near me", "orbit:There are two cafés nearby.", "card:Places"])
        record.clear(); precondition(record.entries.isEmpty)
        // File previews (shared/fixtures/file-preview-contract.json): kinds, names, Google-only open links, backend error messages.
        let previewSteps = load("shared/fixtures/file-preview-contract.json")["steps"] as! [[String: Any]]
        func previewStep(_ name: String) -> [String: Any] { previewSteps.first { $0["name"] as? String == name }! }
        func previewOf(_ name: String) -> GoogleModel.FilePreview { GoogleModel.filePreview((previewStep(name)["response"] as! [String: Any])["preview"])! }
        let image = previewOf("image preview"), googleDoc = previewOf("google doc preview"), office = previewOf("office preview"), markdown = previewOf("markdown preview"), svg = previewOf("svg preview"), gmailPdf = previewOf("gmail octet-stream pdf")
        precondition(image.kind == "image" && image.name == "photo.png" && image.openUrl?.host == "drive.google.com" && GoogleModel.fileDetail(image) == "Image · 70 B")
        precondition(googleDoc.kind == "pdf" && googleDoc.size == nil && googleDoc.openUrl?.host == "docs.google.com" && GoogleModel.fileDetail(googleDoc) == "Document")
        precondition(office.kind == "pdf" && office.name == "Report.docx" && GoogleModel.fileDetail(office) == "Document · 2.0 KB")
        precondition(markdown.kind == "doc" && svg.kind == "other" && GoogleModel.fileOpenLabel(svg.source) == "Open in Google Drive")
        precondition(gmailPdf.kind == "pdf" && gmailPdf.source == "gmail" && GoogleModel.fileOpenLabel(gmailPdf.source) == "Open in Gmail" && gmailPdf.openUrl?.host == "mail.google.com" && GoogleModel.fileDetail(gmailPdf) == "PDF · 44 B")
        precondition(GoogleModel.fileSizeLabel(2 * 1_048_576) == "2.0 MB" && GoogleModel.fileSizeLabel(nil) == nil)
        for name in ["image preview", "google doc preview", "office preview", "markdown preview", "svg preview", "gmail html preview", "gmail octet-stream pdf"] { precondition(GoogleModel.previewKinds.contains(previewOf(name).kind), name) }
        precondition(GoogleModel.filePreview(["previewId": "x", "kind": "weird", "openUrl": "https://evil.example/x"])?.kind == "other" && GoogleModel.filePreview(["previewId": "x", "openUrl": "https://evil.example/x"])?.openUrl == nil && GoogleModel.filePreview(["kind": "pdf"]) == nil)
        for name in ["svg content refused", "too large", "missing attachment", "other user's preview"] {
            let step = previewStep(name), message = ((step["response"] as! [String: Any])["detail"] as! [String: Any])["message"] as! String
            precondition(GoogleModel.previewError(status: step["status"] as! Int, body: step["response"]) == message, name)
        }
        precondition(GoogleModel.previewError(status: 422, body: previewStep("invalid file id")["response"]) == "Orbit couldn't preview this file." && GoogleModel.previewError(status: 415, body: nil).contains("can't preview"))
        let fileView: [String: Any] = ["kind": "file", "previewId": "p1", "name": "photo.png", "mimeType": "image/png"]
        let fileAction: [String: Any] = ["status": "succeeded", "result": ["view": fileView]]
        precondition(GoogleModel.view(of: fileAction)?["kind"] as? String == "file" && GoogleModel.viewTitle(fileView) == "photo.png" && GoogleModel.view(of: ["status": "succeeded", "result": ["view": ["kind": "future"]]]) == nil)
        // R6: sizes, names, kinds and ids of file previews.
        func previewWith(_ extra: [String: Any]) -> GoogleModel.FilePreview? { GoogleModel.filePreview(["previewId": "x"].merging(extra) { $1 }) }
        for (value, expected) in [(0 as Any, 0), (2048, 2048), (2048.0, 2048), (1e15, 1_000_000_000_000_000)] { precondition(previewWith(["size": value])?.size == expected, "size \(value)") }
        for bad: Any in [1e30, 1.5e19, Double.infinity, -Double.infinity, Double.nan, -1, 2.5, true, false, "5", NSNull(), 1e15 + 2] { precondition(previewWith(["size": bad])?.size == nil && previewWith(["size": bad]) != nil, "size dropped \(bad)") }
        precondition(previewWith(["name": "invoice\u{202E}fdp.exe"])?.name == "invoicefdp.exe" && previewWith(["name": "a\u{200B}b\u{2066}c\u{200E}d\u{FEFF}"])?.name == "abcd", "bidi and zero-width characters are stripped from names")
        precondition(previewWith(["name": "\u{202E}\u{200B}"])?.name == "File" && previewWith(["name": 5])?.name == "File", "an unusable name becomes File")
        precondition(previewWith(["kind": 5])?.kind == "other" && previewWith(["kind": "weird"])?.kind == "other" && previewWith(["kind": "pdf"])?.kind == "pdf", "unknown kinds are other")
        for id: Any in [5, true, NSNull(), ["a"], ""] { precondition(GoogleModel.filePreview(["previewId": id, "kind": "pdf"]) == nil, "non-string id refused: \(id)") }
        precondition(GoogleModel.fileSizeLabel(GoogleModel.previewSize(1e30)) == nil, "no size label for a huge size")
        let chipMessage: [String: Any] = ["attachments": ["a.pdf", "b.png"], "files": [["name": "a.pdf", "mimeType": "application/pdf", "size": 100, "messageId": "m1", "attachmentId": "t1"], ["name": "b.png", "mimeType": "image/png", "size": 5, "messageId": "m1", "attachmentId": ""]]]
        precondition(GoogleModel.mailFiles(chipMessage) == [GoogleModel.MailFile(name: "a.pdf", mimeType: "application/pdf", size: 100, messageId: "m1", attachmentId: "t1")] && GoogleModel.mailFiles(["attachments": ["a.pdf"]]).isEmpty)
        precondition(GoogleModel.emptyText(["rows": [], "empty": "No matching files."], "Nothing to show.") == "No matching files." && GoogleModel.emptyText(["rows": []], "Nothing to show.") == "Nothing to show." && GoogleModel.emptyText(["empty": "  "], "No messages.") == "No messages." && GoogleModel.emptyText(["empty": 5], "No messages.") == "No messages.")
        // every decision says how the user made it (docs/features/confirmations.md)
        for via in ["card", "voice", "typed"] { let body = GoogleModel.approvalBody(["digest": "d"], via: via); precondition(body["digest"] as? String == "d" && body["via"] as? String == via && body.count == 2, "Google approval sends via \(via)") }
        print("ORBIT_GOOGLE_CHECK success: Swift replay of the Maps cards, sources and links, the disclosure once per session, only Google Maps links opening, location rounding, tool arguments without approve or send, the email review buttons and Undo countdown, unknown outcomes, mail and chat shapes, and the session record passed.")
    }
}
