// Parallel tool calls on macOS (spec: .kiro/specs/parallel-tools): replays shared/fixtures/tool-scheduler.json through the real ToolScheduler and the
// approval-group vectors in shared/fixtures/voice-approval.json through the real ApprovalGroup. From the repo root:
// swiftc -module-cache-path .cache/kiro-checks/mod -parse-as-library frontends/macos/Orbit/Features/Voice/ToolScheduler.swift frontends/macos/Orbit/Features/Voice/ApprovalGroup.swift frontends/macos/Orbit/Features/Notion/NotionModel.swift scripts/check-tool-scheduler.swift -o .cache/kiro-checks/check-tool-scheduler
import Foundation
@main struct CheckToolScheduler {
    static func load(_ path: String) -> [String: Any] { (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any] }
    struct Failure: Error {}
    @MainActor final class Probe { var starts: [String] = []; var running: [ToolClass: Int] = [.parallel: 0, .ordered: 0]; var peak: [ToolClass: Int] = [.parallel: 0, .ordered: 0]; var alive = true }
    @MainActor static func main() async throws {
        ConfirmationRules.shared = ConfirmationRules(load("shared/config/confirmations.json")) // the app reads this from its bundle
        let config = load("shared/config/parallel.json")
        let rules = ParallelRules(config)
        let vectors = load("shared/fixtures/tool-scheduler.json"), approval = load("shared/fixtures/voice-approval.json")
        precondition(rules.clientCalls == config["clientCalls"] as? Int && rules.clientCalls == 4 && rules.batchReads == 3 && rules.groupMax == 10)
        for (name, kind) in config["tools"] as! [String: String] { precondition((ToolScheduler.toolClass(name, rules: rules) == .parallel ? "parallel" : "ordered") == kind, name) }
        precondition(ToolScheduler.toolClass("future_tool", rules: rules) == .ordered && ToolScheduler.toolClass(nil, rules: rules) == .ordered, "parallel is opt-in")
        // ---- scheduler vectors, with real delays of unitMs ----
        let unit = vectors["unitMs"] as! Int
        let cases = vectors["cases"] as! [[String: Any]]
        for vector in cases {
            let name = vector["name"] as! String, calls = vector["calls"] as! [[String: Any]], expect = vector["expect"] as! [String: Any]
            let probe = Probe(), started = Date()
            if let after = vector["switchAfterUnits"] as? Int { Task { @MainActor in try? await Task.sleep(for: .milliseconds(after * unit)); probe.alive = false } }
            let results = await ToolScheduler.run(names: calls.map { $0["name"] as? String }, rules: rules, alive: { probe.alive }, handle: { index -> [String: String] in
                let call = calls[index], id = call["id"] as! String, outcome = call["outcome"] as! String
                if outcome == "cancelled" { return ["id": id, "status": "cancelled"] }
                let kind = ToolScheduler.toolClass(call["name"] as? String, rules: rules)
                probe.starts.append(id); probe.running[kind]! += 1; probe.peak[kind] = max(probe.peak[kind]!, probe.running[kind]!)
                defer { probe.running[kind]! -= 1 }
                try await Task.sleep(for: .milliseconds((call["units"] as! Int) * unit))
                if outcome == "throw" { throw Failure() }
                return ["id": id, "status": outcome == "error" ? "error" : "ok"]
            }, fail: { index, _ in ["id": calls[index]["id"] as! String, "status": "error"] })
            let elapsed = Date().timeIntervalSince(started) * 1000 / Double(unit)
            if expect["dropped"] as? Bool == true { precondition(results == nil, "\(name): late results are dropped"); continue }
            guard let results else { preconditionFailure("\(name): results dropped") }
            precondition(results.map { $0["id"]! } == expect["responses"] as! [String], "\(name): request order \(results)")
            precondition(results.map { $0["status"]! } == expect["statuses"] as! [String], "\(name): statuses \(results)")
            precondition(probe.peak[.parallel] == expect["parallelPeak"] as? Int, "\(name): parallel peak \(probe.peak[.parallel]!)")
            precondition(probe.peak[.ordered]! <= 1, "\(name): ordered calls never overlap")
            let orderedIds = Set(calls.filter { ToolScheduler.toolClass($0["name"] as? String, rules: rules) == .ordered && $0["outcome"] as? String != "cancelled" }.map { $0["id"] as! String })
            precondition(probe.starts.filter { orderedIds.contains($0) } == expect["orderedStarts"] as! [String], "\(name): ordered start order")
            if let max = expect["maxUnits"] as? Int { precondition(elapsed <= Double(max), "\(name): \(String(format: "%.1f", elapsed)) units > \(max)") }
            if let min = expect["minUnits"] as? Int { precondition(elapsed >= Double(min) - 0.5, "\(name): \(String(format: "%.1f", elapsed)) units < \(min)") }
        }
        // ---- batch budget and trimming ----
        let budget = vectors["budget"] as! [[String: Any]], trim = vectors["trim"] as! [[String: Any]]
        for row in budget { precondition(ToolScheduler.budgetedTools(names: row["calls"] as! [String], rules: rules) == Set(row["trimmed"] as! [String]), "budget for \(row["calls"]!)") }
        for row in trim {
            let tool = row["tool"] as! String, length = row["length"] as! Int, expected = row["expectLength"] as! Int
            let value: [String: Any] = ["card": ["markdown": String(repeating: "x", count: length)], "list": [String(repeating: "y", count: length)], "count": 3]
            let trimmed = ToolScheduler.trimForModel(tool, value, rules: rules) as! [String: Any]
            precondition(((trimmed["card"] as! [String: Any])["markdown"] as! String).count == expected && (trimmed["list"] as! [String])[0].count == expected && trimmed["count"] as? Int == 3, "trim \(tool) \(length)")
            if expected != length { precondition(((trimmed["card"] as! [String: Any])["markdown"] as! String).hasSuffix("…") && ((value["card"] as! [String: Any])["markdown"] as! String).count == length, "a copy is cut; the card keeps the full text") }
        }
        // ---- approval groups ----
        let group = approval["group"] as! [String: Any]
        precondition(group["max"] as? Int == rules.groupMax)
        let voiceRules = VoiceApproval(load("shared/config/notion-intents.json")["voiceApproval"] as! [String: Any])
        let confirmations = ConfirmationRules(load("shared/config/confirmations.json"))
        func member(_ raw: [String: Any]) -> GroupMember {
            GroupMember(source: GroupSource(rawValue: raw["source"] as! String)!, id: raw["id"] as! String, summary: raw["summary"] as! String, targets: raw["targets"] as? [String] ?? [], voice: raw["voice"] as! Bool, tap: raw["tap"] as! Bool,
                        expiresAt: (raw["expiresAt"] as? NSNumber)?.doubleValue, confirmText: raw["confirmText"] as? String, ownQuestion: raw["ownQuestion"] as? Bool ?? false)
        }
        // every source in confirmations.json is a group source, and the labels come from the file
        precondition(Set(confirmations.sources.keys) == Set(["notion", "github", "google", "browser", "tasks", "workflow", "memory", "screen", "settings"]) && confirmations.sources.keys.allSatisfy { GroupSource(rawValue: $0) != nil }, "group sources")
        let groupCases = group["cases"] as! [[String: Any]]
        for vector in groupCases {
            let name = vector["name"] as! String, expect = vector["expect"] as! [String: Any], fails = Set(vector["fails"] as? [String] ?? [])
            var decided: [(String, String, String)] = []
            let actions = MemberActions(approve: { member, via in if fails.contains(member.id) { throw NSError(domain: "check", code: 1, userInfo: [NSLocalizedDescriptionKey: "review_changed"]) }; decided.append(("approve", member.key, via)) },
                                        reject: { member, via in decided.append(("reject", member.key, via)) })
            var all: [GroupSource: MemberActions] = [:]
            for source in confirmations.sources.keys { all[GroupSource(rawValue: source)!] = actions }
            let subject = ApprovalGroup(actions: all, parallel: rules, confirm: confirmations, rules: { voiceRules })
            var prompt: String?, decision: String?, heard = false, refused: [String] = []
            for step in vector["steps"] as! [[String: Any]] {
                if let raw = step["add"] as? [String: Any] { let next = member(raw); if !subject.add(next) { refused.append(next.key) }; prompt = subject.prompt() }
                else if step["turn"] != nil { subject.seal() }
                else if let text = step["hear"] as? String { decision = await subject.hear(text, via: step["via"] as! String); heard = true }
                else if step["approveAll"] != nil { await subject.approveAll() }
                else if step["rejectAll"] != nil { await subject.rejectAll() }
            }
            let entries = subject.view().entries
            func keys(_ state: MemberState) -> [String] { entries.filter { $0.state == state }.map(\.member.key) }
            for (state, key) in [(MemberState.approved, "approved"), (.rejected, "rejected"), (.failed, "failed"), (.pending, "pending")] { precondition(keys(state) == expect[key] as! [String], "\(name): \(key) \(keys(state))") }
            if expect.keys.contains("decision") { precondition(heard && decision == expect["decision"] as? String, "\(name): decision \(decision ?? "nil")") }
            if expect.keys.contains("prompt") { precondition(prompt == expect["prompt"] as? String, "\(name): prompt\n  got  \(prompt ?? "nil")\n  want \(expect["prompt"] ?? "nil")") }
            if let members = expect["members"] as? [String] { precondition(entries.map(\.member.key) == members, "\(name): members") }
            if let expected = expect["refused"] as? [String] { precondition(refused == expected, "\(name): refused") }
            if let expected = expect["older"] as? [String] { precondition(subject.older.filter { $0.state == .pending }.map(\.member.key) == expected, "\(name): older \(subject.older.map(\.member.key))") }
            for row in decided where row.0 == "approve" { if entries.first(where: { $0.member.key == row.1 })?.member.voice == false { precondition(row.2 == "card", "members without spoken approval are only approved by a tap") } }
            // a spoken or typed answer reaches the integration with how it arrived; Approve all and Reject all say card
            let steps = vector["steps"] as! [[String: Any]], spoken = Set(steps.compactMap { $0["via"] as? String }), byCard = steps.contains { $0["approveAll"] != nil || $0["rejectAll"] != nil }
            for row in decided { precondition(spoken.contains(row.2) || (byCard && row.2 == "card"), "\(name): via \(row.2)") }
            for failed in entries where failed.state == .failed { precondition(failed.error == "review_changed", "\(name): a failing member keeps its own error") }
        }
        // ---- the model's copy of a group: the last review carries the question, the others say to ask once, no approvalPrompt ----
        let shared = ApprovalGroup(actions: [:], parallel: rules, rules: { voiceRules })
        shared.add(GroupMember(source: .notion, id: "a", summary: "Add a comment to a Notion page.", targets: ["A"], voice: true, tap: true))
        shared.add(GroupMember(source: .github, id: "b", summary: "Comment on issue #3.", targets: ["ada/site#3 Fix login"], voice: false, tap: true))
        var batch: [(name: String, output: [String: Any])] = [("notion", ["status": "review_required", "taskId": "a", "approvalPrompt": "x"]), ("manage_reminders", ["status": "ok"]), ("github", ["status": "review_required", "taskId": "b"])]
        shared.annotate(&batch)
        precondition(batch[2].output["groupPrompt"] as? String == shared.prompt() && batch[2].output["groupSize"] as? Int == 2 && batch[2].output["message"] as? String == rules.groupMessage)
        precondition(batch[0].output["groupPrompt"] == nil && batch[0].output["approvalPrompt"] == nil && batch[0].output["groupSize"] as? Int == 2 && (batch[0].output["message"] as? String ?? "").hasPrefix("Part of a group of changes."))
        precondition(batch[1].output["groupSize"] == nil, "other tools are untouched")
        let alone = ApprovalGroup(actions: [:], parallel: rules, rules: { voiceRules }); alone.add(GroupMember(source: .notion, id: "a", summary: "x", targets: [], voice: true, tap: true))
        var single: [(name: String, output: [String: Any])] = [("notion", ["taskId": "a", "approvalPrompt": "x"])]; alone.annotate(&single)
        precondition(single[0].output["approvalPrompt"] as? String == "x" && single[0].output["groupSize"] == nil, "one review keeps its own question")
        // settle: decided elsewhere; a no-op for pending
        shared.settle(.github, "b", status: "pending"); precondition(shared.view().entries[1].state == .pending)
        shared.settle(.github, "b", status: "succeeded"); shared.settle(.notion, "a", status: "cancelled")
        precondition(shared.view().entries.map(\.state) == [.rejected, .done], "decided elsewhere")
        // labels
        let labels = config["group"] as! [String: Any]
        precondition(rules.groupTitle == labels["title"] as? String && rules.approveAll == "Approve all" && rules.rejectAll == "Reject all" && rules.ownConfirmation == labels["ownConfirmation"] as? String && rules.groupIntro == labels["intro"] as? String && rules.sourceLabel("github") == "GitHub")
        // ---- card commands (confirmations.json phrases) ----
        let phraseVectors = (approval["phrases"] as! [String: Any])["vectors"] as! [[String: Any]]
        for vector in phraseVectors { let text = vector["text"] as! String; precondition(VoiceApproval.cardCommand(text, phrases: confirmations.phrases) == vector["expect"] as? String, "card command for \(text)") }
        precondition(Set(confirmations.phrases.keys) == Set(["approveAll", "rejectAll", "undo", "summarize", "shorter", "friendlier", "continue", "startFresh"]), "every command has phrases")
        // ---- the status lines for an answer that decided nothing, and the sentences the assistant asks ----
        let typedGroup = ApprovalGroup(actions: [:], parallel: rules, confirm: confirmations, rules: { voiceRules })
        typedGroup.add(GroupMember(source: .github, id: "r", summary: "Close an issue.", targets: [], voice: true, tap: false, confirmText: "ada/site"))
        precondition(typedGroup.reply(for: "typed_needed") == "Type ada/site in the message box to confirm." && typedGroup.reply(for: "clarify") == confirmations.replies["clarify"] && typedGroup.reply(for: "expired") == confirmations.replies["expired"] && typedGroup.reply(for: "yes") == nil && typedGroup.reply(for: nil) == nil, "status lines")
        precondition(Confirm.question(typedGroup.members()[0], rules: confirmations) == "Type ada/site in the message box to confirm, or say no to cancel.", "typed question")
        var pendingResult: [String: Any] = ["status": "review_required"]
        Confirm.decorate(&pendingResult, prompt: nil, fallback: GroupMember(source: .google, id: "g", summary: "Create a Calendar event", targets: [], voice: true, tap: true), rules: confirmations)
        precondition(pendingResult["approvalPrompt"] as? String == "Create a Calendar event. Should I go ahead? Say yes or no." && pendingResult["message"] as? String == confirmations.message, "built question and the model's instruction")
        Confirm.decorate(&pendingResult, prompt: "Send this email to ada@example.com? Say yes or no.", fallback: GroupMember(source: .google, id: "g", summary: "x", targets: [], voice: true, tap: true), rules: confirmations)
        precondition(pendingResult["approvalPrompt"] as? String == "Send this email to ada@example.com? Say yes or no.", "the backend's question wins")
        // ---- a member for every kind of review ----
        let calendar = Confirm.google(["id": "g1", "tool": "create_event", "service": "calendar", "preview": ["summary": "Create a Calendar event.", "title": "Standup"], "expiresAt": 5])
        precondition(calendar.source == .google && calendar.voice && calendar.tap && !calendar.ownQuestion && calendar.confirmText == nil && calendar.targets == ["Standup"] && calendar.expiresAt == 5, "google write")
        let send = Confirm.google(["id": "g2", "tool": "gmail.send", "service": "gmail", "preview": ["emailPreview": ["subject": "Lunch"]]])
        precondition(send.ownQuestion && send.voice && !send.tap && send.targets == ["Lunch"], "gmail send has its own question")
        let plain = Confirm.google(["id": "g3", "status": "confirmation_required", "confirmation": ["message": "Send the invite to guests?", "mode": "form", "requestedSchema": ["properties": [String: Any]()]]])
        precondition(plain.voice && !plain.tap && plain.summary == "Send the invite to guests?", "a confirmation without fields takes a yes or no")
        let fields = Confirm.google(["id": "g4", "confirmation": ["message": "Pick a room", "mode": "form", "requestedSchema": ["properties": ["room": ["type": "string"]], "required": ["room"]]]])
        let link = Confirm.google(["id": "g5", "confirmation": ["message": "Finish on Google", "mode": "url", "url": "https://accounts.google.com/x"]])
        precondition(!fields.voice && !link.voice, "a confirmation with required fields or a link stays on its card")
        let action = Confirm.browserAction(["id": "b1", "origin": "https://remoteok.com", "expiresAt": 9], summary: "Click Search")
        precondition(action.source == .browser && action.voice && action.tap && action.targets == ["https://remoteok.com"] && action.summary == "Click Search" && action.expiresAt == 9, "browser action")
        let batch1 = Confirm.browserBatch(["id": "bt"], actions: [["origin": "https://a.example"], ["origin": "https://a.example"]])
        precondition(batch1.id == "batch:bt" && batch1.voice && batch1.summary == "Fill in 2 fields in the Orbit browser.", "browser batch")
        let shots = Confirm.browserScreenshots(["id": "s9"])
        precondition(shots.id == "screenshots:s9" && shots.voice && shots.tap && shots.source == .browser, "browser screenshots")
        let plan = Confirm.task(["id": "t1", "title": "Trip", "approval": ["expiresAt": "2026-11-26T10:00:00Z"]])
        precondition(plan.source == .tasks && plan.voice && plan.targets == ["Trip"] && plan.expiresAt == 1795687200, "task plan \(plan.expiresAt ?? 0)")
        let draft = Confirm.workflowDraft(id: "d1", name: "Job search")
        precondition(draft.source == .workflow && draft.voice && draft.targets == ["Job search"], "workflow draft")
        let fact = Confirm.memory(["id": "m1", "text": "vegetarian"])
        precondition(fact.source == .memory && fact.voice && fact.targets == ["vegetarian"], "memory suggestion")
        let look = Confirm.screen(requestId: "r1", expiresAt: Date(timeIntervalSince1970: 60))
        precondition(look.source == .screen && look.voice && look.expiresAt == 60, "screen access")
        // the assistant's question for a memory, a workflow save and the screen come from confirmations.json
        precondition(confirmations.prompt("memory", ["fact": "vegetarian"]) == "Should I remember that vegetarian? Say yes or no." && confirmations.prompt("workflowSave", ["name": "Job search"]) == "Save this as the workflow “Job search”? Say yes or no.", "prompts")
        // the model hears one approvalGroup for new kinds too
        let mixed = ApprovalGroup(actions: [:], parallel: rules, confirm: confirmations, rules: { voiceRules })
        mixed.add(plan); mixed.add(fact)
        var mixedBatch: [(name: String, output: [String: Any])] = [("manage_tasks", ["status": "ok", "reviewId": "t1", "approvalPrompt": "x"]), ("memory", ["status": "suggested", "reviewId": "m1", "approvalPrompt": "y"])]
        mixed.annotate(&mixedBatch)
        precondition(mixedBatch[1].output["groupPrompt"] as? String == mixed.prompt() && mixedBatch[0].output["groupSize"] as? Int == 2 && mixedBatch[0].output["approvalPrompt"] == nil, "new kinds join the model's group copy")
        // ---- via travels with every decision ----
        for via in ["card", "voice", "typed"] {
            precondition(Confirm.withVia(["digest": "d"], via) as NSDictionary == ["digest": "d", "via": via] as NSDictionary && Confirm.withVia([:], via) as NSDictionary == ["via": via] as NSDictionary, "via \(via)")
            precondition(NotionModel.approvalBody(["digest": "d"], via: via)["via"] as? String == via && NotionModel.cancelBody(via: via)["via"] as? String == via, "Notion sends via \(via)")
        }
        // End by voice (voice-first cards §21): the phrases come from shared/config/voice.json; only the user's own words match.
        let endPhrases = (try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: "shared/config/voice.json"))) as! [String: Any])["endPhrases"] as! [String]
        precondition(!endPhrases.isEmpty)
        for yes in ["Goodbye!", "that's all.", "That’s all.", "  \"Goodbye.\"  ", "BYE   ORBIT?", "End the conversation", "thanks, that's all!"] { precondition(isEndPhrase(yes, phrases: endPhrases), "should end: \(yes)") }
        for no in ["goodbye to my old job", "stop", "", "!", "say goodbye to the team", "that's all folks"] { precondition(!isEndPhrase(no, phrases: endPhrases), "should not end: \(no)") }
        // A long run of quotes around the phrase normalises in linear time (it was quadratic: 200k quotes took seconds).
        let quoted = String(repeating: "\"", count: 200_000) + "goodbye" + String(repeating: "\"", count: 200_000) + "!"
        let normaliseStart = Date()
        precondition(normalizeEndPhrase(quoted) == "goodbye", "quotes around an end phrase are stripped")
        precondition(Date().timeIntervalSince(normaliseStart) < 1.0, "normalizeEndPhrase on 400k quotes took \(Date().timeIntervalSince(normaliseStart)) s")
        precondition(normalizeEndPhrase("  \u{201C}'Hi there!'\u{201D}  ") == "hi there" && normalizeEndPhrase("\"\"") == "", "quotes and trailing marks")
        // ---- outcomes: the model is told once what happened to a review it asked about here ----
        let texts = load("shared/config/confirmations.json")["outcomes"] as! [String: String]
        precondition(Set(texts.keys) == ["done", "failed", "no", "expired", "unknown"] && texts.values.allSatisfy { $0.hasPrefix("[Orbit app] ") && $0.contains("{summary}") })
        let told = ApprovalGroup(parallel: rules); var notes: [OutcomeNote] = []
        told.outcomes.onNote = { notes.append($0) }
        told.outcomes.update(.google, "x", status: "succeeded", summary: "Not asked here."); precondition(notes.isEmpty)
        told.outcomes.track(.google, "a")
        for status in ["pending", "executing", "sending_scheduled"] { told.outcomes.update(.google, "a", status: status, summary: "Add “Meridian review”.") }
        precondition(notes.isEmpty, "only a final outcome is told")
        for _ in 0..<2 { told.outcomes.update(.google, "a", status: "succeeded", summary: "Add “Meridian review”.") }
        precondition(notes.count == 1 && notes[0].speak && notes[0].text == texts["done"]!.replacingOccurrences(of: "{summary}", with: "Add “Meridian review”."), "told once")
        told.outcomes.track(.notion, "b"); told.outcomes.update(.notion, "b", status: "cancelled", summary: "Create a page.")
        precondition(notes.count == 2 && !notes[1].speak && notes[1].text.contains("said no"), "a no is told, not announced")
        told.outcomes.track(.notion, "c"); told.outcomes.update(.notion, "c", status: "failed", summary: "Create a page.", message: "Notion returned an error.")
        precondition(notes[2].speak && notes[2].text.contains("Notion returned an error."))
        told.outcomes.track(.notion, "d"); told.clear(); told.outcomes.update(.notion, "d", status: "succeeded", summary: "x"); precondition(notes.count == 3, "another account is told nothing")
        print("ORBIT_MACOS_TOOL_SCHEDULER_CHECK success: \(cases.count) scheduler vectors (parallel lane capped at \(rules.clientCalls), ordered lane in order, request-order responses, dropped late results), \(budget.count + trim.count) budget vectors, \(groupCases.count) approval-group vectors (every source, typed names, own questions, older and expired reviews), \(phraseVectors.count) card-command vectors, a group member for every kind of review, via on every decision body, and the group's model annotations.")
    }
}
