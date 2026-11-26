// Card buttons, settings and toggles by voice or typing on macOS (docs/features/confirmations.md "Buttons and settings by voice or typing"):
// replays shared/fixtures/voice-controls.json (vectors and confirmFlow) through the real matchControl and VoiceControlSession, checks the
// control registry (ambiguity, exclusion, disabled controls, settings merged by label) and the orbit_settings tool (list, open, prepare,
// approve, reject, unknown fields). From the repo root:
// swiftc -module-cache-path .cache/kiro-checks/mod -parse-as-library frontends/macos/Orbit/Features/Core/OrbitSafety.swift frontends/macos/Orbit/Features/Voice/ToolScheduler.swift frontends/macos/Orbit/Features/Voice/ApprovalGroup.swift frontends/macos/Orbit/Features/Notion/NotionModel.swift frontends/macos/Orbit/Features/Voice/VoiceControls.swift frontends/macos/Orbit/Features/Voice/OrbitSettingsTool.swift scripts/check-voice-controls.swift -o .cache/kiro-checks/check-voice-controls
import Foundation
@main struct CheckVoiceControls {
    static func load(_ path: String) -> [String: Any] { (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any] }

    /// A fake window: the values and calls a real one would make.
    @MainActor final class FakeHost: SettingsHost {
        var values: [String: String] = ["memory_enabled": "on", "memory_learn": "on", "hybrid_cloud_fallback": "on", "voice_interruptions": "off"]
        var unavailable: Set<String> = []
        var applied: [String] = []
        var opened: [String] = []
        var tap: Set<String> = ["notifications", "connect_notion"]
        func settingValue(_ id: String) -> String? { values[id] }
        func settingAvailable(_ id: String) -> Bool { !unavailable.contains(id) }
        func applySetting(_ id: String, value: String?) async throws -> SettingApply {
            applied.append(id + (value.map { "=" + $0 } ?? ""))
            if tap.contains(id) { return .requiresTap(reason: "approve it in the dialog.") }
            if let value { values[id] = value; return .applied(state: value) }
            return .ran
        }
        func openPanel(_ panel: String) -> Bool { opened.append(panel); return panel != "workflows" }
    }

