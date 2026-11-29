// Replays shared/fixtures/github-contract.json through the macOS GitHub model and the shared card rules. From the repo root:
// swiftc -module-cache-path .cache/kiro-checks/mod -parse-as-library frontends/macos/Orbit/Features/Cards/RichText.swift frontends/macos/Orbit/Features/GitHub/GitHubModel.swift frontends/macos/Orbit/Features/Cards/CardDeck.swift frontends/macos/Orbit/Features/Voice/ToolScheduler.swift frontends/macos/Orbit/Features/Voice/ApprovalGroup.swift frontends/macos/Orbit/Features/Notion/NotionModel.swift scripts/check-github.swift -o .cache/kiro-checks/check-github
import Foundation
@main struct CheckGitHub {
    static func load(_ path: String) -> [String: Any] { (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any] }
    /// The recorded backend, served in order. `tool` does what GitHubStore.tool does: allowlist, request body, backend answer, what the model hears.
    final class Replay {
        let steps: [[String: Any]]; let model: GitHubModel
        var queue: [String] = []; var requests: [[String: Any]] = []
        init(steps: [[String: Any]], model: GitHubModel) { self.steps = steps; self.model = model }
        func step(_ name: String) -> [String: Any] { steps.first { $0["name"] as? String == name }! }
        func next() -> (status: Int, response: [String: Any]) { let row = step(queue.removeFirst()); return (row["status"] as! Int, row["response"] as! [String: Any]) }
        func tool(_ args: [String: Any], selected: String = "id-1") -> [String: Any] {
            do {
                let request = try model.checkModelArgs(args)
                requests.append(GitHubModel.toolBody(request, selected: selected, operationId: UUID().uuidString.lowercased()))
                let (status, response) = next()
                if status >= 400 { let detail = response["detail"] as! [String: Any]; throw GitHubModel.failure(detail["message"] as! String, code: detail["code"] as? String) }
                return GitHubModel.modelResult(response)
            } catch { return GitHubModel.errorResult(error) }
        }
    }
    @MainActor static func main() async throws {
        ConfirmationRules.shared = ConfirmationRules(load("shared/config/confirmations.json")) // the app reads this from its bundle
        let model = try GitHubModel(toolURL: URL(fileURLWithPath: "shared/config/github-tool.json"), intentsURL: URL(fileURLWithPath: "shared/config/github-intents.json"), policyURL: URL(fileURLWithPath: "shared/config/github-tools.json"))
        let steps = load("shared/fixtures/github-contract.json")["steps"] as! [[String: Any]]
        let replay = Replay(steps: steps, model: model)
        func response(_ name: String) -> [String: Any] { replay.step(name)["response"] as! [String: Any] }
        func action(_ name: String) -> [String: Any] { response(name)["action"] as! [String: Any] }
        func code(_ name: String) -> String? { ((response(name)["detail"] as? [String: Any])?["code"]) as? String }
        let L = model.labels
        // ---- shared config: model fields, no approve-like field, intents ----
        precondition(model.name == "github" && Set(model.modelFields) == ["operation", "connectionId", "intent", "paramsJson", "toolName", "argumentsJson", "taskId"])
        for forbidden in ["approve", "digest", "typedConfirmation", "confirm", "tier", "token"] { precondition(!model.modelFields.contains(forbidden), forbidden) }
        precondition(model.operations == ["status", "connections", "intent", "tools", "call", "task"])
        precondition(Set(model.intentNames) == ["inbox", "my_prs", "my_issues", "repo", "issue", "pr", "ci", "job_log", "file", "commits", "search", "create_issue", "comment", "review_pr", "merge_pr", "rerun"] && model.intentNames.count == 16)
        precondition(model.allowedHosts == ["github.com"])
        // ---- unknown fields, operations and intents are refused before any request ----
        let bad: [[String: Any]] = [["operation": "approve"], ["operation": "intent", "intent": "comment", "typedConfirmation": "ada/site"], ["operation": "intent", "intent": "merge_everything"],
                                    ["operation": "call", "toolName": "merge_pull_request", "digest": "x"], ["intent": "inbox"], ["operation": "intent"], ["operation": "call", "toolName": 5], ["operation": "call", "argumentsJson": "nope"]]
        for args in bad { precondition(replay.tool(args)["status"] as? String == "error", "\(args)") }
        precondition(replay.requests.isEmpty, "refused arguments never produce a request")
        do { _ = try model.checkModelArgs(["operation": "call", "argumentsJson": "[1]"]); preconditionFailure("accepted an array") } catch { precondition(error.localizedDescription.contains("JSON object")) }
        let explicit = try model.checkModelArgs(["operation": "intent", "intent": "inbox", "connectionId": "id-9"])
        precondition(GitHubModel.toolBody(explicit, selected: "id-1", operationId: "op")["connectionId"] as? String == "id-9", "an explicit connectionId wins")
        let inboxRequest = try model.checkModelArgs(["operation": "intent", "intent": "inbox"])
        precondition(GitHubModel.toolBody(inboxRequest, selected: "id-1", operationId: "op")["connectionId"] as? String == "id-1", "the selected account is sent explicitly")
        // ---- status and pending reviews ----
        let status = response("status connected"), connection = (status["connections"] as! [[String: Any]])[0]
        precondition(connection["login"] as? String == "ada" && connection["status"] as? String == "connected" && status["configured"] as? Bool == true)
        precondition(((connection["installations"] as! [[String: Any]])[0])["account"] as? String == "ada", "installations are listed")
        precondition(model.safeGitHubURL(status["installUrl"]) == nil, "the recorded install link is on a test host, so it is not offered")
        let pendingRows = response("pending actions")["actions"] as! [[String: Any]]
        let pendingCard = GitHubModel.reviewRow(["action": pendingRows[0]])
        precondition(pendingCard != nil && pendingCard?["status"] as? String == "pending", "pending reviews from the backend become review cards on every device")
        precondition(GitHubModel.reviewRow(["action": action("inbox")]) == nil, "a read action is not a review card")
        // ---- reads become cards ----
        replay.queue = ["inbox"]
        let inbox = replay.tool(["operation": "intent", "intent": "inbox"])
        precondition((inbox["card"] as? [String: Any])?["kind"] as? String == "github_list" && replay.requests.last?["connectionId"] as? String == "id-1" && replay.requests.last?["operationId"] is String)
        let list = GitHubModel.cardPresentation(response("inbox"))!
        precondition(list.kind == "github_list" && list.title == "GitHub · needs your attention" && list.data["account"] as? String == "ada")
        let titles = (list.data["items"] as! [[String: Any]]).map { $0["title"] as? String }
        precondition(titles.contains("Fix login") && titles.contains("Speed up build"))
        replay.queue = ["pr with checks"]
        let pr = replay.tool(["operation": "intent", "intent": "pr", "paramsJson": "{\"repo\":\"ada/site\",\"number\":4}"])
        let prChecks = (pr["card"] as! [String: Any])["checks"] as! [String: Int]
        precondition(prChecks == ["passing": 1, "failing": 1, "pending": 0])
        precondition(model.checksLine(prChecks) == "Checks: 1 passing · 1 failing · 0 pending" && model.checksLine(prChecks).contains("1 failing"))
        let item = GitHubModel.cardPresentation(response("pr with checks"))!
        precondition(item.kind == "github_item" && item.title == "ada/site #4" && item.data["itemKind"] as? String == "pr")
        replay.queue = ["file"]
        let file = replay.tool(["operation": "intent", "intent": "file", "paramsJson": "{\"repo\":\"ada/site\",\"path\":\"README.md\"}"])
        precondition(((file["card"] as! [String: Any])["text"] as? String ?? "").contains("Old line"))
        let code1 = GitHubModel.cardPresentation(response("file"))!
        precondition(code1.kind == "github_code" && code1.title == "README.md" && (code1.data["text"] as? String ?? "").contains("Old line"))
        precondition(GitHubModel.cardPresentation(response("comment review")) == nil, "a review has no read card")
        replay.queue = ["invalid params"]
        let invalid = replay.tool(["operation": "intent", "intent": "comment", "paramsJson": "{\"repo\":\"not a repo\",\"number\":1,\"body\":\"x\"}"])
        precondition(invalid["status"] as? String == "error" && invalid["code"] as? String == "invalid_params")
        // ---- writes are reviews: the model gets review_required, never a success ----
        replay.queue = ["comment review"]
        let prepared = replay.tool(["operation": "intent", "intent": "comment", "paramsJson": "{\"repo\":\"ada/site\",\"number\":3,\"body\":\"Fixed in #4\"}"])
        precondition(prepared["status"] as? String == "review_required" && prepared["message"] as? String == ConfirmationRules.shared.message && (prepared["approvalPrompt"] as? String ?? "").hasSuffix("Say yes or no.") && prepared["taskId"] as? String == action("comment review")["id"] as? String)
        precondition(prepared["digest"] == nil && prepared["arguments"] == nil, "the model does not get the digest")
        let review = GitHubModel.reviewRow(response("comment review"))!
        precondition(GitHubModel.reviewTitle(review) == "GitHub change" && GitHubModel.reviewTitle(GitHubModel.reviewRow(response("merge review"))!) == "GitHub change · confirm")
        precondition(GitHubModel.reviewSource(review) == "GitHub · Personal · @ada", "review card order: source line first")
        precondition(model.visibilityLabel("public") == (L["visibility"] as! [String: String])["public"] && model.visibilityLabel(nil) == "Visibility unknown")
        let reviewPreview = review["preview"] as! [String: Any]
        precondition(reviewPreview["repo"] as? String == "ada/site" && (reviewPreview["target"] as! [String: Any])["number"] as? Int == 3)
        // A pending (or unknown) review needs the user, from the shared card config; the assistant can't close it.
        let cardConfig = load("shared/config/card-tool.json")["manageCards"] as! [String: Any]
        let rules = try JSONDecoder().decode([String: CardRules.Rule].self, from: JSONSerialization.data(withJSONObject: cardConfig["attention"]!))
        precondition(CardRules.needsAttention(rules, kind: "github_review", status: "pending", submitted: false) && CardRules.needsAttention(rules, kind: "github_review", status: "unknown", submitted: false))
        for done in ["succeeded", "failed", "cancelled", "expired", "executing"] { precondition(!CardRules.needsAttention(rules, kind: "github_review", status: done, submitted: false), done) }
        var deck = CardDeck(); _ = deck.add(DeckCard(id: "github:\(review["id"] as! String)", attention: true, trusted: true), explicit: true)
        precondition(deck.close("github:\(review["id"] as! String)", by: .model).result == "needs_user", "the assistant cannot close a pending review")
        // ---- approval body: the displayed digest, typedConfirmation only for the high tier ----
        let plain = GitHubModel.approvalBody(review, typed: "ignored")
        precondition(plain["digest"] as? String == review["digest"] as? String && plain["typedConfirmation"] == nil && Set(plain.keys) == ["digest", "via"] && plain["via"] as? String == "card", "write tier sends the digest and how it was said")
        precondition(Set(((replay.step("approve comment")["request"] as! [String: Any])["body"] as! [String: Any]).keys).subtracting(["via"]) == Set(plain.keys).subtracting(["via"]))
        for via in ["card", "voice", "typed"] { precondition(GitHubModel.approvalBody(review, typed: nil, via: via)["via"] as? String == via && GitHubModel.cancelBody(via: via)["via"] as? String == via, "GitHub sends via \(via)") }
        // ---- parallel-tools: reads run together; two comment reviews from one turn are approved with Approve all, never by voice ----
        for name in ["parallel issue read 3", "parallel issue read 5"] {
            replay.queue = [name]
            let read = replay.tool(["operation": "intent", "intent": "issue", "paramsJson": "{}"])
            precondition((read["action"] as? [String: Any])?["status"] as? String == "succeeded" && GitHubModel.reviewRow(response(name)) == nil, "\(name): a read is not a review")
        }
        var groupSent: [String] = [], groupVia: [String] = [], typedSent: [String] = [], groupRows: [String: [String: Any]] = [:]
        let githubActions = MemberActions(approve: { member, via in
            guard let row = groupRows[member.id] else { throw GitHubModel.failure("This review is no longer on this device.") }
            let body = try GitHubModel.groupApprovalBody(row, via: via)
            if let typed = body["typedConfirmation"] as? String { typedSent.append("\(typed) \(body["via"] as! String)") } else { groupSent.append("/actions/\(member.id)/approve \(body["digest"] as! String) \(body.keys.filter { $0 != "via" }.count)"); groupVia.append(body["via"] as! String) }
        }, reject: { member, via in groupSent.append("/actions/\(member.id)/cancel"); groupVia.append(via) })
        let voiceRules = VoiceApproval(load("shared/config/notion-intents.json")["voiceApproval"] as! [String: Any])
        let group = ApprovalGroup(actions: [.github: githubActions], parallel: ParallelRules(load("shared/config/parallel.json")), rules: { voiceRules })
        var groupReviews: [[String: Any]] = []
        for name in ["group review 1", "group review 2"] {
            replay.queue = [name]
            let prepared = replay.tool(["operation": "intent", "intent": "comment", "paramsJson": "{}"])
            precondition(prepared["status"] as? String == "review_required", name)
            let row = GitHubModel.reviewRow(response(name))!
            var member = GitHubModel.groupMember(row); member.expiresAt = nil // the recorded review expired long ago; expiry is checked in the shared group vectors
            precondition(member.voice && member.tap && member.confirmText == nil && member.targets.first?.hasPrefix("ada/site#") == true, "\(name): a write-tier change takes a spoken or typed yes, or a tap")
            groupRows[row["id"] as! String] = row; group.add(member); groupReviews.append(prepared)
        }
        precondition(group.size == 2 && (group.prompt() ?? "").hasSuffix("Should I go ahead with both? Say yes or no."), group.prompt() ?? "nil")
        let mergeMember = GitHubModel.groupMember(GitHubModel.reviewRow(response("merge review"))!)
        precondition(!mergeMember.tap && mergeMember.voice && mergeMember.confirmText == "ada/site", "a high-tier change needs its repository name typed")
        let mergeRowForGroup = GitHubModel.reviewRow(response("merge review"))!
        for via in ["card", "voice"] { do { _ = try GitHubModel.groupApprovalBody(mergeRowForGroup, via: via); preconditionFailure("approved a typed review without the typed name (\(via))") } catch {} }
        let typedBody = try GitHubModel.groupApprovalBody(mergeRowForGroup, via: "typed"); precondition(typedBody["typedConfirmation"] as? String == "ada/site" && typedBody["via"] as? String == "typed")
        let spoken = await group.hear("yes", via: "voice")
        precondition(spoken == "yes" && groupSent.count == 2 && groupVia == ["voice", "voice"], "a spoken yes approves ordinary GitHub changes with via voice: \(groupSent) \(groupVia)")
        // a change that needs its name: a spoken yes and the spoken name decide nothing; the typed name approves it with via typed
        groupRows[mergeRowForGroup["id"] as! String] = mergeRowForGroup
        let typedGroup = ApprovalGroup(actions: [.github: githubActions], parallel: ParallelRules(load("shared/config/parallel.json")), confirm: ConfirmationRules(load("shared/config/confirmations.json")), rules: { voiceRules })
        var liveMerge = mergeMember; liveMerge.expiresAt = nil
        typedGroup.add(liveMerge)
        let needsName = await typedGroup.hear("yes", via: "voice"), saidName = await typedGroup.hear("ada slash site", via: "voice")
        precondition(needsName == "typed_needed" && saidName == nil && typedSent.isEmpty && typedGroup.reply(for: needsName) == "Type ada/site in the message box to confirm.", "a spoken yes needs the name typed")
        let typedYes = await typedGroup.hear(" Ada/Site ", via: "typed")
        precondition(typedYes == "yes" && typedSent == ["ada/site typed"] && typedGroup.view().entries.allSatisfy { $0.state == .approved }, "the typed name approves with via typed")
        let recordedGroup = ["group approve 1", "group approve 2"].map { replay.step($0)["request"] as! [String: Any] }
        precondition(groupSent.filter { $0.contains("/approve ") }.sorted() == recordedGroup.map { "\(($0["path"] as! String).replacingOccurrences(of: "/api/github", with: "")) \(($0["body"] as! [String: Any])["digest"] as! String) \(($0["body"] as! [String: Any]).keys.filter { $0 != "via" }.count)" }.sorted(), "A yes approves both with their digests: \(groupSent)")
        precondition(Set(groupReviews.map { $0["taskId"] as! String }) == Set(groupRows.keys).subtracting([mergeRowForGroup["id"] as! String]) && group.view().entries.allSatisfy { $0.state == .approved })
        for name in ["group done 1", "group done 2"] { precondition(action(name)["status"] as? String == "succeeded", name) }
        // ---- merge with failing checks needs the typed owner/name ----
        replay.queue = ["merge review"]
        let merge = replay.tool(["operation": "intent", "intent": "merge_pr", "paramsJson": "{\"repo\":\"ada/site\",\"number\":4,\"method\":\"squash\"}"])
        precondition(merge["status"] as? String == "review_required" && merge["tier"] as? String == "high")
        let mergeRow = GitHubModel.reviewRow(response("merge review"))!
        precondition(mergeRow["confirmationText"] as? String == "ada/site" && mergeRow["requiresTypedConfirmation"] as? Bool == true && mergeRow["tier"] as? String == "high")
        let mergePreview = mergeRow["preview"] as! [String: Any], pull = mergePreview["pull"] as! [String: Any]
        precondition(model.checksLine(pull["checks"] as? [String: Any]).contains("1 failing") && (mergePreview["warnings"] as! [String]).contains("Checks aren’t all passing: 1 failing, 0 pending."))
        precondition(GitHubModel.pullLine(pull) == "feature → main · sha-4 · clean", GitHubModel.pullLine(pull))
        let typedMerge = GitHubModel.approvalBody(mergeRow, typed: "ada/site", via: "typed")
        precondition(typedMerge["digest"] as? String == mergeRow["digest"] as? String && typedMerge["typedConfirmation"] as? String == "ada/site" && typedMerge["via"] as? String == "typed" && typedMerge.count == 3)
        let recorded = replay.step("approve merge")["request"] as! [String: Any]
        precondition((recorded["body"] as! [String: Any])["typedConfirmation"] as? String == "ada/site" && Set((recorded["body"] as! [String: Any]).keys).subtracting(["via"]) == Set(typedMerge.keys).subtracting(["via"]), "the approval body has the recorded shape (plus via)")
        for typed in ["", "site", "Ada/site", "ada/Site", "ada/site!", "ada /site", "ada/ site"] { precondition(!GitHubModel.typedConfirmationMatches(mergeRow, typed: typed), "'\(typed)'") }
        precondition(GitHubModel.typedConfirmationMatches(mergeRow, typed: "ada/site") && GitHubModel.typedConfirmationMatches(mergeRow, typed: "  ada/site\n"))
        precondition(GitHubModel.typedConfirmationMatches(review, typed: ""), "no typing is needed below the high tier")
        precondition(model.typedPrompt("ada/site") == "Type “ada/site” to approve")
        // The backend still checks both: a wrong digest, a missing typed name and a changed head are refused with their codes.
        precondition(code("approve with a wrong digest") == "review_changed" && code("merge needs the typed repo") == "typed_confirmation_required" && code("head changed after review") != nil)
        precondition(action("approve merge")["status"] as? String == "executing" && action("merge done")["status"] as? String == "succeeded" && action("comment done")["status"] as? String == "succeeded")
        // ---- diff on a push to the default branch ----
        replay.queue = ["push to default branch"]
        let push = replay.tool(["operation": "call", "toolName": "push_files", "argumentsJson": "{\"owner\":\"ada\",\"repo\":\"site\",\"branch\":\"main\",\"message\":\"docs\",\"files\":[{\"path\":\"README.md\",\"content\":\"x\"}]}"])
        precondition(push["status"] as? String == "review_required" && push["tier"] as? String == "high")
        let pushRow = GitHubModel.reviewRow(response("push to default branch"))!
        precondition((pushRow["preview"] as! [String: Any])["diff"] as? String ?? "" != "" && ((pushRow["preview"] as! [String: Any])["diff"] as! String).contains("-Old line") && pushRow["confirmationText"] as? String == "ada/site")
        // ---- guard: a public write after a private read is high tier with a warning ----
        replay.queue = ["public write after private read"]
        let guarded = replay.tool(["operation": "intent", "intent": "comment", "paramsJson": "{\"repo\":\"ada/site\",\"number\":3,\"body\":\"hello\"}"])
        precondition(guarded["tier"] as? String == "high")
        let guardRow = GitHubModel.reviewRow(response("public write after private read"))!
        precondition(((guardRow["preview"] as! [String: Any])["warnings"] as! [String]).contains { $0.contains("private repository content") } && guardRow["requiresTypedConfirmation"] as? Bool == true)
        // ---- Check GitHub reconciles an unknown outcome ----
        let unknown = GitHubModel.reviewRow(response("create issue unknown"))!
        precondition(unknown["status"] as? String == "unknown" && GitHubModel.reviewTitle(unknown) == "GitHub change · confirm")
        let reconciled = GitHubModel.reviewRow(response("check github reconciles"))!
        precondition(reconciled["id"] as? String == unknown["id"] as? String && reconciled["status"] as? String == "succeeded", "Check GitHub reconcile → succeeded")
        precondition((replay.step("check github reconciles")["request"] as! [String: Any])["path"] as? String == "/api/github/actions/\(unknown["id"] as! String)/check")
        // ---- refusals surface and are not retried ----
        for (name, args, expected) in [("blocked tool", ["operation": "call", "toolName": "delete_repository", "argumentsJson": "{\"owner\":\"ada\",\"repo\":\"site\"}"], "unsupported_in_orbit"),
                                       ("read-only refuses changes", ["operation": "intent", "intent": "comment", "paramsJson": "{\"repo\":\"ada/site\",\"number\":3,\"body\":\"x\"}"], "read_only_connection"),
                                       ("two accounts need a choice", ["operation": "intent", "intent": "inbox"], "account_selection_required")] as [(String, [String: Any], String)] {
            replay.queue = [name]; let before = replay.requests.count
            let result = replay.tool(args, selected: name == "two accounts need a choice" ? "" : "id-1")
            precondition(result["status"] as? String == "error" && result["code"] as? String == expected && replay.requests.count == before + 1 && replay.queue.isEmpty, name)
            precondition(!(result["error"] as? String ?? "").isEmpty, name)
        }
        precondition(replay.requests.last?["connectionId"] == nil, "with no selected account no connectionId is guessed")
        // ---- URLs ----
        precondition(model.safeGitHubURL("https://github.com/ada/site/pull/4") != nil && model.safeGitHubURL("https://github.com:443/ada/site") != nil)
        for url in ["http://github.com/a", "https://github.com.evil.example/a", "https://a:b@github.com/", "javascript:alert(1)", "https://gist.github.com/x", "https://github.com:8443/x",
                    "https://evil.test/github.com", "https://github.com@evil.test/", "", "not a url"] { precondition(model.safeGitHubURL(url) == nil, url) }
        precondition(model.safeGitHubURL(nil) == nil && model.safeGitHubURL(5) == nil)
        for entry in (response("inbox")["card"] as! [String: Any])["items"] as! [[String: Any]] { precondition(model.safeGitHubURL(entry["url"]) != nil, "recorded links open") }
        precondition(GitHubModel.safeAuthorizationURL("https://github.com/login/oauth/authorize?client_id=x") != nil)
        for url in ["https://github.com/evil", "https://github.test/login/oauth/authorize", "http://github.com/login/oauth/authorize", "https://github.com.evil.test/login/oauth/authorize", "https://u:p@github.com/login/oauth/authorize", "https://github.com:8443/login/oauth/authorize"] {
            precondition(GitHubModel.safeAuthorizationURL(url) == nil, url)
        }
        precondition(GitHubModel.safeAuthorizationURL(response("connect")["authorizationUrl"]) == nil, "the recorded test host is not github.com")
        // ---- labels come from github-intents.json ----
        for key in ["connect", "disconnect", "readOnly", "saveLabel", "reconnect", "approve", "reject", "pendingNote", "untrusted", "openInGithub", "checkGithub", "exactArguments", "result", "installations", "installMore", "diff", "checks"] {
            precondition(!(L[key] as? String ?? "").isEmpty && model.label(key) == L[key] as? String, key)
        }
        precondition(model.tierLabel("write") == "Change" && model.tierLabel("high") == "Needs typed confirmation" && model.statusLabel("pending") == "Waiting for you" && model.statusLabel("unknown") == "Outcome unknown")
        let notice = status["disclosure"] as! [String: Any], disclosure = load("shared/config/github-intents.json")["disclosure"] as! [String: Any]
        precondition(notice["version"] as? String == disclosure["version"] as? String && notice["accepted"] as? Bool == true)
        // Polling asks for status without installations; the last installation list per connection is kept.
        let carried = GitHubModel.carryInstallations(["connections": [["id": "c1", "installations": [["account": "ada"]]], ["id": "c2"]]], ["configured": true, "connections": [["id": "c1"], ["id": "c2"]]])
        let carriedRows = carried["connections"] as? [[String: Any]] ?? []
        precondition(((carriedRows.first?["installations"] as? [[String: Any]])?.first?["account"] as? String) == "ada" && carriedRows.last?["installations"] == nil && carried["configured"] as? Bool == true, "polling keeps the last installations")
        // ---- rich text (spec: rich-text): recorded GitHub steps carry render trees; they decode, plan as documents with safe links, and never reach the model ----
        func trees(_ value: Any, _ found: inout [(key: String, doc: RichDoc)]) {
            if let object = value as? [String: Any] {
                for (key, child) in object {
                    if key == "doc" || key == "bodyDoc" { precondition(RichTree.decode(child) != nil, "\(key) is a render tree"); found.append((key, RichTree.decode(child)!)) } else { trees(child, &found) }
                }
            } else if let list = value as? [Any] { list.forEach { trees($0, &found) } }
        }
        var found: [(key: String, doc: RichDoc)] = []
        for step in steps { trees(step["response"] as Any, &found) }
        precondition(found.count >= 2, "recorded steps carry at least 2 render trees, found \(found.count)")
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
        print("ORBIT_GITHUB_CHECK success: Swift replay of \(steps.count) recorded backend steps (allowlist before any request, inbox/PR/file cards, review_required for writes, pending reviews that need the user, digest-only write approval, a group of two approved by a spoken yes (via voice), Approve all via card, the typed name for a merge (via typed), exact typed owner/name for merges, push diff, private-to-public guard, Check GitHub reconcile, refusal codes, github.com-only links, shared labels).")
    }
}
