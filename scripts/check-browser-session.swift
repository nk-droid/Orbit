// Compile with frontends/macos/Orbit/Features/Browser/BrowserSessionModel.swift and run from the repo root:
// swiftc -parse-as-library frontends/macos/Orbit/Features/Browser/BrowserSessionModel.swift scripts/check-browser-session.swift -o .cache/check-browser-session
import Foundation

@main struct CheckBrowserSession {
    static func load(_ path: String) -> [String: Any] {
        (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any]
    }
    static func main() throws {
        let model = try BrowserSessionModel(contentsOf: URL(fileURLWithPath: "shared/config/browser-automation.json"))
        let steps = load("shared/fixtures/browser-automation-contract.json")["steps"] as! [[String: Any]]
        func step(_ name: String) -> [String: Any] { steps.first { $0["name"] as? String == name }!["response"] as! [String: Any] }

        let pending = step("current_with_pending")
        precondition(BrowserSessionModel.needsFastPolling(pending))
        let action = BrowserSessionModel.pending(pending)[0]
        precondition(BrowserSessionModel.describe(action) == "Click button \"Add to basket\"", "card shows the backend element")
        precondition(model.label(action["status"] as? String) == "Needs your approval")
        precondition((BrowserSessionModel.session(pending)?["screenshot"] as? String ?? "").hasPrefix("data:image/jpeg;base64,"))
        let after = step("current_after")
        precondition(!BrowserSessionModel.needsFastPolling(after))
        precondition(model.label(BrowserSessionModel.actions(after)[0]["status"] as? String) == "Done")
        precondition(BrowserSessionModel.session(step("current_closed"))?["id"] == nil)
        for name in ["approval_required", "sensitive_field", "url_blocked"] { precondition(step(name)["status"] as? String == name) }

        // Dialogs, scroll, hover and model screenshots.
        precondition(step("dialog_open")["status"] as? String == "dialog_open")
        let dialog = BrowserSessionModel.pending(step("current_with_dialog"))
        precondition(dialog.count == 1 && dialog[0]["tool"] as? String == "dialog")
        precondition(BrowserSessionModel.describe(dialog[0]) == "The page asks: \"Delete this list? This can't be undone.\"", BrowserSessionModel.describe(dialog[0]))
        precondition((step("dialog_dismissed")["action"] as? [String: Any])?["status"] as? String == "rejected")
        precondition((step("scroll")["scroll"] as? [String: Any])?["direction"] as? String == "bottom")
        precondition(step("hover")["status"] as? String == "ok")
        precondition(step("screenshot_permission_required")["status"] as? String == "permission_required")
        precondition(BrowserSessionModel.session(step("current_screenshot_requested"))?["screenshotRequested"] as? Bool == true)
        precondition(BrowserSessionModel.session(step("screenshots_allowed"))?["modelScreenshots"] as? Bool == true)
        precondition((step("screenshot")["modelImage"] as? [String: Any])?["mimeType"] as? String == "image/jpeg")
        precondition(Set(["down", "up", "top", "bottom"]).isSubset(of: Set(model.scrollDirections)))

        for bad: [String: Any] in [["operation": "approve", "actionId": "x"], ["operation": "click", "digest": String(repeating: "f", count: 64)], ["operation": "evaluate"], ["operation": "grant", "origin": "https://a.example"]] {
            precondition((try? model.requestBody(bad, operationID: "id")) == nil, "model call rejected: \(bad)")
        }
        let body = try model.requestBody(["operation": "click", "ref": "e3", "element": "Add", "url": ""], operationID: "op")
        precondition(Set(body.keys) == ["operationId", "operation", "ref", "element"])

        precondition(BrowserSessionModel.safeWebURL("https://shop.example/") != nil)
        for bad in ["javascript:alert(1)", "file:///etc/hosts", "https://user:pass@example.org/", ""] { precondition(BrowserSessionModel.safeWebURL(bad) == nil, bad) }

        // Seeded random property: a body is built iff every key is allowed and the operation is known.
        var generator = SplitMix(seed: 20261119)
        let keys = BrowserSessionModel.modelFields + ["digest", "actionId", "origin", "approve", "function", "filename"]
        let operations = model.operations + ["approve", "evaluate", "run_code", ""]
        for _ in 0..<500 {
            var chosen = Set(keys.shuffled(using: &generator).prefix(Int.random(in: 1...4, using: &generator))); chosen.insert("operation")
            let operation = operations.randomElement(using: &generator)!
            var args: [String: Any] = [:]
            for key in chosen { args[key] = key == "operation" ? operation : "v\(Int.random(in: 0...9, using: &generator))" }
            let valid = chosen.isSubset(of: Set(BrowserSessionModel.modelFields)) && model.operations.contains(operation)
            let result = try? model.requestBody(args, operationID: "op")
            precondition((result != nil) == valid, "\(args)")
        }
        // R7: the shared web-address rules.
        for url in ["https:evil.com", "https:/evil.com", "https://.", "https://a..b", "https://%00.com", "https://exa mple.com", "https://example.com:0", "https://example.com:99999", "https://example.com:", "https://example.com/\u{202E}gpj", "https://exa\u{200B}mple.com", "https://example.com/a\nb", "ftp://example.com", "//example.com", "https://" + String(repeating: "a", count: 2100)] { precondition(BrowserSessionModel.safeWebURL(url) == nil, "shared URL rule accepted \(url)") }
        for url in ["HTTPS://EXAMPLE.COM", "https://exa_mple.com/x", "http://example.com:8080/a?b#c", "https://example.com:65535"] { precondition(BrowserSessionModel.safeWebURL(url) != nil, "shared URL rule refused \(url)") }
        // every decision says how the user made it; the 10-minute grant has no via (docs/features/confirmations.md)
        for via in ["card", "voice", "typed"] {
            let approve = BrowserSessionModel.approvalBody(["digest": "d"], via: via), shots = BrowserSessionModel.screenshotBody(allow: true, via: via)
            precondition(approve["digest"] as? String == "d" && approve["via"] as? String == via && approve.count == 2 && BrowserSessionModel.rejectBody(via: via) as NSDictionary == ["via": via] as NSDictionary, "browser approve and reject send via \(via)")
            precondition(shots["allow"] as? Bool == true && shots["via"] as? String == via && shots.count == 2, "screenshot permission sends via \(via)")
        }
        print("ORBIT_BROWSER_SESSION_CHECK success: Swift contract replay, model cannot reach approval fields, safe page hand-off, and 500 seeded request shapes passed.")
    }
}

struct SplitMix: RandomNumberGenerator {
    var state: UInt64
    init(seed: UInt64) { state = seed }
    mutating func next() -> UInt64 { state &+= 0x9E3779B97F4A7C15; var z = state; z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9; z = (z ^ (z >> 27)) &* 0x94D049BB133111EB; return z ^ (z >> 31) }
}
