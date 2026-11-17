import Foundation

enum DeviceTime {
    static func failure(_ text: String) -> NSError { NSError(domain: "OrbitTime", code: 1, userInfo: [NSLocalizedDescriptionKey: text]) }
    static func parse(_ text: String) -> Date? {
        let format = ISO8601DateFormatter(); format.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return format.date(from: text) ?? ISO8601DateFormatter().date(from: text)
    }
    static func canonical(_ date: Date) -> String {
        let format = ISO8601DateFormatter(); format.timeZone = TimeZone(secondsFromGMT: 0)
        format.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return format.string(from: date)
    }
    static func canonical(_ text: String) throws -> String {
        guard let date = parse(text) else { throw failure("A timestamp must include a valid date and offset.") }
        return canonical(date)
    }
    static func local(_ date: Date, zone: TimeZone = .autoupdatingCurrent) -> String {
        let format = DateFormatter(); format.locale = Locale(identifier: "en_US_POSIX"); format.calendar = Calendar(identifier: .gregorian)
        format.timeZone = zone; format.dateFormat = "yyyy-MM-dd'T'HH:mm:ss.SSSxxx"
        return format.string(from: date)
    }
    static func clock(now: Date = Date(), zone: TimeZone = .autoupdatingCurrent) -> [String: String] {
        let weekday = DateFormatter(); weekday.locale = Locale(identifier: "en_US_POSIX"); weekday.timeZone = zone; weekday.dateFormat = "EEEE"
        let localNow = local(now, zone: zone)
        return ["now": canonical(now), "timezone": zone.identifier, "localNow": localNow, "localDate": String(localNow.prefix(10)),
                "weekday": weekday.string(from: now), "utcOffset": String(localNow.suffix(6))]
    }
    static func instruction() -> String {
        let json = (try? JSONSerialization.data(withJSONObject: clock(), options: [.sortedKeys])).flatMap { String(data: $0, encoding: .utf8) } ?? ""
        return "Device clock: \(json). For current time/date questions, relative calendar dates, and Google Calendar tasks, call manage_reminders with action=clock for a fresh device clock. UTC now is not the local clock."
    }
    static func resolveLocal(_ text: String, utcOffset: String? = nil, zone: TimeZone = .autoupdatingCurrent) throws -> Date {
        let expression = try NSRegularExpression(pattern: #"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?$"#)
        guard let match = expression.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) else { throw failure("Use dueLocal as YYYY-MM-DDTHH:mm:ss without a timezone or offset.") }
        func part(_ index: Int) -> String { Range(match.range(at: index), in: text).map { String(text[$0]) } ?? "" }
        let parts = (1...6).map { Int(part($0)) ?? 0 }
        let milliseconds = Int((part(7) + "000").prefix(3)) ?? 0
        let fields: Set<Calendar.Component> = [.year, .month, .day, .hour, .minute, .second]
        let wanted = DateComponents(year: parts[0], month: parts[1], day: parts[2], hour: parts[3], minute: parts[4], second: parts[5])
        var utc = Calendar(identifier: .gregorian); utc.timeZone = TimeZone(secondsFromGMT: 0)!
        func sameFields(_ value: DateComponents) -> Bool { fields.allSatisfy { value.value(for: $0) == wanted.value(for: $0) } }
        guard parts[0] >= 1, parts[0] <= 9999, let nominal = utc.date(from: wanted), sameFields(utc.dateComponents(fields, from: nominal)) else { throw failure("Choose a valid calendar date and local time.") }
        var calendar = Calendar(identifier: .gregorian); calendar.timeZone = zone
        let anchor = nominal.addingTimeInterval(-3 * 86400)
        let dates = [Calendar.RepeatedTimePolicy.first, .last].compactMap { calendar.nextDate(after: anchor, matching: wanted, matchingPolicy: .strict, repeatedTimePolicy: $0, direction: .forward) }
            .filter { sameFields(calendar.dateComponents(fields, from: $0)) }
        let candidates = Array(Set(dates)).sorted()
        guard !candidates.isEmpty else { throw failure("That local time does not exist in \(zone.identifier) because the clock changes. Ask for another time.") }
        let matching = candidates.filter { utcOffset == nil || String(local($0, zone: zone).suffix(6)) == utcOffset }
        guard matching.count == 1 else { throw failure("Use this device's timezone \(zone.identifier). Ask which occurrence is intended and use utcOffset. Available offsets: \(candidates.map { String(local($0, zone: zone).suffix(6)) }.joined(separator: ", ")).") }
        return matching[0].addingTimeInterval(Double(milliseconds) / 1000)
    }
    static func schedule(_ args: [String: Any], now: Date = Date(), zone: TimeZone = .autoupdatingCurrent) throws -> Date? {
        guard args["dueAt"] == nil && args["timezone"] == nil else { throw failure("Use dueLocal without an offset, or delayMinutes. Orbit resolves the device timezone; do not supply dueAt or timezone.") }
        guard args["dueLocal"] == nil || args["delayMinutes"] == nil else { throw failure("Use dueLocal or delayMinutes, not both.") }
        if let value = args["delayMinutes"] {
            guard let delay = value as? Double, delay.isFinite, delay > 0, delay <= 525600, args["utcOffset"] == nil else { throw failure("Use a positive delayMinutes without a local time or offset.") }
            return now.addingTimeInterval(delay * 60)
        }
        if let value = args["dueLocal"] {
            guard let text = value as? String, args["utcOffset"] == nil || args["utcOffset"] is String else { throw failure("Use a local date/time string and an optional UTC offset string.") }
            return try resolveLocal(text, utcOffset: args["utcOffset"] as? String, zone: zone)
        }
        guard args["utcOffset"] == nil else { throw failure("utcOffset needs a dueLocal time.") }
        return nil
    }
}
