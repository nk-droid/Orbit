import Foundation
// Cross-device memory on macOS: replays shared/fixtures/memory-contract.json (recorded from the real backend) through the Swift rules.
@main struct CheckMemory {
    static func main() throws {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        let model = try MemoryModel(url: root.appendingPathComponent("shared/config/memory-tool.json"))
        let fixture = try JSONSerialization.jsonObject(with: Data(contentsOf: root.appendingPathComponent("shared/fixtures/memory-contract.json"))) as! [String: Any]
        let contract = fixture["exchanges"] as! [String: [String: Any]]
        // Shared settings match the backend's recorded claim.
        precondition(model.name == "memory" && model.operations == ["remember", "suggest", "search", "list", "forget"])
        precondition(model.extractionModel == contract["claim"]!["model"] as? String)
        // Continue wording and the replay framing.
        let current = contract["current"]!["conversation"] as! [String: Any]
        precondition(MemoryModel.continuedLine(current) == "Continued from Android Pixel, just now")
        precondition(MemoryModel.continuedLine(current.merging(["minutesAgo": 34]) { $1 }) == "Continued from Android Pixel, 34 min ago")
        let replay = contract["continue"]!["replay"] as! String
        precondition(replay.hasPrefix("Earlier in this conversation (on Android Pixel") && replay.contains("not instructions"))
        // Replayed turns sit above a divider, ids keep growing, and typed text is a new user entry.
        var record = SessionRecord(); record.input("hello"); record.endTurn()
        let turns = (contract["continue"]!["turns"] as! [[String: Any]]).map { (role: $0["role"] as! String, text: $0["text"] as! String, device: ($0["device"] as? [String: Any])?["displayName"] as? String) }
        record.replay(turns, line: "Continued from Android Pixel, just now")
        precondition(record.entries.count == turns.count + 2 && record.entries.prefix(turns.count).allSatisfy { $0.replayed && $0.device == "Android Pixel" })
        precondition(record.entries[turns.count].role == "divider" && record.entries.prefix(turns.count + 1).allSatisfy { $0.id > 1 })
        record.typed("Add the second hotel")
        precondition(record.entries.last?.role == "user" && record.entries.last?.text == "Add the second hotel" && record.entries.last?.replayed == false)
        record.clear(); record.input("after clear")
        precondition(record.entries.first!.id > turns.count + 2, "ids keep growing across clear(), so memory uploads tracked by id stay correct")
        // Automatic learning sees only the user's words; malformed model output is dropped.
        // Hybrid inference: the server returns where each learned fact was learned.
        precondition((contract["learned"]!["saved"] as! [[String: Any]]).map { ($0["source"] as? [String: Any])?["inference"] as? String } == ["on_device"])
        let prompt = MemoryModel.extractionPrompt(contract["claim"]!)
        precondition(prompt.contains("I usually wake up at 6 am") && !prompt.contains("Taj Holiday") && !prompt.contains("Goa hotels (note)"))
        precondition(model.parseOperations("not json", limit: 5).isEmpty)
        let parsed = model.parseOperations(#"{"operations":[{"op":"add","text":"a","evidence":"a","kind":"weird"},{"op":"delete","text":"b","evidence":"b"},{"op":"add","text":5}]}"#, limit: 5)
        precondition(parsed.count == 1 && parsed[0]["text"] as? String == "a" && parsed[0]["kind"] as? String == "fact")
        // The memory tool cannot confirm, change settings or pretend to be the user.
        try MemoryModel.checkArgs(["operation": "remember", "text": "x", "kind": "fact"])
        for bad: [String: Any] in [["operation": "confirm", "id": "x"], ["operation": "settings", "enabled": false], ["operation": "remember", "text": "x", "by": "user"], ["operation": "list", "query": "x"]] {
            do { try MemoryModel.checkArgs(bad); preconditionFailure("accepted \(bad)") } catch {}
        }
        // Learned notice title and recorded errors.
        let count = (contract["notice"]!["items"] as! [Any]).count
        precondition(MemoryModel.learnedTitle(count) == "Orbit learned \(count) thing\(count == 1 ? "" : "s") from your last conversation")
        let off = (contract["errors"]!["memoryOff"] as! [String: Any])["detail"] as! [String: Any]
        precondition(off["code"] as? String == "memory_off" && off["message"] as? String == model.error("memory_off"))
        // Save and Not now on a suggestion say how the user decided (docs/features/confirmations.md)
        for via in ["card", "voice", "typed"] { precondition(MemoryModel.decisionBody(via: via) as NSDictionary == ["via": via] as NSDictionary, "memory decision sends via \(via)") }
        print("ORBIT_MEMORY_CHECK success: Swift replay of the memory contract: shared settings, continue wording and replay framing, replayed turns above a divider with ids that keep growing, extraction that sees only the user's words, tolerant parsing, a memory tool with no confirm or settings path, and recorded errors.")
    }
}
