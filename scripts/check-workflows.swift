// Compile with the macOS workflow and browser models and run from the repo root:
// swiftc -parse-as-library frontends/macos/Orbit/Features/Workflows/WorkflowModel.swift frontends/macos/Orbit/Features/Browser/BrowserSessionModel.swift scripts/check-workflows.swift -o .cache/check-workflows
import Foundation

@main struct CheckWorkflows {
    static func load(_ path: String) -> [String: Any] {
        (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any]
    }
    static func main() throws {
        let model = try WorkflowModel(contentsOf: URL(fileURLWithPath: "shared/config/workflows.json"))
        let steps = load("shared/fixtures/workflow-contract.json")["steps"] as! [[String: Any]]
        func row(_ name: String) -> [String: Any] { steps.first { $0["name"] as? String == name }! }
        func step(_ name: String) -> [String: Any] { row(name)["response"] as! [String: Any] }
        let privateValues = ["Alice Example", "alice@example.org"]

        // Contract replay: the assistant gets no digest; the card view does.
        let draft = step("draft_from_session"), card = step("draft_card")
        precondition(draft["digest"] == nil && card["digest"] is String && WorkflowModel.modelView(card)["digest"] == nil)
        let described = WorkflowModel.steps((card["definition"] as! [String: Any])["steps"]).map(WorkflowModel.describeStep)
        precondition(described == ["Open https://forms.example/apply", "Fill “Full name”, “Email”, “Cover note”", "click “Submit application”"], "\(described)")
        precondition((card["effects"] as! [[String: Any]]).filter { $0["effect"] as? String == "consequential" }.count == 1)
        let run = step("run_waiting_batch")["run"] as! [String: Any]
        precondition(model.label(run["status"] as? String) == "Needs your approval")
        precondition((run["waiting"] as? [String: Any])?["batch"] is String)
        let batch = step("batch")["actions"] as! [[String: Any]]
        precondition(batch.count == 3 && BrowserSessionModel.describe(batch[0]).hasPrefix("Type “"))
        precondition((step("run_waiting_submit")["waiting"] as? [String: Any])?["path"] as? String == "s3")
        precondition(BrowserSessionModel.describe(step("submit_action")["action"] as! [String: Any]) == "Click button \"Submit application\"")
        precondition((step("answer_private_refused")["detail"] as? [String: Any])?["code"] as? String == "card_only")
        precondition(model.label(step("cancelled")["status"] as? String) == "Cancelled")
        for name in ["draft_from_session", "draft_card", "run_waiting_batch", "run_waiting_submit", "cancelled"] {
            let text = String(data: try JSONSerialization.data(withJSONObject: row(name)), encoding: .utf8)!
            for value in privateValues { precondition(!text.contains(value), "\(name) carries a private value") }
        }

        // The model can't save, approve, choose or reach card-only fields.
        for bad: [String: Any] in [["operation": "save", "draftId": "x"], ["operation": "approve"], ["operation": "choose", "runId": "x"], ["operation": "values"],
                                    ["operation": "run", "workflow": "x", "digest": String(repeating: "f", count: 64)], ["operation": "skip_item"], ["operation": "status", "runId": "../drafts"]] {
            precondition((try? WorkflowModel.request(bad, operationID: "op", timezone: "UTC")) == nil, "model call rejected: \(bad)")
        }
        let start = try WorkflowModel.request(["operation": "run", "workflow": "apply to form", "paramsJson": "{\"cover_note\":\"Hi\"}"], operationID: "op-1", timezone: "Asia/Kolkata")
        precondition(start.path == "/runs/start" && Set(start.body!.keys) == ["workflow", "params", "timezone", "operationId"])
        let update = try WorkflowModel.request(["operation": "update_draft", "draftId": "00000000-0000-4000-8000-000000000001", "changesJson": "[{\"op\":\"set_meta\"}]"], operationID: "op", timezone: "UTC", revision: 4)
        precondition(update.body?["expectedRevision"] as? Int == 4)

        precondition(WorkflowModel.savedResult("client call")["message"] as? String == "Orbit saved “client call” when the user said yes. Tell them in a few words and call nothing else.")
        precondition(WorkflowModel.savedSummary("client call") == "Save the workflow “client call”. They can say “run client call” to use it.")

        // Only local successes are traced.
        precondition(WorkflowModel.traceEvent("show_task_card", ["kind": "note", "title": "t", "body": "b"], ["status": "displayed"])?["capability"] as? String == "cards")
        precondition(WorkflowModel.traceEvent("open_chrome", ["action": "open", "url": "https://notes.example/"], ["status": "opening"])?["capability"] as? String == "device")
        precondition(WorkflowModel.traceEvent("browse_web", ["operation": "navigate"], ["status": "ok"]) == nil)
        precondition(WorkflowModel.traceEvent("show_task_card", ["kind": "note"], ["status": "error"]) == nil)

        // Seeded random property: a request is built iff every key is allowed and the operation is the assistant's.
        var generator = SplitMix(seed: 20261119)
        let keys = WorkflowModel.modelFields + ["digest", "values", "indices", "approve", "expectedRevision"]
        let operations = WorkflowModel.operations + ["save", "approve", "choose", "values", "continue", ""]
        let id = "00000000-0000-4000-8000-000000000001"
        for _ in 0..<500 {
            var chosen = Set(keys.shuffled(using: &generator).prefix(Int.random(in: 1...4, using: &generator))); chosen.insert("operation")
            let operation = operations.randomElement(using: &generator)!
            var args: [String: Any] = [:]
            for key in chosen { args[key] = key == "operation" ? operation : ["draftId", "runId"].contains(key) ? id : key == "changesJson" ? "[{}]" : key == "paramsJson" ? "{}" : key == "outputJson" ? "[]" : "v\(Int.random(in: 0...9, using: &generator))" }
            for key in ["workflow", "name", "draftId", "runId", "path", "param", "ref", "changesJson"] where args[key] == nil { args[key] = key.hasSuffix("Id") ? id : key == "changesJson" ? "[{}]" : "x" }
            let valid = Set(args.keys).isSubset(of: Set(WorkflowModel.modelFields)) && WorkflowModel.operations.contains(operation)
            let result = try? WorkflowModel.request(args, operationID: "op", timezone: "UTC")
            precondition((result != nil) == valid, "\(args)")
            if let body = result?.body { precondition(body["digest"] == nil && body["indices"] == nil && body["values"] == nil) }
        }
        // saving a draft says how the user said yes (docs/features/confirmations.md)
        for via in ["card", "voice", "typed"] { precondition(WorkflowModel.saveBody(digest: "d", via: via) as NSDictionary == ["digest": "d", "via": via] as NSDictionary, "workflow save sends via \(via)") }
        print("ORBIT_WORKFLOWS_CHECK success: Swift contract replay, model cannot save/approve/choose, private values absent from model-facing states, trace rules, and 500 seeded request shapes passed.")
    }
}

struct SplitMix: RandomNumberGenerator {
    var state: UInt64
    init(seed: UInt64) { state = seed }
    mutating func next() -> UInt64 { state &+= 0x9E3779B97F4A7C15; var z = state; z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9; z = (z ^ (z >> 27)) &* 0x94D049BB133111EB; return z ^ (z >> 31) }
}
