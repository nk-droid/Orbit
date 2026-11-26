import Foundation
/// What applying a setting did.
enum SettingApply: Equatable, Sendable {
    /// A toggle now has this state ("on" or "off").
    case applied(state: String)
    /// An action ran.
    case ran
    /// The device needs a tap (an OS permission dialog or a sign-in page): the flow was started.
    case requiresTap(reason: String)
}
/// The window's settings, as the `orbit_settings` tool and the spoken or typed controls see them.
@MainActor protocol SettingsHost: AnyObject {
    /// "on" or "off" for a toggle, nil for an action.
    func settingValue(_ id: String) -> String?
    /// False when this device has the setting but can't use it right now (memory off, nothing to stop).
    func settingAvailable(_ id: String) -> Bool
    /// The same code the setting's button or switch runs.
    func applySetting(_ id: String, value: String?) async throws -> SettingApply
    /// Shows a panel from settings.json `panels`; false when this device has no such panel.
    func openPanel(_ panel: String) -> Bool
}
/// The `orbit_settings` model tool (shared/config/settings.json): list, open and prepare. It only prepares: a change is a review in the approval
/// group, applied by the user's own yes (or Approve all), never by the model. Mirrors frontends/web/src/lib/settings-tool.ts.
@MainActor final class SettingsTool {
    struct Pending { var setting: SettingEntry; var value: String? }
    let config: SettingsConfig
    let client: String
    weak var host: SettingsHost?
    weak var group: ApprovalGroup?
    /// A status line for what a decision did ("Done: Hey Orbit is on.").
    var notify: (String) -> Void = { _ in }
    private(set) var pending: [String: Pending] = [:]
    private let confirm: ConfirmationRules
    init(host: SettingsHost?, group: ApprovalGroup?, config: SettingsConfig = .shared, client: String = SettingsConfig.client, confirm: ConfirmationRules = .shared) {
        self.host = host; self.group = group; self.config = config; self.client = client; self.confirm = confirm
    }
    static func failure(_ message: String) -> NSError { NSError(domain: "OrbitSettings", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }
    /// Refuses unknown fields, operations and values before anything happens.
    func checkArgs(_ args: [String: Any]) throws {
        let extra = args.keys.filter { !config.modelFields.contains($0) }.sorted()
        guard extra.isEmpty else { throw Self.failure("Unsupported settings fields: \(extra.joined(separator: ", ")). Changes are approved only by the user.") }
        guard let operation = args["operation"] as? String, config.operations.contains(operation) else { throw Self.failure("Unsupported settings operation. Changes are approved only by the user.") }
        if let setting = args["setting"] { guard let text = setting as? String, text.count <= config.settingIdLimit else { throw Self.failure("setting must be a setting id.") } }
        if let value = args["value"] { guard let text = value as? String, ["on", "off"].contains(text) else { throw Self.failure("value must be on or off.") } }
        if let panel = args["panel"] { guard let text = panel as? String, config.panels.contains(text) else { throw Self.failure("Unknown panel. Use one of: " + config.panels.joined(separator: ", ")) } }
    }
    /// The settings this device has, with current values.
    func list() -> [[String: Any]] {
        config.forClient(client).map { setting in
            var row: [String: Any] = ["id": setting.id, "label": setting.label, "type": setting.type, "needs": setting.needs, "destructive": setting.destructive,
                                      "available": host?.settingAvailable(setting.id) ?? false]
            row["value"] = host?.settingValue(setting.id) ?? NSNull()
            return row
        }
    }
    /// The question for a change: "Turn off X? Say yes or no.", or the action or destructive wording.
    func prompt(_ setting: SettingEntry, value: String?) -> String {
        let key = setting.destructive ? "destructive" : setting.isToggle ? (value == "off" ? "off" : "on") : "action"
        return SettingsConfig.fill(config.prompts[key] ?? "{label}? Say yes or no.", ["label": setting.label])
    }
    /// The same sentence without the question, for a group of several changes.
    func summary(_ setting: SettingEntry, value: String?) -> String { setting.isToggle ? "Turn \(value == "off" ? "off" : "on") \(setting.label)" : setting.label }
    func tool(_ args: [String: Any]) async -> [String: Any] {
        do {
            try checkArgs(args)
            switch args["operation"] as? String ?? "" {
            case "list": return ["status": "ok", "settings": list()]
            case "open":
                guard let panel = args["panel"] as? String else { throw Self.failure("open needs a panel: " + config.panels.joined(separator: ", ")) }
                guard host?.openPanel(panel) == true else { return ["status": "unavailable", "panel": panel, "message": "This device doesn't have that panel."] }
                return ["status": "opened", "panel": panel]
            default: return prepare(args)
            }
        } catch { return ["status": "error", "error": error.orbitMessage] }
    }
    private func prepare(_ args: [String: Any]) -> [String: Any] {
        guard let id = args["setting"] as? String, let setting = config.setting(id) else { return ["status": "error", "error": "Unknown setting. Call list to see the settings."] }
        guard setting.clients.contains(client) else { return ["status": "unavailable", "setting": id, "message": SettingsConfig.fill(config.replies["unavailable"] ?? "", ["label": setting.label])] }
        guard host?.settingAvailable(id) == true else {
            let first = setting.requires.flatMap { config.setting($0) }.map { "Turn on \($0.label) first." } ?? "That isn't possible right now."
            return ["status": "unavailable", "setting": id, "message": first]
        }
        let value = args["value"] as? String
        if setting.isToggle { guard value != nil else { return ["status": "error", "error": "A toggle needs value on or off."] } }
        else if value != nil { return ["status": "error", "error": "\(setting.label) is an action; leave value out."] }
        if setting.isToggle, let value, host?.settingValue(id) == value { return ["status": "unchanged", "setting": id, "value": value, "message": "\(setting.label) is already \(value)."] }
        let reviewId = UUID().uuidString.lowercased()
        let member = GroupMember(source: .settings, id: reviewId, summary: summary(setting, value: value), targets: [], voice: true, tap: true, expiresAt: Date().addingTimeInterval(600).timeIntervalSince1970)
        guard let group else { return ["status": "error", "error": "Settings can't be changed right now."] }
        group.add(member); pending[reviewId] = Pending(setting: setting, value: value)
        var out: [String: Any] = ["status": "review_required", "setting": id, "reviewId": reviewId, "summary": member.summary]
        if let value { out["value"] = value }
        Confirm.decorate(&out, prompt: prompt(setting, value: value), fallback: member, rules: confirm)
        return out
    }
    /// The user's yes (card, spoken or typed) or no for a prepared change.
    var groupActions: MemberActions {
        MemberActions(approve: { [weak self] member, _ in try await self?.approve(member.id) },
                      reject: { [weak self] member, _ in self?.pending[member.id] = nil })
    }
    func approve(_ reviewId: String) async throws {
        guard let item = pending.removeValue(forKey: reviewId), let host else { throw Self.failure("That change is no longer waiting.") }
        let result = try await host.applySetting(item.setting.id, value: item.value)
        notify(Self.reply(result, item.setting, replies: config.replies))
    }
    /// The status line for what applying did (settings.json `replies`).
    static func reply(_ result: SettingApply, _ setting: SettingEntry, replies: [String: String]) -> String {
        switch result {
        case .applied(let state): return SettingsConfig.fill(replies["applied"] ?? "", ["label": setting.label, "state": state])
        case .ran: return SettingsConfig.fill(replies["ran"] ?? "", ["label": setting.label])
        case .requiresTap(let reason): return SettingsConfig.fill(replies["requiresTap"] ?? "", ["label": setting.label, "reason": reason])
        }
    }
    /// The settings of this device as controls for the spoken and typed matcher. A toggle is on the list only when available.
    func controls(run: @escaping (SettingEntry, ControlAction) -> Void) -> [VoiceControlRegistry.Entry] {
        config.forClient(client).filter { host?.settingAvailable($0.id) == true }.map { setting in
            VoiceControlRegistry.Entry(control: VoiceControl(id: "setting:\(setting.id)", label: setting.label, kind: setting.isToggle ? .toggle : .button, aliases: setting.aliases, destructive: setting.destructive),
                                       run: { action in run(setting, action) }, setting: true)
        }
    }
}
