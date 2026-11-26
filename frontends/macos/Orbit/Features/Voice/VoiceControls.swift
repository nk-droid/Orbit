import Foundation
/// Card buttons, settings rows and toggles named in the user's own words (docs/features/confirmations.md "Buttons and settings by voice or
/// typing"). Pure rules from shared/config/settings.json `controls`, replayed against shared/fixtures/voice-controls.json by
/// scripts/check-voice-controls.swift. Mirrors frontends/web/src/lib/voice-controls.ts. The words come from the speech transcript or the typed
/// message only, never from model output or tool arguments.

/// One control the user could name: a visible card or settings control, or a setting registered from settings.json.
struct VoiceControl: Equatable, Sendable {
    enum Kind: String, Sendable { case button, toggle }
    var id: String
    var label: String
    var kind: Kind = .button
    var aliases: [String] = []
    /// Asks "… This can't be undone. Say yes or no." before running (settings.json `destructive`); a label in `controls.confirm` does too.
    var destructive = false
}
enum ControlAction: Equatable, Sendable { case press, toggle(on: Bool) }
enum ControlMatch: Equatable, Sendable {
    case press(VoiceControl)
    case toggle(VoiceControl, on: Bool)
    case confirm(VoiceControl)
    case ambiguous(label: String)
}
/// `settings.json` as a whole: the `orbit_settings` tool text, the settings list, and the `controls` grammar.
struct SettingEntry: Equatable, Sendable {
    var id: String, label: String, type: String
    var aliases: [String], clients: [String]
    var needs: String, destructive: Bool, requires: String?
    var isToggle: Bool { type == "toggle" }
}
struct SettingsConfig: @unchecked Sendable {
    let config: [String: Any]
    init(_ config: [String: Any]) { self.config = config }
    init(url: URL) throws {
        guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { throw NSError(domain: "OrbitSettings", code: 1, userInfo: [NSLocalizedDescriptionKey: "The settings list is unreadable. Rebuild Orbit."]) }
        self.init(value)
    }
    /// Loaded once from the app bundle (Settings.json). Without it nothing matches. The checks set it from the repo's file.
    nonisolated(unsafe) static var shared: SettingsConfig = {
        guard let url = Bundle.main.url(forResource: "Settings", withExtension: "json"), let value = try? SettingsConfig(url: url) else { return SettingsConfig([:]) }
        return value
    }()
    #if os(macOS)
    static let client = "macos"
    #else
    static let client = "ios"
    #endif
    var name: String { config["name"] as? String ?? "orbit_settings" }
    var description: String { config["description"] as? String ?? "" }
    var instruction: String { config["instruction"] as? String ?? "" }
    var operations: [String] { config["operations"] as? [String] ?? [] }
    var panels: [String] { config["panels"] as? [String] ?? [] }
    var modelFields: [String] { config["modelFields"] as? [String] ?? [] }
    var settingIdLimit: Int { (config["limits"] as? [String: Any])?["settingId"] as? Int ?? 64 }
    var prompts: [String: String] { config["prompts"] as? [String: String] ?? [:] }
    var replies: [String: String] { config["replies"] as? [String: String] ?? [:] }
    var all: [SettingEntry] {
        (config["settings"] as? [[String: Any]] ?? []).compactMap { row in
            guard let id = row["id"] as? String, let label = row["label"] as? String else { return nil }
            return SettingEntry(id: id, label: label, type: row["type"] as? String ?? "action", aliases: row["aliases"] as? [String] ?? [], clients: row["clients"] as? [String] ?? [],
                                needs: row["needs"] as? String ?? "none", destructive: row["destructive"] as? Bool == true, requires: row["requires"] as? String)
        }
    }
    func setting(_ id: String) -> SettingEntry? { all.first { $0.id == id } }
    /// The settings this client has (the `clients` list names macos or ios).
    func forClient(_ client: String = SettingsConfig.client) -> [SettingEntry] { all.filter { $0.clients.contains(client) } }
    /// Fills `{label}`, `{state}`, `{reason}` in a prompt or reply.
    static func fill(_ template: String, _ values: [String: String]) -> String {
        var text = template
        for (key, value) in values { text = text.replacingOccurrences(of: "{\(key)}", with: value) }
        return text
    }
    var controls: ControlsConfig { ControlsConfig(config["controls"] as? [String: Any] ?? [:]) }
}
/// The `controls` grammar of settings.json.
struct ControlsConfig: @unchecked Sendable {
    let maxWords: Int
    let verbs: [[String]], on: [[String]], off: [[String]]
    let excluded: Set<String>, confirm: Set<String>
    let replies: [String: String]
    init(_ config: [String: Any]) {
        func phrases(_ key: String) -> [[String]] { (config[key] as? [String] ?? []).map { VoiceApproval.normalize($0).split(separator: " ").map(String.init) }.filter { !$0.isEmpty } }
        maxWords = config["maxWords"] as? Int ?? 10
        verbs = phrases("verbs").sorted { $0.count > $1.count }
        on = phrases("on"); off = phrases("off")
        excluded = Set((config["excluded"] as? [String] ?? []).map(VoiceApproval.normalize))
        confirm = Set((config["confirm"] as? [String] ?? []).map(VoiceApproval.normalize))
        replies = config["replies"] as? [String: String] ?? [:]
    }
    func reply(_ key: String, _ label: String) -> String { SettingsConfig.fill(replies[key] ?? "", ["label": ControlText.shown(label)]) }
}
enum ControlText {
    /// A label as said back: no trailing ellipsis or arrow.
    static func shown(_ label: String) -> String { label.trimmingCharacters(in: CharacterSet(charactersIn: "…↗✦×− .")).trimmingCharacters(in: .whitespaces) }
    static func name(_ text: String) -> String { VoiceApproval.normalize(text) }
}

