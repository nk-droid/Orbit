// Replays shared/fixtures/notion-contract.json through the macOS Notion model and the shared card rules. From the repo root:
// swiftc -module-cache-path .cache/kiro-checks/mod -parse-as-library frontends/macos/Orbit/Features/Notion/NotionModel.swift frontends/macos/Orbit/Features/Cards/CardDeck.swift scripts/check-notion.swift -o .cache/kiro-checks/check-notion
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
    static func main() throws {
        let model = try NotionModel(toolURL: URL(fileURLWithPath: "shared/config/notion-tool.json"), intentsURL: URL(fileURLWithPath: "shared/config/notion-intents.json"), policyURL: URL(fileURLWithPath: "shared/config/notion-tools.json"))
        let steps = load("shared/fixtures/notion-contract.json")["steps"] as! [[String: Any]]
        let replay = Replay(steps: steps, model: model)
        func response(_ name: String) -> [String: Any] { replay.step(name)["response"] as! [String: Any] }
        func action(_ name: String) -> [String: Any] { response(name)["action"] as! [String: Any] }
        let L = model.labels
        // ---- shared config: model fields, no approve-like field, intents ----
        precondition(model.name == "notion" && Set(model.modelFields) == ["operation", "connectionId", "intent", "paramsJson", "toolName", "argumentsJson", "taskId"])
        for forbidden in ["approve", "digest", "typedConfirmation", "confirm", "tier", "token"] { precondition(!model.modelFields.contains(forbidden), forbidden) }
        precondition(model.operations == ["status", "connections", "intent", "tools", "call", "task"])
        precondition(Set(model.intentNames) == ["search", "recent", "page", "comments", "query_database", "create_page", "update_properties", "comment", "trash"])
        // ---- unknown fields, operations and intents are refused before any request ----
        let bad: [[String: Any]] = [["operation": "approve"], ["operation": "intent", "intent": "search", "digest": "x"], ["operation": "intent", "intent": "approve_all"],
                                    ["operation": "call", "toolName": "notion-delete-pages", "typedConfirmation": "x"], ["intent": "search"], ["operation": "intent"],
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
        precondition(prepared["status"] as? String == "review_required" && (prepared["message"] as? String ?? "").contains("approves it there") && prepared["taskId"] as? String == action("comment review")["id"] as? String)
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
        // ---- approval body: the displayed digest, typedConfirmation only for the high tier ----
        let plain = NotionModel.approvalBody(review, typed: "ignored")
        precondition(plain["digest"] as? String == review["digest"] as? String && plain["typedConfirmation"] == nil && plain.count == 1)
        let trash = NotionModel.reviewRow(response("trash review"))!
        precondition(trash["confirmationText"] as? String == "Old spec" && trash["requiresTypedConfirmation"] as? Bool == true && trash["tier"] as? String == "high")
        let high = NotionModel.approvalBody(trash, typed: "Old spec")
        precondition(high["digest"] as? String == trash["digest"] as? String && high["typedConfirmation"] as? String == "Old spec" && high.count == 2)
        let recorded = replay.step("approve trash")["request"] as! [String: Any]
        precondition(Set((recorded["body"] as! [String: Any]).keys) == Set(high.keys), "the approval body has the recorded shape")
        precondition(Set(((replay.step("approve comment")["request"] as! [String: Any])["body"] as! [String: Any]).keys) == Set(plain.keys))
        // ---- typed-confirmation gate: exact text ----
        for typed in ["", "old spec", "Old Spec", "Old", "Old spec!", "Old  spec"] { precondition(!NotionModel.typedConfirmationMatches(trash, typed: typed), "'\(typed)'") }
        precondition(NotionModel.typedConfirmationMatches(trash, typed: "Old spec") && NotionModel.typedConfirmationMatches(trash, typed: "  Old spec\n"))
        precondition(NotionModel.typedConfirmationMatches(review, typed: ""), "no typing is needed below the high tier")
        precondition(model.typedPrompt("Old spec") == "Type “Old spec” to approve")
        // The backend still checks both: a wrong digest and a wrong typed title are refused with their codes.
        precondition(((replay.step("approve with a wrong digest")["response"] as! [String: Any])["detail"] as! [String: Any])["code"] as? String == "review_changed")
        precondition(((replay.step("trash needs the typed title")["response"] as! [String: Any])["detail"] as! [String: Any])["code"] as? String == "typed_confirmation_required")
        precondition(action("approve trash")["status"] as? String == "executing" && action("comment done")["status"] as? String == "succeeded")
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
        precondition(model.tierLabel("write") == "Change" && model.tierLabel("high") == "Needs typed confirmation" && model.statusLabel("pending") == "Waiting for you" && model.statusLabel("unknown") == "Outcome unknown")
        precondition(model.locationLabel("shared") == "Shared or teamspace" && model.locationLabel(nil) == "Sharing unknown")
        let notice = status["disclosure"] as! [String: Any], disclosure = load("shared/config/notion-intents.json")["disclosure"] as! [String: Any]
        precondition(notice["version"] as? String == disclosure["version"] as? String && notice["accepted"] as? Bool == true)
        print("ORBIT_NOTION_CHECK success: Swift replay of \(steps.count) recorded backend steps (allowlist before any request, read cards, review_required for writes, pending reviews that need the user, digest-bound approval body, exact typed confirmation, refusal codes, safe Notion URLs, shared labels).")
    }
}
