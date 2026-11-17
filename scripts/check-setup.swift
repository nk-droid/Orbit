import Foundation

@main enum SetupCheck {
    @MainActor static func main() throws {
        let definition = try JSONDecoder().decode(SetupDefinition.self, from: Data(contentsOf: URL(fileURLWithPath: "shared/config/setup-tool.json")))
        let fixtures = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: "shared/fixtures/setup.json"))) as! [String: [[String: Any]]]
        var disk: [String: Data] = [:]
        var ready: [String: Any] = ["googleConfigured": false, "googleConnections": 0, "googleServices": [], "notificationsEnabled": false, "voiceEnabled": false, "screenReady": false]
        let store = SetupStore(definition: definition, read: { disk[$0] }, write: { disk[$0] = $1; return true })
        store.readiness = { ready }; store.activate("alice")
        for args in fixtures["invalidGoogle"]! {
            precondition(store.tool(args)["status"] as? String == "error", "Invalid setup was accepted: \(args)")
            precondition(store.progress.index == 0 && store.progress.services.isEmpty)
        }
        precondition(store.choose("next")["status"] as? String == "error")
        store.tool(["action": "services", "step": "google", "services": ["gmail", "docs"]])
        precondition(store.choose("prepare")["status"] as? String == "error")
        ready["googleConfigured"] = true
        let prepared = store.choose("prepare")
        precondition(prepared["status"] as? String == "requires_tap")
        precondition(prepared["permissionGrantedByTool"] as? Bool == false && prepared["externalActionExecuted"] as? Bool == false)
        ready["googleConnections"] = 1; ready["googleServices"] = ["gmail"]
        precondition(store.choose("next")["status"] as? String == "error")
        ready["googleServices"] = ["gmail", "docs"]
        store.choose("next"); precondition(store.step?.id == "notifications")
        precondition(store.choose("next")["status"] as? String == "error")
        precondition(store.choose("prepare")["status"] as? String == "requires_tap")
        precondition(ready["notificationsEnabled"] as? Bool == false)
        ready["notificationsEnabled"] = true; store.choose("next"); precondition(store.step?.id == "voice")
        precondition(store.choose("next")["status"] as? String == "error")
        ready["voiceEnabled"] = true; store.choose("next"); precondition(store.step?.id == "screen")
        precondition(store.choose("prepare")["status"] as? String == "requires_tap")
        precondition(ready["screenReady"] as? Bool == false)
        store.choose("skip"); precondition(store.step?.id == "done"); store.choose("next"); precondition(!store.progress.active)
        store.activate("alice"); precondition(!store.progress.active && store.progress.services == ["gmail", "docs"])
        store.activate("bob"); precondition(store.progress.active && store.progress.services.isEmpty)
        store.activate("alice"); store.restart(); precondition(store.step?.id == "google")
        store.choose("skip"); store.choose("back"); precondition(store.step?.id == "google")
        store.choose("dismiss"); precondition(store.choose("skip")["status"] as? String == "error")
        store.activate(nil); precondition(store.tool(["action": "restart"])["status"] as? String == "error")
        let unavailable = SetupStore(definition: definition, read: { _ in Data("corrupt".utf8) }, write: { _, _ in false })
        unavailable.activate("alice"); unavailable.choose("skip")
        precondition(unavailable.step?.id == "notifications" && unavailable.error.contains("Device storage"))
        print("ORBIT_SETUP_CHECK success: shared validation, actual grants, permission boundary, account isolation, persistence, skip/back/finish, and corrupt storage passed.")
    }
}