    @MainActor static func main() async throws {
        let settingsJSON = load("shared/config/settings.json"), approvalJSON = load("shared/config/notion-intents.json")["voiceApproval"] as! [String: Any]
        let settings = SettingsConfig(settingsJSON)
        SettingsConfig.shared = settings
        ConfirmationRules.shared = ConfirmationRules(load("shared/config/confirmations.json"))
        let approval = VoiceApproval(approvalJSON), config = settings.controls
        let fixture = load("shared/fixtures/voice-controls.json")
        let controls = (fixture["controls"] as! [[String: Any]]).map {
            VoiceControl(id: $0["id"] as! String, label: $0["label"] as! String, kind: $0["kind"] as? String == "toggle" ? .toggle : .button, aliases: $0["aliases"] as? [String] ?? [])
        }

        // ---- matcher vectors ----
        let vectors = fixture["vectors"] as! [[String: Any]]
        for vector in vectors {
            let text = vector["text"] as! String, got = matchControl(text, controls, config: config)
            guard let expect = vector["expect"] as? [String: Any] else { precondition(got == nil, "“\(text)” decides nothing, got \(String(describing: got))"); continue }
            if expect["outcome"] as? String == "ambiguous" {
                precondition(got == .ambiguous(label: expect["label"] as! String), "“\(text)” is ambiguous, got \(String(describing: got))"); continue
            }
            let id = expect["control"] as! String, action = expect["action"] as! String
            switch got {
            case .press(let control)?: precondition(action == "press" && control.id == id, "“\(text)” presses \(id), got \(control.id)")
            case .confirm(let control)?: precondition(action == "confirm" && control.id == id, "“\(text)” asks to confirm \(id), got \(control.id)")
            case .toggle(let control, let on)?: precondition(action == "toggle" && control.id == id && (on ? "on" : "off") == expect["value"] as? String, "“\(text)” toggles \(id), got \(control.id) \(on)")
            default: preconditionFailure("“\(text)” should \(action) \(id), got \(String(describing: got))")
            }
        }
        print("ok · \(vectors.count) matcher vectors")

        // ---- confirm flows ----
        let flows = fixture["confirmFlow"] as! [[String: Any]]
        for flow in flows {
            let session = VoiceControlSession(approval: { approval }, config: { config })
            var ran: [String] = []
            for step in flow["steps"] as! [String] { _ = session.hear(step, controls: controls) { control, _ in ran.append(control.id) } }
            precondition(ran == flow["ran"] as! [String], "flow \(flow["steps"]!): ran \(ran)")
            precondition(session.pending == nil, "the question is answered or cancelled")
        }
        do {
            let session = VoiceControlSession(approval: { approval }, config: { config })
            let ask = session.hear("delete all memories", controls: controls) { _, _ in }
            precondition(ask == "Delete all memories? This can't be undone. Say yes or no." && session.asking, "the confirm question: \(String(describing: ask))")
            let no = session.hear("no", controls: controls) { _, _ in }
            precondition(no == "Cancelled: Delete all memories." && !session.asking, "cancel reply: \(String(describing: no))")
            var count = 0
            _ = session.hear("delete all memories", controls: controls) { _, _ in }
            let done = session.hear("yes", controls: controls) { _, _ in count += 1 }
            precondition(done == "Delete all memories." && count == 1, "yes runs once: \(String(describing: done))")
            precondition(session.hear("snooze 10 min", controls: controls, run: { _, _ in }) == "Snooze 10 min.", "done reply")
            precondition(session.hear("done", controls: controls, run: { _, _ in }) == "More than one control is called “Done”. Say which card, or tap it.", "ambiguous reply")
            // An unanswered question expires.
            _ = session.hear("delete all memories", controls: controls) { _, _ in }
            var late = 0
            _ = session.hear("yes", controls: controls, now: Date().addingTimeInterval(session.timeout + 1)) { _, _ in late += 1 }
            precondition(late == 0, "a stale question isn't answered by a later yes")
        }
        print("ok · \(flows.count) confirm flows")

        // ---- registry ----
        let registry = VoiceControlRegistry()
        var pressed: [String] = []
        func button(_ id: String, _ label: String) -> VoiceControlRegistry.Entry { VoiceControlRegistry.Entry(control: VoiceControl(id: id, label: label), run: { _ in pressed.append(id) }) }
        registry.set(owner: "a", [button("a", "Done")])
        registry.set(owner: "b", [button("b", "Done")])
        registry.set(owner: "c", [button("c", "Approve"), button("d", "Send"), button("e", "Preview")])
        let session = VoiceControlSession(approval: { approval }, config: { config })
        func say(_ text: String) -> String? { session.hear(text, controls: registry.controls(settings: settings)) { control, action in registry.run(control, action, settings: settings) } }
        precondition(say("done")?.hasPrefix("More than one control is called") == true && pressed.isEmpty, "two Done buttons are ambiguous and nothing runs")
        registry.withdraw(owner: "b")
        precondition(say("done") == "Done." && pressed == ["a"], "one visible Done runs: \(pressed)")
        precondition(say("approve") == nil && say("send") == nil && say("send the email") == nil && pressed == ["a"], "answered-by-yes-or-no controls are never matched by name")
        precondition(say("tap Preview") == "Preview." && pressed == ["a", "e"], "a card button runs")
        registry.set(owner: "c", [])
        precondition(say("preview") == nil && pressed.count == 2, "a withdrawn or disabled control is gone")
        // A visible toggle replaces the setting of the same label and gains its aliases; a setting not on screen still works.
        var learn = true
        registry.set(owner: "learn", [VoiceControlRegistry.Entry(control: VoiceControl(id: "learn", label: "Learn from conversations", kind: .toggle), run: { action in if case .toggle(let on) = action { learn = on } })])
        let host = FakeHost(), group = ApprovalGroup(rules: { approval })
        let tool = SettingsTool(host: host, group: group, config: settings, client: "macos")
        group.actions[.settings] = tool.groupActions
        var notes: [String] = []
        tool.notify = { notes.append($0) }
        registry.provide(owner: "settings") { tool.controls { setting, action in
            var value: String?; if case .toggle(let on) = action { value = on ? "on" : "off" }
            Task { @MainActor in _ = try? await host.applySetting(setting.id, value: value) }
        } }
        precondition(registry.entries(settings: settings).filter { ControlText.name($0.control.label) == "learn from conversations" }.count == 1, "visible toggle replaces the setting with its label")
        precondition(say("turn learning off") == "Learn from conversations." && learn == false, "an alias of the setting reaches the visible toggle")
        precondition(say("turn on learn from conversations") != nil && learn, "toggle on")
        precondition(say("turn off voice interruptions") == "Allow voice interruptions.", "a setting not on screen is a control")
        try await Task.sleep(for: .milliseconds(50))
        precondition(host.applied == ["voice_interruptions=off"], "applied through the host: \(host.applied)")
        precondition(say("turn off hey orbit") == nil && say("hey orbit") == nil, "Hey Orbit isn't a setting of this client")
        precondition(say("sign out")?.hasPrefix("Sign out? This can't be undone") == true && session.asking, "a destructive setting asks first")
        precondition(say("no") == "Cancelled: Sign out." && host.applied.count == 1, "no cancels it")
        host.unavailable = ["memory_learn"]
        registry.set(owner: "learn", [])
        precondition(say("turn on learning") == nil, "an unavailable setting isn't matched")
        print("ok · registry")

        // ---- orbit_settings tool ----
        host.unavailable = []; host.applied = []; notes = []
        let macSettings = tool.config.forClient("macos").map(\.id)
        precondition(!macSettings.contains("hey_orbit") && !macSettings.contains("background_conversation") && !macSettings.contains("precise_alerts") && macSettings.contains("chrome_profile_access") && macSettings.contains("stop_screen_access"), "macOS list")
        let listed = await tool.tool(["operation": "list"])
        let rows = listed["settings"] as! [[String: Any]]
        precondition(listed["status"] as? String == "ok" && rows.map { $0["id"] as! String } == macSettings, "list is this platform's settings")
        let learnRow = rows.first { $0["id"] as? String == "memory_learn" }!
        precondition(learnRow["value"] as? String == "on" && learnRow["available"] as? Bool == true && learnRow["type"] as? String == "toggle" && learnRow["needs"] as? String == "none" && learnRow["destructive"] as? Bool == false && learnRow["label"] as? String == "Learn from conversations", "list row")
        precondition(rows.first { $0["id"] as? String == "delete_all_memories" }!["destructive"] as? Bool == true && rows.first { $0["id"] as? String == "delete_all_memories" }!["value"] is NSNull, "action rows have no value")

        for bad in [["operation": "list", "approve": true], ["operation": "prepare", "setting": "memory_learn", "value": "on", "confirm": true], ["operation": "approve"], ["operation": "list", "extra": 1],
                    ["operation": "prepare", "setting": "memory_learn", "value": "maybe"], ["operation": "open", "panel": "admin"], ["operation": "prepare", "setting": String(repeating: "x", count: 65), "value": "on"]] as [[String: Any]] {
            let result = await tool.tool(bad)
            precondition(result["status"] as? String == "error" && host.applied.isEmpty && group.entries.isEmpty, "refused before anything happens: \(bad) -> \(result)")
        }
        let r1 = await tool.tool([:])
        precondition(r1["status"] as? String == "error", "operation is required")
        let r2 = await tool.tool(["operation": "prepare", "setting": "nope", "value": "on"])
        precondition(r2["status"] as? String == "error", "unknown setting")
        let r3 = await tool.tool(["operation": "prepare", "setting": "memory_learn"])
        precondition(r3["status"] as? String == "error", "a toggle needs a value")
        let r4 = await tool.tool(["operation": "prepare", "setting": "delete_all_memories", "value": "on"])
        precondition(r4["status"] as? String == "error", "an action takes no value")
        let hey = await tool.tool(["operation": "prepare", "setting": "hey_orbit", "value": "on"])
        precondition(hey["status"] as? String == "unavailable" && hey["message"] as? String == "Hey Orbit isn't available on this device." && group.entries.isEmpty, "Hey Orbit on macOS is unavailable: \(hey)")
        let chromeOnIOS = SettingsTool(host: host, group: group, config: settings, client: "ios")
        let r5 = await chromeOnIOS.tool(["operation": "prepare", "setting": "chrome_profile_access"])
        precondition(r5["status"] as? String == "unavailable", "Chrome profile access is macOS only")
        host.unavailable = ["memory_learn"]
        let needs = await tool.tool(["operation": "prepare", "setting": "memory_learn", "value": "on"])
        precondition(needs["status"] as? String == "unavailable" && (needs["message"] as? String)?.contains("Remember conversations and facts") == true, "requires: \(needs)")
        host.unavailable = []

        let opened = await tool.tool(["operation": "open", "panel": "memory"])
        precondition(opened["status"] as? String == "opened" && host.opened == ["memory"], "open shows the panel")
        let r6 = await tool.tool(["operation": "open", "panel": "workflows"])
        precondition(r6["status"] as? String == "unavailable", "a panel the host lacks")
        let r7 = await tool.tool(["operation": "open"])
        precondition(r7["status"] as? String == "error", "open needs a panel")
        precondition(Set(settings.panels).isSubset(of: ["settings", "memory", "conversation", "connections", "google", "notion", "github", "workflows", "orbit_browser"]) && settings.operations == ["list", "open", "prepare"] && settings.modelFields == ["operation", "setting", "value", "panel"], "declaration fields")

        // prepare → review → the user's own yes applies it
        let prepared = await tool.tool(["operation": "prepare", "setting": "memory_learn", "value": "off"])
        precondition(prepared["status"] as? String == "review_required" && prepared["approvalPrompt"] as? String == "Turn off Learn from conversations? Say yes or no." && prepared["message"] as? String == ConfirmationRules.shared.message, "prepare asks: \(prepared)")
        precondition(host.applied.isEmpty && host.values["memory_learn"] == "on", "prepare changes nothing")
        precondition(group.size == 1 && group.members().first?.source == .settings && group.members().first?.voice == true && group.members().first?.tap == true, "one settings member in the group")
        precondition(tool.pending.count == 1 && prepared["reviewId"] as? String == group.members().first?.id, "the review id is the member id")
        let r8 = await group.hear("yes", via: "typed")
        precondition(r8 == "yes", "the user's yes decides")
        precondition(host.applied == ["memory_learn=off"] && host.values["memory_learn"] == "off" && notes == ["Done: Learn from conversations is off."] && tool.pending.isEmpty, "applied once: \(host.applied) \(notes)")
        let r9 = await group.hear("yes", via: "typed")
        precondition(r9 == nil && host.applied.count == 1, "a second yes applies nothing more")

        let on = await tool.tool(["operation": "prepare", "setting": "voice_interruptions", "value": "on"])
        precondition(on["approvalPrompt"] as? String == "Turn on Allow voice interruptions? Say yes or no.", "on prompt")
        let r10 = await group.hear("no thanks", via: "voice")
        precondition(r10 == "no" && host.values["voice_interruptions"] == "off" && host.applied.count == 1 && tool.pending.isEmpty, "a no rejects and applies nothing")

        let destructive = await tool.tool(["operation": "prepare", "setting": "delete_all_memories"])
        precondition(destructive["approvalPrompt"] as? String == "Delete all memories? This can't be undone. Say yes or no.", "destructive prompt")
        let action = await tool.tool(["operation": "prepare", "setting": "setup_again"])
        precondition(action["status"] as? String == "review_required" && action["approvalPrompt"] as? String == "Set up Orbit again? Say yes or no.", "action prompt")
        precondition(group.size >= 1 && group.prompt() != nil, "several reviews form one group question")
        let r11 = await group.hear("yes", via: "voice")
        precondition(r11 == "yes" && host.applied.suffix(2) == ["delete_all_memories", "setup_again"], "yes decides every settings member of the group: \(host.applied)")

        // an OS or sign-in step is started and reported as a tap
        notes = []
        _ = await tool.tool(["operation": "prepare", "setting": "notifications"])
        _ = await group.hear("yes", via: "typed")
        precondition(notes.last == "Enable notifications needs a tap on this device: approve it in the dialog.", "requires_tap: \(notes)")

        // approving something that is no longer waiting fails alone
        do { try await tool.approve("gone"); preconditionFailure("an unknown review can't be approved") } catch {}
        print("ok · orbit_settings")
    }
}
