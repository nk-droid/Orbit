// Parallel tool calls on macOS (spec: .kiro/specs/parallel-tools): replays shared/fixtures/tool-scheduler.json through the real ToolScheduler and the
// approval-group vectors in shared/fixtures/voice-approval.json through the real ApprovalGroup. From the repo root:
// swiftc -module-cache-path .cache/kiro-checks/mod -parse-as-library frontends/macos/Orbit/Features/Voice/ToolScheduler.swift frontends/macos/Orbit/Features/Voice/ApprovalGroup.swift frontends/macos/Orbit/Features/Notion/NotionModel.swift scripts/check-tool-scheduler.swift -o .cache/kiro-checks/check-tool-scheduler
import Foundation
@main struct CheckToolScheduler {
    static func load(_ path: String) -> [String: Any] { (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any] }
    struct Failure: Error {}
    @MainActor final class Probe { var starts: [String] = []; var running: [ToolClass: Int] = [.parallel: 0, .ordered: 0]; var peak: [ToolClass: Int] = [.parallel: 0, .ordered: 0]; var alive = true }
    @MainActor static func main() async throws {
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
        func member(_ raw: [String: Any]) -> GroupMember {
            GroupMember(source: GroupSource(rawValue: raw["source"] as! String)!, id: raw["id"] as! String, summary: raw["summary"] as! String, targets: raw["targets"] as? [String] ?? [], voice: raw["voice"] as! Bool, tap: raw["tap"] as! Bool, expiresAt: (raw["expiresAt"] as? NSNumber)?.doubleValue)
        }
        let groupCases = group["cases"] as! [[String: Any]]
        for vector in groupCases {
            let name = vector["name"] as! String, expect = vector["expect"] as! [String: Any], fails = Set(vector["fails"] as? [String] ?? [])
            var decided: [(String, String, String)] = []
            let actions = MemberActions(approve: { member, via in if fails.contains(member.id) { throw NSError(domain: "check", code: 1, userInfo: [NSLocalizedDescriptionKey: "review_changed"]) }; decided.append(("approve", member.key, via)) },
                                        reject: { member in decided.append(("reject", member.key, "")) })
            let subject = ApprovalGroup(actions: [.notion: actions, .github: actions, .google: actions], parallel: rules, rules: { voiceRules })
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
            for row in decided where row.0 == "approve" { if entries.first(where: { $0.member.key == row.1 })?.member.voice == false { precondition(row.2 == "card", "members without spoken approval are only approved by a tap") } }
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
        print("ORBIT_MACOS_TOOL_SCHEDULER_CHECK success: \(cases.count) scheduler vectors (parallel lane capped at \(rules.clientCalls), ordered lane in order, request-order responses, dropped late results), \(budget.count + trim.count) budget vectors, \(groupCases.count) approval-group vectors and the group's model annotations.")
    }
}
