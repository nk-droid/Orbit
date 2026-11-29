import Foundation

/// Pure rules for the prefer-on-device runner (spec: .kiro/specs/hybrid-inference), shared with scripts/check-hybrid.swift.
/// Never used for screen data: screen awareness stays local-only in Features/Screen.
struct HybridTaskModel {
    let settings: [String: Any]
    static let fallbackKey = "orbit.hybrid.cloudFallback"

    init(settings: [String: Any]) { self.settings = settings }
    init(contentsOf url: URL) throws {
        guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { throw Self.failure("The hybrid task settings are unreadable. Rebuild Orbit.") }
        settings = value
    }
    static func bundled() throws -> HybridTaskModel {
        guard let url = Bundle.main.url(forResource: "HybridTasks", withExtension: "json") else { throw failure("The hybrid task settings are missing. Rebuild Orbit.") }
        return try HybridTaskModel(contentsOf: url)
    }
    static func failure(_ message: String, code: Int = 1) -> NSError { NSError(domain: "OrbitHybrid", code: code, userInfo: [NSLocalizedDescriptionKey: message]) }
    enum Code: Int { case localUnavailable = 2, unsupported = 3, invalidOutput = 4, failed = 5 }

    func task(_ name: String) -> [String: Any]? { (settings["tasks"] as? [String: Any])?[name] as? [String: Any] }
    var framing: String { settings["framing"] as? String ?? "" }
    var settingLabel: String { settings["settingLabel"] as? String ?? "Use the cloud when this device can't run it" }
    var settingHelp: String { settings["settingHelp"] as? String ?? "" }
    func label(_ source: String) -> String { (settings["sourceLabels"] as? [String: String])?[source] ?? source }

    /// Where a task runs: "local", "cloud" or "refuse". Replayed from shared/fixtures/hybrid-routing.json.
    func route(_ name: String, platform: String, localReady: Bool, chars: Int, fallback: Bool) -> String {
        guard let task = task(name), (task["platforms"] as? [String] ?? []).contains(platform) else { return "refuse" }
        if (task["local"] as? [String] ?? []).contains(platform), localReady, chars <= task["localChars"] as? Int ?? 0 { return "local" }
        return !(task["cloudModel"] is NSNull) && task["cloudModel"] != nil && fallback ? "cloud" : "refuse"
    }
    func framed(_ text: String) -> String { "\(framing)\nBEGIN DATA\n\(text)\nEND DATA" }

    /// Parses and limits a model's output. JSON may arrive wrapped in a code fence from Apple's model.
    func check(_ name: String, _ text: String, validate: (Any) -> Bool = { _ in true }) -> Any? {
        guard let task = task(name) else { return nil }
        if task["output"] as? String == "json" {
            var body = text.trimmingCharacters(in: .whitespacesAndNewlines)
            if let start = body.firstIndex(of: "{"), let end = body.lastIndex(of: "}"), start < end { body = String(body[start...end]) }
            guard let value = try? JSONSerialization.jsonObject(with: Data(body.utf8)), value is [String: Any], validate(value) else { return nil }
            return value
        }
        let limit = task["maxChars"] as? Int ?? 4000
        let trimmed = String(text.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "\"“”'")).prefix(limit)).trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty || !validate(trimmed) ? nil : trimmed
    }
    /// The instruction Apple's model sees for a JSON task: the task's own, plus the exact shape to return.
    func localInstruction(_ name: String, instruction: String) -> String {
        guard let shape = task(name)?["jsonShape"] as? String else { return instruction }
        return instruction + "\nRespond with only one JSON object, no other text, shaped like: " + shape
    }

    static func cloudFallbackAllowed(_ defaults: UserDefaults = .standard) -> Bool { defaults.object(forKey: fallbackKey) as? Bool ?? true }

    // Offline reminder capture
    func isReminderRequest(_ text: String) -> Bool {
        let value = text.lowercased().replacingOccurrences(of: "’", with: "'")
        let task = task("offline_reminder") ?? [:]
        return !value.trimmingCharacters(in: .whitespaces).isEmpty && value.count <= task["localChars"] as? Int ?? 500 && (task["keywords"] as? [String] ?? []).contains { value.contains($0) }
    }
}

/// The pure part: turn the model's JSON into a validated draft with the reminder rules (requirement 5.3).
enum OfflineCaptureModel {
    /// "in 20 minutes", "after an hour", "2 hours from now". Keep in step with the web's offline-capture.ts.
    private static let relativeTime = #"(?i)\b(?:in|after)\s+(?:about\s+)?(?:an?|half|one|two|three|four|five|six|ten|fifteen|twenty|thirty|\d+)\b[^.]{0,16}?\b(?:min|hour|hr|day|week)|\bfrom now\b"#
    static func draft(from value: [String: Any], text: String, now: Date, zone: TimeZone) throws -> [String: Any]? {
        guard value["isReminder"] as? Bool == true, let title = (value["title"] as? String).map(OrbitText.trimmed), !title.isEmpty else { return nil }
        var delay: [String: Any]?, local: [String: Any]?
        if let minutes = (value["delayMinutes"] as? NSNumber)?.doubleValue, minutes > 0 { delay = ["delayMinutes": minutes.rounded()] }
        if let due = value["dueLocal"] as? String, !due.isEmpty { local = ["dueLocal": due.count == 16 ? due + ":00" : due] }
        // A local model can return both. The user's own words decide: a delay only when they asked for one.
        if delay != nil, local != nil { if text.range(of: relativeTime, options: .regularExpression) == nil { delay = nil } else { local = nil } }
        let args: [String: Any] = delay ?? local ?? [:]
        guard let due = try DeviceTime.schedule(args, now: now, zone: zone) else { throw HybridTaskModel.failure("Orbit couldn’t tell when to remind you. Try “remind me at 6 pm to …” or “in 20 minutes”.") }
        guard due > now else { throw HybridTaskModel.failure("That time has already passed. Try another time.") }
        return args.merging(["title": OrbitText.truncated(title, scalars: 80), "dueAt": DeviceTime.canonical(due), "localDueAt": DeviceTime.local(due, zone: zone), "source": "on_device"]) { $1 }
    }
}
