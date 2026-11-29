// Compile with the hybrid model, device time and Google model, and run from the repo root:
// swiftc -parse-as-library frontends/macos/Orbit/Features/Hybrid/HybridTaskModel.swift frontends/macos/Orbit/Features/Reminders/DeviceTime.swift frontends/macos/Orbit/Features/Google/GoogleModel.swift scripts/check-hybrid.swift -o .cache/check-hybrid
import Foundation

@main struct CheckHybrid {
    static func main() throws {
        let model = try HybridTaskModel(contentsOf: URL(fileURLWithPath: "shared/config/hybrid-tasks.json"))
        let fixture = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: "shared/fixtures/hybrid-routing.json"))) as! [String: Any]

        // Routing: every shared vector (requirement 8.2).
        let vectors = fixture["vectors"] as! [[String: Any]]
        for vector in vectors {
            let route = model.route(vector["task"] as! String, platform: vector["platform"] as! String, localReady: vector["localReady"] as! Bool, chars: vector["chars"] as! Int, fallback: vector["fallback"] as! Bool)
            precondition(route == vector["route"] as! String, "\(vector["name"]!): \(route)")
        }

        // Output checks: JSON from Apple's model may come in a code fence; text is trimmed and limited.
        precondition((model.check("workflow_title", "```json\n{\"name\": \"Weekly Groceries\", \"description\": \"Orders groceries.\"}\n```") as? [String: Any])?["name"] as? String == "Weekly Groceries")
        precondition(model.check("workflow_title", "Sure! Here you go") == nil, "non-JSON is invalid")
        precondition(model.check("memory_learning", "{\"facts\": []}", validate: { ($0 as? [String: Any])?["operations"] is [Any] }) == nil, "the task's own validation applies")
        precondition(model.check("card_summary", "  “Sam wants Sunday.”  ") as? String == "Sam wants Sunday.")
        precondition(model.check("card_summary", "   ") == nil)
        precondition((model.check("continue_title", String(repeating: "a", count: 200)) as? String)?.count == 80, "text is limited to maxChars")
        precondition(model.localInstruction("memory_learning", instruction: "Find facts.").contains("\"operations\""), "JSON tasks tell Apple's model the shape")
        precondition(model.framed("x").contains("BEGIN DATA\nx\nEND DATA"))

        // Offline reminder capture: keywords, and validation with the reminder rules (H9–H11).
        precondition(model.isReminderRequest("Remind me to call Mum at 6") && model.isReminderRequest("Don’t let me forget the keys") && !model.isReminderRequest("what's the weather"))
        let zone = TimeZone(identifier: "Europe/London")!, now = DeviceTime.parse("2026-11-21T10:00:00Z")!
        let draft = try OfflineCaptureModel.draft(from: ["isReminder": true, "title": "Call Mum", "dueLocal": "2026-11-21T18:00"], text: "remind me to call Mum at 6 pm", now: now, zone: zone)!
        precondition(draft["title"] as? String == "Call Mum" && draft["dueAt"] as? String == "2026-11-21T18:00:00.000Z" && draft["source"] as? String == "on_device", "\(draft)")
        let relative = try OfflineCaptureModel.draft(from: ["isReminder": true, "title": "Stretch", "delayMinutes": 20], text: "remind me in 20 minutes to stretch", now: now, zone: zone)!
        precondition(relative["dueAt"] as? String == "2026-11-21T10:20:00.000Z")
        // Both times returned: the user's own words decide, so "at 9 tomorrow" never becomes "in 2 hours".
        let both: [String: Any] = ["isReminder": true, "title": "Send scope", "delayMinutes": 120, "dueLocal": "2026-11-22T09:00"]
        let clockTime = try OfflineCaptureModel.draft(from: both, text: "remind me at 9 tomorrow to send the scope", now: now, zone: zone)!
        precondition(clockTime["dueAt"] as? String == "2026-11-22T09:00:00.000Z" && clockTime["delayMinutes"] == nil, "\(clockTime)")
        let spoken = try OfflineCaptureModel.draft(from: both, text: "remind me in 2 hours to send the scope", now: now, zone: zone)!
        precondition(spoken["dueAt"] as? String == "2026-11-21T12:00:00.000Z" && spoken["dueLocal"] == nil, "\(spoken)")
        let notReminder = try OfflineCaptureModel.draft(from: ["isReminder": false], text: "what can you do", now: now, zone: zone)
        precondition(notReminder == nil)
        do { _ = try OfflineCaptureModel.draft(from: ["isReminder": true, "title": "Old", "dueLocal": "2026-11-20T09:00"], text: "remind me yesterday", now: now, zone: zone); preconditionFailure("a past time was accepted") } catch {}
        do { _ = try OfflineCaptureModel.draft(from: ["isReminder": true, "title": "When?"], text: "remind me", now: now, zone: zone); preconditionFailure("a reminder without a time was accepted") } catch {}

        // Draft rewrites become new reviews through the existing intents (H8).
        let email: [String: Any] = ["service": "gmail", "tool": "gmail.send", "status": "pending", "preview": ["emailPreview": [:]], "arguments": ["to": ["sam@example.com"], "cc": [], "subject": "Hike", "body": "Hi Sam"]]
        let target = GoogleModel.rewriteTarget(email)!
        precondition(target.intent == "mail.send" && target.text == "Hi Sam")
        let params = target.params("Sunday?")
        precondition(params["body"] as? String == "Sunday?" && params["subject"] as? String == "Hike" && params["cc"] == nil && params["to"] as? [String] == ["sam@example.com"])
        let chat: [String: Any] = ["service": "chat", "tool": "send_message", "status": "pending", "preview": ["chatPreview": [:]], "arguments": ["conversationId": "spaces/AAA", "messageText": "Ship it"]]
        precondition(GoogleModel.rewriteTarget(chat)!.params("Ship it today")["text"] as? String == "Ship it today")
        precondition(GoogleModel.rewriteTarget(email.merging(["tool": "calendar.create"]) { $1 }) == nil)

        print("ORBIT_HYBRID_SWIFT_CHECK success: \(vectors.count) shared routing vectors, output checks including fenced JSON from Apple's model, local-only offline reminders validated by the reminder rules, and rewrites as new reviews passed.")
    }
}