/// The control the user's words name, or nil (the message just goes to the assistant). Exactly one visible control must match; two or more
/// give `.ambiguous`. A toggle command ("turn off X", "enable X", "turn X on") matches only toggles, a press only buttons. Labels in
/// `controls.excluded` never match. Pure: `controls` are the ones on screen (and the registered settings) right now.
func matchControl(_ text: String, _ controls: [VoiceControl], config: ControlsConfig = SettingsConfig.shared.controls) -> ControlMatch? {
    var words = ControlText.name(text).split(separator: " ").map(String.init)
    guard !words.isEmpty, words.count <= config.maxWords else { return nil }
    if words.first == "please" { words.removeFirst() }
    if words.last == "please" { words.removeLast() }
    guard !words.isEmpty else { return nil }
    let eligible = controls.filter { !config.excluded.contains(ControlText.name($0.label)) }
    func names(_ control: VoiceControl) -> Set<String> { Set(([control.label] + control.aliases).map(ControlText.name)) }
    func startsWith(_ phrase: [String]) -> Bool { words.count > phrase.count && Array(words.prefix(phrase.count)) == phrase }
    func resolve(_ found: [VoiceControl], _ make: (VoiceControl) -> ControlMatch) -> ControlMatch? {
        var seen = Set<String>(), unique: [VoiceControl] = []
        for control in found where seen.insert(control.id).inserted { unique.append(control) }
        if unique.count == 1 { return make(unique[0]) }
        return unique.isEmpty ? nil : .ambiguous(label: ControlText.shown(unique[0].label))
    }
    // Toggle: "turn on|switch on|enable X", "turn off|switch off|disable X", "turn X on", "turn X off".
    var toggle: (target: String, on: Bool)?
    for (phrases, value) in [(config.on, true), (config.off, false)] where toggle == nil {
        if let phrase = phrases.first(where: startsWith) { toggle = (words.dropFirst(phrase.count).joined(separator: " "), value) }
    }
    if toggle == nil, words.count >= 3, let first = words.first, Set((config.on + config.off).compactMap(\.first)).contains(first), let last = words.last, last == "on" || last == "off" {
        toggle = (words.dropFirst().dropLast().joined(separator: " "), last == "on")
    }
    if let toggle, let match = resolve(eligible.filter { $0.kind == .toggle && names($0).contains(toggle.target) }, { .toggle($0, on: toggle.on) }) { return match }
    // Press: the whole text, or after one leading verb (with an optional "on" or "the") and one trailing "button".
    var candidates: [[String]] = [words]
    if let verb = config.verbs.first(where: startsWith) {
        var rest = Array(words.dropFirst(verb.count))
        if rest.first == "on" || rest.first == "the", rest.count > 1 { rest.removeFirst() }
        candidates.append(rest)
    }
    for candidate in candidates where candidate.last == "button" && candidate.count > 1 { candidates.append(Array(candidate.dropLast())) }
    let joined = Set(candidates.map { $0.joined(separator: " ") })
    return resolve(eligible.filter { $0.kind == .button && !names($0).isDisjoint(with: joined) }) { control in
        config.confirm.contains(ControlText.name(control.label)) || control.destructive ? .confirm(control) : .press(control)
    }
}

