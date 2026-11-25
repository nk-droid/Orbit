import Foundation
// Device-targeted commands on macOS: shared settings, the assistant's argument boundary, the Mac's handling plan and outcome wording.
@main struct CheckDeviceCommands {
    static func main() throws {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        let model = try DeviceCommandModel(url: root.appendingPathComponent("shared/config/device-tool.json"))
        precondition(model.name == "use_device" && model.operations == ["devices", "send", "status"] && model.actions == ["show_card", "open_url"])
        precondition(model.foregroundPoll == 4 && model.backgroundPoll == 10 && model.waitSeconds == 8 && model.terminal.contains("done") && !model.terminal.contains("needs_tap"))
        // The assistant can only list, send and read. Unknown operations and fields are refused.
        try model.checkArgs(["operation": "send", "device": "mac", "action": "show_card", "kind": "chart", "title": "Sales", "chart": [:]])
        for bad: [String: Any] in [["operation": "approve"], ["operation": "send", "tap": true], ["operation": "open_here", "url": "https://example.com"], [:]] {
            do { try model.checkArgs(bad); preconditionFailure("accepted \(bad)") } catch {}
        }
        precondition(Set(DeviceCommandModel.cardArgs(["kind": "note", "title": "x", "url": "https://example.com", "extra": 1]).keys) == ["kind", "title"])
        // Cards are shown right away; a page only produces a request that waits for a tap; anything else is refused.
        precondition(DeviceCommandModel.plan(["action": "show_card", "args": ["kind": "note", "title": "x"]]) == .showCard)
        precondition(DeviceCommandModel.plan(["action": "open_url", "args": ["url": "https://example.com/a"]]) == .askToOpen("https://example.com/a"))
        for url in ["javascript:alert(1)", "file:///etc/passwd", "https://user:pw@example.com", "ftp://example.com"] {
            if case .askToOpen = DeviceCommandModel.plan(["action": "open_url", "args": ["url": url]]) { preconditionFailure("would open \(url)") }
        }
        if case .askToOpen = DeviceCommandModel.plan(["action": "run_script", "args": [:]]) { preconditionFailure("unknown action") }
        // Outcome wording, the same on web and Android.
        let mac: [String: Any] = ["displayName": "Mac (Studio)", "online": true]
        let say = { (status: String, action: String, extra: [String: Any]) in model.outcome(["status": status, "action": action, "target": mac].merging(extra) { $1 }) }
        precondition(say("done", "show_card", [:]) == "Shown on Mac (Studio).")
        precondition(say("done", "open_url", [:]) == "Opened in Chrome on Mac (Studio).")
        precondition(say("needs_tap", "open_url", [:]) == "Waiting for you to tap Open on Mac (Studio).")
        precondition(say("failed", "show_card", ["message": "Chrome is not installed"]) == "Mac (Studio) couldn’t do it: Chrome is not installed")
        precondition(say("expired", "show_card", [:]) == "Mac (Studio) didn’t pick this up in time. Nothing happened there.")
        precondition(say("declined", "open_url", [:]) == "Dismissed on Mac (Studio).")
        precondition(say("queued", "show_card", ["target": ["displayName": "Mac (Studio)", "online": false]]) == "Mac (Studio) isn’t open right now. It will show this if Orbit opens there within 5 minutes.")
        // R7: the shared web-address rules.
        for url in ["https:evil.com", "https:/evil.com", "https://.", "https://a..b", "https://%00.com", "https://exa mple.com", "https://example.com:0", "https://example.com:99999", "https://example.com:", "https://example.com/\u{202E}gpj", "https://exa\u{200B}mple.com", "https://example.com/a\nb", "ftp://example.com", "//example.com", "https://" + String(repeating: "a", count: 2100)] { if case .askToOpen = DeviceCommandModel.plan(["action": "open_url", "args": ["url": url]]) { preconditionFailure("shared URL rule accepted \(url)") } }
        for url in ["HTTPS://EXAMPLE.COM", "https://exa_mple.com/x", "http://example.com:8080/a?b#c", "https://example.com:65535"] { precondition(DeviceCommandModel.plan(["action": "open_url", "args": ["url": url]]) == .askToOpen(url), "shared URL rule refused \(url)") }
        print("ORBIT_DEVICE_COMMANDS_CHECK success: shared settings, the assistant can't approve, tap or open here, received cards show while pages wait for a tap, unsafe links and unknown actions are refused, and outcome wording matches the other clients.")
    }
}
