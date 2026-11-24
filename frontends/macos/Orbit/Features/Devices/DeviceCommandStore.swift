import Combine
import Foundation
import FirebaseAILogic
import SwiftUI
struct DeviceTool {
    let model: DeviceCommandModel
    static func load() throws -> DeviceTool { DeviceTool(model: try .bundled()) }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: model.name, description: model.description, parameters: [
            "operation": .enumeration(values: model.operations), "device": .string(), "action": .enumeration(values: model.actions),
            "kind": .enumeration(values: ["note", "checklist", "chart"]), "title": .string(), "body": .string(), "items": .array(items: .string()),
            "chart": .object(properties: ["type": .enumeration(values: ["line", "bar", "area", "pie", "donut"]), "dataKind": .enumeration(values: ["illustrative", "provided", "calculated", "sourced"]), "labels": .array(items: .string()), "series": .array(items: .object(properties: ["name": .string(), "values": .array(items: .double(nullable: true))])), "xLabel": .string(), "yLabel": .string(), "unit": .string(), "source": .string()], optionalProperties: ["xLabel", "yLabel", "unit", "source"]),
            "url": .string(), "commandId": .string(),
        ], optionalParameters: ["device", "action", "kind", "title", "body", "items", "chart", "url", "commandId"])
    }
}
/// Sends actions to the user's other devices and runs the ones sent to this Mac. Cards are shown right away; a page opens only after a tap here.
@MainActor final class DeviceCommandStore: ObservableObject {
    let model = try? DeviceCommandModel.bundled()
    private weak var tasks: TaskStore?
    private weak var cards: TaskCardStore?
    private var poller: Task<Void, Never>?
    private var generation = 0
    private var visible = true
    /// Outcomes reached here; a redelivered command re-sends its outcome instead of running again.
    private var handled: [String: (String, String)] = [:]
    @Published private(set) var busy: Set<String> = []
    func activate(tasks: TaskStore, cards: TaskCardStore) { stop(); self.tasks = tasks; self.cards = cards; handled = [:]; start() }
    func stop() { generation += 1; poller?.cancel(); poller = nil }
    func setVisible(_ value: Bool) { guard value != visible else { return }; visible = value; if tasks != nil { start() } }
    private func start() {
        poller?.cancel()
        let stamp = generation
        poller = Task { [weak self] in
            while !Task.isCancelled {
                guard let self, stamp == self.generation else { return }
                await self.poll()
                let wait = self.visible ? (self.model?.foregroundPoll ?? 4) : (self.model?.backgroundPoll ?? 10)
                do { try await Task.sleep(for: .seconds(wait)) } catch { return }
            }
        }
    }
    func poll() async {
        guard let tasks, !tasks.revoked else { return }
        let stamp = generation
        guard let reply = try? await tasks.request("GET", "/device-commands/inbox"), stamp == generation, reply.status == 200 else { return }
        for command in reply.json["items"] as? [[String: Any]] ?? [] {
            guard stamp == generation, let id = command["id"] as? String else { return }
            let outcome = handled[id] ?? run(command)
            handled[id] = outcome
            await report(id, outcome.0, outcome.1)
        }
    }
    private func run(_ command: [String: Any]) -> (String, String) {
        let sender = (command["sender"] as? [String: Any])?["displayName"] as? String ?? "another device"
        switch DeviceCommandModel.plan(command) {
        case .showCard:
            let shown = cards?.present(DeviceCommandModel.cardArgs(command["args"] as? [String: Any] ?? [:])) ?? ["status": "error", "error": "Cards are unavailable."]
            return shown["status"] as? String == "displayed" ? ("done", "Shown from \(sender)") : ("failed", shown["error"] as? String ?? "The card could not be shown.")
        case .askToOpen(let url):
            cards?.recordDevice(id: command["id"] as? String ?? UUID().uuidString, title: "Open on this \(Platform.deviceNoun)?", data: ["commandId": command["id"] as? String ?? "", "url": url, "from": sender, "state": "waiting"])
            return ("needs_tap", "Waiting for a tap on this \(Platform.deviceNoun)")
        case .refuse(let message): return ("failed", message)
        }
    }
    private func report(_ id: String, _ status: String, _ message: String) async {
        _ = try? await tasks?.request("POST", "/device-commands/\(id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? id)/result", ["status": status, "message": String(message.prefix(model?.messageLimit ?? 300))])
    }
    /// The user tapped Open or Dismiss on the request card. This is the only path that opens a page sent from another device.
    func answer(_ data: [String: Any], open: Bool) {
        guard let id = data["commandId"] as? String, let url = data["url"] as? String, !busy.contains(id) else { return }
        busy.insert(id)
        var outcome: (String, String) = ("declined", "Dismissed on this \(Platform.deviceNoun)")
        if open {
            do { try ChromeActions.shared.launch(ChromeRequest(["action": "open", "url": url])); outcome = ("done", "Opened in Chrome") }
            catch { outcome = ("failed", error.localizedDescription) }
        }
        handled[id] = outcome
        cards?.recordDevice(id: id, title: outcome.0 == "done" ? "Opened on this \(Platform.deviceNoun)" : outcome.0 == "declined" ? "Not opened" : "Couldn’t open", data: data.merging(["state": outcome.0, "message": outcome.1]) { $1 })
        Task { await report(id, outcome.0, outcome.1); busy.remove(id) }
    }
    private func get(_ id: String) async throws -> [String: Any]? {
        let reply = try await tasks?.request("GET", "/device-commands/\(id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? id)")
        return reply?.status == 200 ? reply?.json["command"] as? [String: Any] : nil
    }
    /// The use_device tool: list devices, send one action, or read an outcome.
    func tool(_ args: [String: Any]) async -> [String: Any] {
        do {
            guard let model, let tasks else { throw DeviceCommandModel.failure("Sign in to use your other devices.") }
            try model.checkArgs(args)
            switch args["operation"] as? String {
            case "devices":
                let reply = try await tasks.request("GET", "/device-commands/devices")
                guard reply.status == 200 else { throw DeviceCommandModel.failure((reply.json["detail"] as? [String: Any])?["message"] as? String ?? "Orbit could not list your devices.") }
                return ["status": "ok", "devices": reply.json["items"] ?? []]
            case "status":
                guard let id = args["commandId"] as? String, let command = try await get(id) else { throw DeviceCommandModel.failure("That device action was not found.") }
                return ["status": command["status"] ?? "", "commandId": id, "outcome": model.outcome(command)]
            default: break
            }
            guard let action = args["action"] as? String, model.actions.contains(action) else { throw DeviceCommandModel.failure("Choose show_card or open_url.") }
            guard let device = (args["device"] as? String)?.trimmingCharacters(in: .whitespaces), !device.isEmpty else { throw DeviceCommandModel.failure("Say which device, for example mac or phone.") }
            let payload: [String: Any] = action == "open_url" ? ["url": args["url"] ?? ""] : DeviceCommandModel.cardArgs(args)
            let reply = try await tasks.request("POST", "/device-commands", ["operationId": UUID().uuidString.lowercased(), "device": device, "action": action, "args": payload])
            guard reply.status == 200, var command = reply.json["command"] as? [String: Any] else {
                let detail = reply.json["detail"] as? [String: Any]
                var out: [String: Any] = ["status": "error", "code": detail?["code"] as? String ?? "unavailable", "error": detail?["message"] as? String ?? "Orbit could not reach your other devices."]
                if let list = detail?["devices"] as? [[String: Any]] { out["devices"] = list.compactMap { $0["displayName"] as? String } }
                return out
            }
            let deadline = Date().addingTimeInterval(model.waitSeconds)
            while let status = command["status"] as? String, !model.terminal.contains(status), status != "needs_tap", Date() < deadline {
                try await Task.sleep(for: .seconds(1))
                if let id = command["id"] as? String, let next = try await get(id) { command = next }
            }
            let where_ = (command["target"] as? [String: Any])?["displayName"] as? String ?? "device"
            _ = cards?.present(["kind": "note", "title": String(((action == "open_url" ? "Open on " : "Sent to ") + where_).prefix(120)), "body": String("\(command["label"] as? String ?? "")\n\(model.outcome(command))".prefix(1200))])
            return ["status": command["status"] ?? "", "commandId": command["id"] ?? "", "device": where_, "outcome": model.outcome(command)]
        } catch is CancellationError { return ["status": "error", "error": "Cancelled."] }
        catch { return ["status": "error", "error": error.localizedDescription] }
    }
}
/// A page sent from another device: shown here, opened only when the user taps Open.
struct DeviceRequestView: View {
    let data: [String: Any]
    @ObservedObject var store: DeviceCommandStore
    var body: some View {
        let state = data["state"] as? String ?? "waiting", id = data["commandId"] as? String ?? ""
        VStack(alignment: .leading, spacing: 10) {
            Text("From \(data["from"] as? String ?? "another device")").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
            Text(data["url"] as? String ?? "").font(OrbitTypography.mono(12)).textSelection(.enabled)
            if state == "waiting" {
                Text("Opens in Chrome on this \(Platform.deviceNoun) only if you tap Open.").font(OrbitTypography.body(12))
                OrbitFlow { Button("Open in Chrome") { store.answer(data, open: true) }.keyboardShortcut(.defaultAction); Button("Dismiss") { store.answer(data, open: false) } }.controlSize(.small).disabled(store.busy.contains(id))
            } else { Text(data["message"] as? String ?? state).font(OrbitTypography.body(12)).foregroundStyle(state == "failed" ? .red : .secondary) }
        }
    }
}