/// The confirmation a destructive control asks for: it runs only on the user's next own yes; any other answer cancels it
/// (shared/fixtures/voice-controls.json `confirmFlow`).
@MainActor final class VoiceControlSession {
    private(set) var pending: VoiceControl?
    private var askedAt = Date.distantPast
    private let approval: () -> VoiceApproval
    private let config: () -> ControlsConfig
    /// A question left unanswered this long is dropped.
    var timeout: TimeInterval = 120
    init(approval: @escaping () -> VoiceApproval = { (try? NotionModel.bundled().voiceApproval) ?? VoiceApproval([:]) }, config: @escaping () -> ControlsConfig = { SettingsConfig.shared.controls }) {
        self.approval = approval; self.config = config
    }
    /// True while a destructive control waits for the user's answer.
    var asking: Bool { pending != nil && Date().timeIntervalSince(askedAt) < timeout }
    /// What the user's own words did: the status line to show, or nil (nothing matched, the message just goes to the assistant).
    /// `run` performs the control exactly as its button or toggle does.
    func hear(_ text: String, controls: [VoiceControl], now: Date = Date(), run: (VoiceControl, ControlAction) -> Void) -> String? {
        let config = config()
        if let waiting = pending {
            pending = nil
            if now.timeIntervalSince(askedAt) < timeout {
                if approval().decide(text) == "yes" { run(waiting, .press); return config.reply("done", waiting.label) }
                return config.reply("cancelled", waiting.label)
            }
        }
        switch matchControl(text, controls, config: config) {
        case nil: return nil
        case .ambiguous(let label)?: return config.reply("ambiguous", label)
        case .press(let control)?: run(control, .press); return config.reply("done", control.label)
        case .toggle(let control, let on)?: run(control, .toggle(on: on)); return config.reply("done", control.label)
        case .confirm(let control)?: pending = control; askedAt = now; return config.reply("confirm", control.label)
        }
    }
    func cancel() { pending = nil }
}

/// The controls on screen right now. Views register while they are shown (`.voiceControl`, `.voiceToggle`); the window registers the settings
/// it can apply even when their rows are not on screen. A spoken or typed command runs only when exactly one control has that name.
@MainActor final class VoiceControlRegistry {
    static let shared = VoiceControlRegistry()
    struct Entry {
        var control: VoiceControl
        var run: (ControlAction) -> Void
        /// A setting from settings.json rather than a control on screen; a visible control with the same label replaces it.
        var setting = false
    }
    private var shown: [String: [Entry]] = [:]
    private var providers: [String: () -> [Entry]] = [:]
    func set(owner: String, _ entries: [Entry]) { shown[owner] = entries.isEmpty ? nil : entries }
    func withdraw(owner: String) { shown[owner] = nil; providers[owner] = nil }
    func provide(owner: String, _ provider: @escaping () -> [Entry]) { providers[owner] = provider }
    /// Visible controls plus the registered settings, a setting dropped when a visible control has its label. Visible controls whose label is a
    /// setting's gain that setting's aliases ("learning" for Learn from conversations).
    func entries(settings: SettingsConfig = .shared) -> [Entry] {
        let visible = shown.values.flatMap { $0 }, provided = providers.values.flatMap { $0() }
        let byLabel = Dictionary(settings.all.map { (ControlText.name($0.label), $0) }, uniquingKeysWith: { first, _ in first })
        let labels = Set(visible.map { ControlText.name($0.control.label) })
        var out = visible.map { entry -> Entry in
            var entry = entry
            if let setting = byLabel[ControlText.name(entry.control.label)] { entry.control.aliases = Array(Set(entry.control.aliases + setting.aliases)).sorted(); entry.control.destructive = entry.control.destructive || setting.destructive }
            return entry
        }
        out += provided.filter { !labels.contains(ControlText.name($0.control.label)) }
        return out
    }
    func controls(settings: SettingsConfig = .shared) -> [VoiceControl] { entries(settings: settings).map(\.control) }
    func count(label: String) -> Int { entries().filter { ControlText.name($0.control.label) == ControlText.name(label) }.count }
    /// Runs the control the matcher chose.
    func run(_ control: VoiceControl, _ action: ControlAction, settings: SettingsConfig = .shared) {
        entries(settings: settings).first { $0.control.id == control.id }?.run(action)
    }
}
