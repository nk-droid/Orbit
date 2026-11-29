// Replays shared/fixtures/notion-contract.json through the macOS Notion model and the shared card rules. From the repo root:
// swiftc -module-cache-path .cache/kiro-checks/mod -parse-as-library frontends/macos/Orbit/Features/Cards/RichText.swift frontends/macos/Orbit/Features/Notion/NotionModel.swift frontends/macos/Orbit/Features/Cards/CardDeck.swift frontends/macos/Orbit/Features/Voice/ToolScheduler.swift frontends/macos/Orbit/Features/Voice/ApprovalGroup.swift scripts/check-notion.swift -o .cache/kiro-checks/check-notion
import Foundation
@main struct CheckNotion {
    static func load(_ path: String) -> [String: Any] { (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any] }
    /// The recorded backend, served in order. `tool` does what NotionStore.tool does: allowlist, request body, backend answer, what the model hears.
    final class Replay {
        let steps: [[String: Any]]; let model: NotionModel
        var queue: [String] = []; var requests: [[String: Any]] = []
        init(steps: [[String: Any]], model: NotionModel) { self.steps = steps; self.model = model }
        func step(_ name: String) -> [String: Any] { steps.first { $0["name"] as? String == name }! }
        func next() -> (status: Int, response: [String: Any]) { let row = step(queue.removeFirst()); return (row["status"] as! Int, row["response"] as! [String: Any]) }
        func tool(_ args: [String: Any], selected: String = "id-1") -> [String: Any] {
            do {
                let request = try model.checkModelArgs(args)
                requests.append(NotionModel.toolBody(request, selected: selected, operationId: UUID().uuidString.lowercased()))
                let (status, response) = next()
                if status >= 400 { let detail = response["detail"] as! [String: Any]; throw NotionModel.failure(detail["message"] as! String, code: detail["code"] as? String) }
                return NotionModel.modelResult(response)
            } catch { return NotionModel.errorResult(error) }
        }
    }
    @MainActor static func main() async throws {
        ConfirmationRules.shared = ConfirmationRules(load("shared/config/confirmations.json")) // the app reads this from its bundle
        let model = try NotionModel(toolURL: URL(fileURLWithPath: "shared/config/notion-tool.json"), intentsURL: URL(fileURLWithPath: "shared/config/notion-intents.json"), policyURL: URL(fileURLWithPath: "shared/config/notion-tools.json"))
        var steps = load("shared/fixtures/notion-contract.json")["steps"] as! [[String: Any]]
        // The fixture normalises timestamps to a fixed past time; live reviews expire 10 minutes after they're prepared.
        let future = Date().timeIntervalSince1970 + 600
        func live(_ action: [String: Any]) -> [String: Any] { var a = action; if a["status"] as? String == "pending" { a["expiresAt"] = future }; return a }
        steps = steps.map { step in
            var step = step; guard var response = step["response"] as? [String: Any] else { return step }
            if let a = response["action"] as? [String: Any] { response["action"] = live(a) }
            if let rows = response["actions"] as? [[String: Any]] { response["actions"] = rows.map(live) }
            step["response"] = response; return step
        }
        let replay = Replay(steps: steps, model: model)
        func response(_ name: String) -> [String: Any] { replay.step(name)["response"] as! [String: Any] }
        func action(_ name: String) -> [String: Any] { response(name)["action"] as! [String: Any] }
        let L = model.labels
        // ---- shared config: model fields, no approve-like field, intents ----
        precondition(model.name == "notion" && Set(model.modelFields) == ["operation", "connectionId", "intent", "paramsJson", "toolName", "argumentsJson", "taskId"])
        for forbidden in ["approve", "digest", "typedConfirmation", "confirm", "tier", "token"] { precondition(!model.modelFields.contains(forbidden), forbidden) }
        precondition(model.operations == ["status", "connections", "intent", "tools", "call", "task"])
        precondition(Set(model.intentNames) == ["search", "recent", "all_pages", "page", "pages", "comments", "query_database", "create_page", "update_properties", "comment", "trash"], "the declaration enum includes all_pages and pages")
        // ---- unknown fields, operations and intents are refused before any request ----
        let bad: [[String: Any]] = [["operation": "approve"], ["operation": "intent", "intent": "search", "digest": "x"], ["operation": "intent", "intent": "approve_all"],
                                    ["operation": "call", "toolName": "notion-delete-pages", "typedConfirmation": "x"], ["operation": "intent", "intent": "comment", "via": "voice"], ["intent": "search"], ["operation": "intent"],
                                    ["operation": "call", "toolName": 5], ["operation": "call", "argumentsJson": "nope"]]
        for args in bad { precondition(replay.tool(args)["status"] as? String == "error", "\(args)") }
        precondition(replay.requests.isEmpty, "refused arguments never produce a request")
        do { _ = try model.checkModelArgs(["operation": "call", "argumentsJson": "[1]"]); preconditionFailure("accepted an array") } catch { precondition(error.localizedDescription.contains("JSON object")) }
        let checked = try model.checkModelArgs(["operation": "intent", "intent": "search", "paramsJson": "{\"query\":\"plan\"}", "connectionId": "id-9"])
        precondition(checked.params["query"] as? String == "plan" && NotionModel.toolBody(checked, selected: "id-1", operationId: "op")["connectionId"] as? String == "id-9", "an explicit connectionId wins")
        let recent = try model.checkModelArgs(["operation": "intent", "intent": "recent"])
        precondition(NotionModel.toolBody(recent, selected: "id-1", operationId: "op")["connectionId"] as? String == "id-1", "the selected workspace is sent explicitly")
        // ---- status and pending reviews ----
        let status = response("status connected"), connection = (status["connections"] as! [[String: Any]])[0]
        precondition(connection["workspaceName"] as? String == "Acme" && connection["status"] as? String == "connected" && status["configured"] as? Bool == true)
        let pendingRows = response("pending actions")["actions"] as! [[String: Any]]
        let pendingCard = NotionModel.reviewRow(["action": pendingRows[0]])
        precondition(pendingCard != nil && pendingCard?["status"] as? String == "pending", "pending reviews from the backend become review cards on every device")
        precondition(NotionModel.reviewRow(["action": action("search")]) == nil, "a read action is not a review card")
        // ---- reads become cards ----
        replay.queue = ["search"]
        let searched = replay.tool(["operation": "intent", "intent": "search", "paramsJson": "{\"query\":\"plan\"}"])
        precondition(searched["card"] != nil && replay.requests.last?["connectionId"] as? String == "id-1" && replay.requests.last?["operationId"] is String)
        let list = NotionModel.cardPresentation(response("search"))!
        precondition(list.kind == "notion_list" && list.title == "Notion search" && ((list.data["items"] as! [[String: Any]])[0]["title"] as? String) == "Launch plan" && list.data["workspace"] as? String == "Acme")
        precondition(NotionModel.pathText(((list.data["items"] as! [[String: Any]])[0])["path"]) == "Engineering")
        let page = NotionModel.cardPresentation(response("page"))!
        precondition(page.kind == "notion_page" && page.title == "Launch plan" && page.data["markdown"] is String)
        precondition(NotionModel.cardPresentation(response("recent rate limited")) == nil, "a failed read has no card")
        replay.queue = ["recent rate limited"]
        precondition(replay.tool(["operation": "intent", "intent": "recent"])["code"] as? String == "rate_limited", "rate limits surface")
        replay.queue = ["invalid params"]
        let invalid = replay.tool(["operation": "intent", "intent": "search", "paramsJson": "{\"query\":\"x\",\"secret\":\"y\"}"])
        precondition(invalid["status"] as? String == "error" && invalid["code"] as? String == "invalid_params")
        // ---- writes are reviews: the model gets review_required, never a success ----
        replay.queue = ["comment review"]
        let prepared = replay.tool(["operation": "intent", "intent": "comment", "paramsJson": "{\"pageId\":\"x\",\"text\":\"Copy is final\"}"])
        precondition(prepared["status"] as? String == "review_required" && prepared["message"] as? String == ConfirmationRules.shared.message && (prepared["approvalPrompt"] as? String ?? "").hasSuffix("Say yes or no.") && prepared["taskId"] as? String == action("comment review")["id"] as? String)
        precondition((prepared["approvalPrompt"] as? String ?? "").hasSuffix("Should I go ahead? Say yes or no."), "the model gets the question to ask")
        precondition(prepared["digest"] == nil && prepared["arguments"] == nil, "the model does not get the digest")
        let review = NotionModel.reviewRow(response("comment review"))!
        precondition(NotionModel.reviewTitle(review) == "Notion change" && NotionModel.reviewTitle(NotionModel.reviewRow(response("trash review"))!) == "Notion change · confirm")
        precondition(NotionModel.reviewSource(review) == "Notion · Work · Acme", "review card order: source line first")
        // A pending (or unknown) review needs the user, from the shared card config; the assistant can't close it.
        let cardConfig = load("shared/config/card-tool.json")["manageCards"] as! [String: Any]
        let rules = try JSONDecoder().decode([String: CardRules.Rule].self, from: JSONSerialization.data(withJSONObject: cardConfig["attention"]!))
        precondition(CardRules.needsAttention(rules, kind: "notion_review", status: "pending", submitted: false) && CardRules.needsAttention(rules, kind: "notion_review", status: "unknown", submitted: false))
        for done in ["succeeded", "failed", "cancelled", "expired", "executing"] { precondition(!CardRules.needsAttention(rules, kind: "notion_review", status: done, submitted: false), done) }
        var deck = CardDeck(); _ = deck.add(DeckCard(id: "notion:\(review["id"] as! String)", attention: true, trusted: true), explicit: true)
        precondition(deck.close("notion:\(review["id"] as! String)", by: .model).result == "needs_user", "the assistant cannot close a pending review")
        // ---- approval body: the displayed digest and how the user said yes; no typed confirmation any more ----
        for via in ["card", "voice", "typed"] {
            let body = NotionModel.approvalBody(review, via: via)
            precondition(body["digest"] as? String == review["digest"] as? String && body["via"] as? String == via && body.count == 2 && body["typedConfirmation"] == nil)
        }
        let trash = NotionModel.reviewRow(response("trash review"))!
        precondition(trash["tier"] as? String == "high" && trash["confirmationText"] == nil && trash["requiresTypedConfirmation"] == nil)
        precondition((trash["approvalPrompt"] as? String ?? "").contains("“Old spec”"), "the trash prompt names the page")
        for name in ["approve comment", "approve trash by voice"] {
            let recorded = replay.step(name)["request"] as! [String: Any], body = recorded["body"] as! [String: Any]
            precondition(Set(body.keys) == ["digest", "via"], name)
        }
        precondition(((replay.step("approve comment")["request"] as! [String: Any])["body"] as! [String: Any])["via"] as? String == "typed")
        precondition(((replay.step("approve trash by voice")["request"] as! [String: Any])["body"] as! [String: Any])["via"] as? String == "voice")
        precondition(model.approvedViaLabel("card") == "Approved on the card" && model.approvedViaLabel("voice") == "Approved by voice" && model.approvedViaLabel("typed") == "Approved by typed reply")
        precondition(model.label("voiceHint") == "Say yes or no, or use the buttons.")
        // ---- the shared yes/no matcher: every vector in shared/fixtures/voice-approval.json ----
        let voiceRules = model.voiceApproval
        precondition(voiceRules.maxWords == 6 && !voiceRules.yes.isEmpty && !voiceRules.no.isEmpty)
        let vectors = load("shared/fixtures/voice-approval.json")["vectors"] as! [[String: Any]]
        for vector in vectors { precondition(voiceRules.decide(vector["text"] as! String) == vector["expect"] as? String, "\(vector)") }
        // ---- UserAnswer: a turn of speech is heard once, at a boundary; typed is heard as typed; reset forgets ----
        var heardCalls: [(String, String)] = []
        let answer = UserAnswer { text, via in heardCalls.append((text, via)); return text == "ok" ? "yes" : nil }
        answer.speech(" ye"); answer.speech("s"); await answer.boundary(); await answer.boundary()
        precondition(heardCalls.count == 1 && heardCalls[0] == ("yes", "voice"), "a turn of speech is heard once, when it is complete")
        answer.speech("no"); answer.reset(); await answer.boundary(); let typedOutcome = await answer.typed("ok")
        precondition(typedOutcome == "yes", "a typed answer says what it decided")
        precondition(heardCalls.count == 2 && heardCalls[1] == ("ok", "typed"), "a stopped session forgets half-heard speech")
        // ---- the approval group as NotionStore uses it: only reviews the assistant prepared, only a short yes or no, only once ----
        var sent: [String] = []
        var reviews: [String: [String: Any]] = [:]
        let parallel = ParallelRules(load("shared/config/parallel.json"))
        let notionActions = MemberActions(approve: { member, via in
            guard let row = reviews[member.id] else { throw NotionModel.failure("This review is no longer on this device.") }
            let body = NotionModel.approvalBody(row, via: via); sent.append("approve \(member.id) \(body["via"] as! String) \(body["digest"] as! String)")
        }, reject: { member, via in sent.append("cancel \(member.id) \(via)") })
        let gate = ApprovalGroup(actions: [.notion: notionActions], parallel: parallel, rules: { voiceRules })
        func ask(_ row: [String: Any]) { reviews[row["id"] as! String] = row; gate.add(NotionModel.groupMember(row)) }
        let heard1 = await gate.hear("yes", via: "voice"); precondition(heard1 == nil && sent.isEmpty, "nothing asked, nothing decided")
        let askedReview = NotionModel.pendingReview(response("comment review"))!
        let askedMember = NotionModel.groupMember(askedReview)
        precondition(askedMember.voice && askedMember.tap && askedMember.summary == (askedReview["preview"] as! [String: Any])["summary"] as? String && askedMember.source == .notion, "a Notion review accepts a spoken answer and a tap")
        ask(askedReview)
        let heard2 = await gate.hear("what does it change?", via: "voice"); precondition(heard2 == nil && sent.isEmpty, "a question decides nothing and sends no request")
        let heard3 = await gate.hear("yes but put it under projects instead please", via: "voice"); precondition(heard3 == nil && sent.isEmpty, "a long answer decides nothing")
        let heard4 = await gate.hear("Yes, go ahead.", via: "typed"); precondition(heard4 == "yes" && sent == ["approve \(askedReview["id"] as! String) typed \(askedReview["digest"] as! String)"], "a typed yes approves with via typed and the card's digest")
        let heard5 = await gate.hear("yes", via: "voice"); precondition(heard5 == nil && sent.count == 1, "a second yes decides nothing")
        let trashReview = NotionModel.pendingReview(response("trash review"))!
        ask(trashReview)
        precondition((trashReview["approvalPrompt"] as? String ?? "").contains("“Old spec”") && gate.prompt() == nil, "one review keeps its own question")
        let heard6 = await gate.hear("yeah", via: "voice"); precondition(heard6 == "yes" && sent.last?.contains(" voice ") == true && !sent.last!.contains("typedConfirmation"), "a spoken yeah approves by voice")
        let stale = NotionModel.pendingReview(response("comment review"))!
        gate.clear(); ask(stale)
        let heard7 = await gate.hear("no, don't", via: "voice"); precondition(heard7 == "no" && sent.last == "cancel \(stale["id"] as! String) voice", "no, don't cancels with via voice")
        gate.clear(); ask(stale); gate.settle(.notion, stale["id"] as! String, status: "cancelled")
        let before = sent.count
        let heardX = await gate.hear("yes", via: "voice"); precondition(heardX == nil && sent.count == before, "a review decided elsewhere is no longer asked about")
        var expired = stale; expired["expiresAt"] = 1700000000; gate.clear(); ask(expired)
        let heard8 = await gate.hear("yes", via: "voice"); precondition(heard8 == "expired" && sent.count == before && gate.reply(for: heard8) == ConfirmationRules.shared.replies["expired"], "an expired review is not approved, and the user is told")
        // ---- several pages in one call (spec: parallel-tools §4.4) ----
        replay.queue = ["all pages"]
        let everything = replay.tool(["operation": "intent", "intent": "all_pages"])
        let everyItem = (everything["card"] as? [String: Any])?["items"] as? [[String: Any]] ?? []
        precondition(replay.requests.last?["intent"] as? String == "all_pages" && everyItem.count >= 2 && everyItem.allSatisfy { ($0["id"] as? String)?.isEmpty == false && $0["section"] is String }, "all_pages: every page with an ID and its section, no query")
        precondition(NotionModel.cardPresentation(response("all pages"))?.title == "All your Notion pages" && L["allPagesTitle"] as? String == "All your Notion pages", "the all-pages card title")
        replay.queue = ["pages in parallel"]
        let pages = replay.tool(["operation": "intent", "intent": "pages", "paramsJson": "{\"pageIds\":[\"a\",\"b\",\"c\"]}"])
        let pagesCard = pages["card"] as! [String: Any], pageItems = pagesCard["items"] as! [[String: Any]]
        precondition(pagesCard["kind"] as? String == "notion_pages" && pageItems.map { $0["status"] as? String ?? "" } == ["succeeded", "succeeded", "failed"], "three pages, the missing one failed")
        precondition((replay.requests.last?["params"] as? [String: Any])?["pageIds"] as? [String] == ["a", "b", "c"] && replay.requests.last?["intent"] as? String == "pages")
        let shownPages = NotionModel.cardPresentation(response("pages in parallel"), pagesTitle: model.label("pagesTitle"))!
        precondition(shownPages.kind == "notion_pages" && shownPages.title == "\(L["pagesTitle"] as! String) (3)" && (shownPages.data["items"] as! [[String: Any]]).map { $0["title"] as? String ?? "" }.prefix(2) == ["Launch plan", "Roadmap"], "Notion pages (3), one section per page")
        precondition(!(L["pageFailed"] as? String ?? "").isEmpty && model.label("pageFailed") == L["pageFailed"] as? String, "the failed section's label")
        for item in pageItems where item["status"] as? String == "succeeded" { precondition(model.safeNotionURL(item["url"]) != nil, "Open in Notion for each page") }
        replay.queue = ["pages over the limit"]
        let over = replay.tool(["operation": "intent", "intent": "pages", "paramsJson": "{\"pageIds\":[" + (0..<11).map { "\"p\($0)\"" }.joined(separator: ",") + "]}"])
        precondition(over["status"] as? String == "error" && over["code"] as? String == "invalid_params", "more than 10 pages is refused")
        // ---- three changes prepared in one turn, decided by one spoken yes, each with its own digest ----
        _ = await gate.hear("show me the comments", via: "voice") // the user's next turn seals the old group
        gate.clear(); sent = []
        var grouped: [[String: Any]] = []
        for name in ["group review 1", "group review 2", "group review 3"] {
            replay.queue = [name]
            let result = replay.tool(["operation": "intent", "intent": "comment", "paramsJson": "{\"pageId\":\"x\",\"text\":\"Shipped\"}"])
            precondition(result["status"] as? String == "review_required", name)
            ask(NotionModel.pendingReview(response(name))!); grouped.append(result)
        }
        let groupQuestion = gate.prompt() ?? ""
        precondition(groupQuestion.hasPrefix("3 changes are ready: ") && groupQuestion.contains("“Launch plan”") && groupQuestion.contains("“Old spec”") && groupQuestion.contains("“Roadmap”") && groupQuestion.hasSuffix(". Should I go ahead with all 3? Say yes or no."), groupQuestion)
        var modelCopy = grouped.map { (name: "notion", output: $0) }; gate.annotate(&modelCopy)
        precondition(modelCopy.last?.output["groupPrompt"] as? String == groupQuestion && modelCopy.allSatisfy { $0.output["approvalPrompt"] == nil && $0.output["groupSize"] as? Int == 3 }, "the last change carries the group's question")
        // The Pending changes card needs the user while any member is pending; the assistant can't close it.
        precondition(CardRules.needsAttention(rules, kind: "pending_changes", status: "pending", submitted: false) && !CardRules.needsAttention(rules, kind: "pending_changes", status: "done", submitted: false))
        var groupDeck = CardDeck(); _ = groupDeck.add(DeckCard(id: "group:\(gate.view().id)", attention: true, trusted: true), explicit: true)
        precondition(groupDeck.close("group:\(gate.view().id)", by: .model).result == "needs_user", "the assistant cannot close the Pending changes card")
        let yes = await gate.hear("yes", via: "voice")
        let recordedApprovals = ["group approve 1", "group approve 2", "group approve 3"].map { replay.step($0)["request"] as! [String: Any] }
        let expectedSent = recordedApprovals.map { request -> String in
            let id = (request["path"] as! String).components(separatedBy: "/")[4], body = request["body"] as! [String: Any]
            return "approve \(id) \(body["via"] as! String) \(body["digest"] as! String)"
        }
        precondition(yes == "yes" && sent.sorted() == expectedSent.sorted() && Set(sent).count == 3, "one yes approves all three, each with its own digest, via voice: \(sent)")
        precondition(Set(grouped.map { $0["taskId"] as! String }) == Set(recordedApprovals.map { ($0["path"] as! String).components(separatedBy: "/")[4] }))
        precondition(gate.view().entries.allSatisfy { $0.state == .approved })
        for name in ["group done 1", "group done 2", "group done 3"] { precondition(action(name)["status"] as? String == "succeeded", name) }
        // The backend still checks the digest.
        precondition(((replay.step("approve with a wrong digest")["response"] as! [String: Any])["detail"] as! [String: Any])["code"] as? String == "review_changed")
        precondition(action("approve trash by voice")["status"] as? String == "executing" && action("comment done")["status"] as? String == "succeeded")
        // ---- refusals surface and are not retried ----
        for (name, args, code) in [("blocked tool", ["operation": "call", "toolName": "notion-create-file-upload", "argumentsJson": "{}"], "unsupported_in_orbit"),
                                   ("backend-only field", ["operation": "call", "toolName": "notion-delete-pages", "argumentsJson": "{\"page_ids\":[\"x\"],\"user_confirmed\":true}"], "backend_only_argument"),
                                   ("read-only refuses changes", ["operation": "intent", "intent": "comment", "paramsJson": "{\"pageId\":\"x\",\"text\":\"x\"}"], "read_only_connection"),
                                   ("two workspaces need a choice", ["operation": "intent", "intent": "recent"], "account_selection_required")] as [(String, [String: Any], String)] {
            replay.queue = [name]; let before = replay.requests.count
            let result = replay.tool(args, selected: name == "two workspaces need a choice" ? "" : "id-1")
            precondition(result["status"] as? String == "error" && result["code"] as? String == code && replay.requests.count == before + 1 && replay.queue.isEmpty, name)
            precondition(!(result["error"] as? String ?? "").isEmpty, name)
        }
        precondition(replay.requests.last?["connectionId"] == nil, "with no selected workspace no connectionId is guessed")
        // ---- URLs ----
        precondition(model.safeNotionURL("https://www.notion.so/x") != nil && model.safeNotionURL("https://notion.so/x") != nil && model.safeNotionURL("https://www.notion.so:443/x") != nil)
        for url in ["http://www.notion.so/x", "https://notion.so.evil.test/a", "https://www.notion.so.evil.test/a", "https://evil.test/www.notion.so", "https://a:b@www.notion.so/", "https://www.notion.so:8443/x",
                    "https://www.notion.site/x", "javascript:alert(1)", "", "not a url", "https://www.notion.so@evil.test/"] { precondition(model.safeNotionURL(url) == nil, url) }
        precondition(model.safeNotionURL(nil) == nil && model.safeNotionURL(5) == nil)
        for item in (response("search")["card"] as! [String: Any])["items"] as! [[String: Any]] { precondition(model.safeNotionURL(item["url"]) != nil, "recorded links open") }
        precondition(NotionModel.safeAuthorizationURL("https://mcp.notion.com/authorize?x=1") != nil && NotionModel.safeAuthorizationURL("https://www.notion.com/a") != nil)
        for url in ["https://mcp.notion.test/authorize", "http://mcp.notion.com/a", "https://notion.com.evil.test/a", "https://evil.test/.notion.com", "https://u:p@mcp.notion.com/a"] { precondition(NotionModel.safeAuthorizationURL(url) == nil, url) }
        precondition(NotionModel.safeAuthorizationURL(response("connect")["authorizationUrl"]) == nil, "the recorded test host is not a Notion host")
        // ---- labels come from notion-intents.json ----
        for key in ["connect", "disconnect", "check", "readOnly", "saveLabel", "reconnect", "approve", "reject", "pendingNote", "untrusted", "openInNotion", "checkNotion", "exactArguments", "result"] { precondition(!(L[key] as? String ?? "").isEmpty && model.label(key) == L[key] as? String, key) }
        precondition(model.tierLabel("write") == "Change" && model.tierLabel("high") == "Important change" && model.statusLabel("pending") == "Waiting for you" && model.statusLabel("unknown") == "Outcome unknown")
        precondition(model.locationLabel("shared") == "Shared or teamspace" && model.locationLabel(nil) == "Sharing unknown")
        let notice = status["disclosure"] as! [String: Any], disclosure = load("shared/config/notion-intents.json")["disclosure"] as! [String: Any]
        precondition(notice["version"] as? String == disclosure["version"] as? String && notice["accepted"] as? Bool == true)
        // ---- rich text (spec: rich-text): recorded Notion steps carry render trees; they decode, plan as documents with safe links, and never reach the model ----
        func trees(_ value: Any, _ found: inout [(key: String, doc: RichDoc)]) {
            if let object = value as? [String: Any] {
                for (key, child) in object {
                    if key == "doc" || key == "bodyDoc" { precondition(RichTree.decode(child) != nil, "\(key) is a render tree"); found.append((key, RichTree.decode(child)!)) } else { trees(child, &found) }
                }
            } else if let list = value as? [Any] { list.forEach { trees($0, &found) } }
        }
        var found: [(key: String, doc: RichDoc)] = []
        for step in steps { trees(step["response"] as Any, &found) }
        precondition(found.count >= 3, "recorded steps carry at least 3 render trees, found \(found.count)")
        precondition(Set(found.map(\.key)).isSuperset(of: ["doc", "bodyDoc"]), "recorded trees cover doc and bodyDoc")
        for (key, doc) in found {
            let plan = RichPlan.build(doc)
            precondition(!plan.blocks.isEmpty, "\(key) plans as a document")
            for run in plan.runs { if let link = run.link { precondition(RichURL.safe(link) == link, "unsafe link target \(link)") } }
            for block in plan.all { if case let .heading(level, _) = block { precondition(level <= 3) }; if case let .ref(ref) = block, ref.kind == "image" { precondition(ref.link == nil) } }
        }
        for step in steps {
            var after: [(key: String, doc: RichDoc)] = []
            trees(withoutDocs(step["response"] as Any), &after)
            precondition(after.isEmpty, "the model's copy of “\(step["name"] ?? "")” still carries a render tree")
        }
        print("ORBIT_NOTION_CHECK success: Swift replay of \(steps.count) recorded backend steps (allowlist before any request, read cards, review_required for writes, pending reviews that need the user, digest-bound approval body, the user\'s own yes/no by voice or typing (shared vectors), pages read in parallel, one yes approving a group of three with their own digests, refusal codes, safe Notion URLs, shared labels).")
    }
}
