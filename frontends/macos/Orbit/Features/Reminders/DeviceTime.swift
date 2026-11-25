import Foundation

enum DeviceTime {
    static func failure(_ text: String) -> NSError { NSError(domain: "OrbitTime", code: 1, userInfo: [NSLocalizedDescriptionKey: text]) }
    static let tooFar = "That date is too far in the future."
    static let past = "That time has already passed. Ask the user for a time in the future."
    static let noSuchDate = "That date doesn't exist."
    static let badOffset = "That time zone offset isn't valid."
    /// 9999-12-31T23:59:59.999Z and 0001-01-01T00:00:00Z, the RFC 3339 four-digit-year range.
    static let latest = Date(timeIntervalSince1970: 253402300799.999), earliest = Date(timeIntervalSince1970: -62135596800)
    private static var utcCalendar: Calendar { var calendar = Calendar(identifier: .gregorian); calendar.timeZone = TimeZone(secondsFromGMT: 0)!; return calendar }
    /// Seconds east of UTC for Z, ±HH:MM or ±HHMM (hours ≤ 14, minutes ≤ 59, total ≤ 14:00); nil for anything else.
    static func offsetSeconds(_ text: String) -> Int? {
        if text == "Z" { return 0 }
        let scalars = Array(text.unicodeScalars), digits = CharacterSet(charactersIn: "0123456789")
        guard scalars.count == 5 || scalars.count == 6, scalars[0] == "+" || scalars[0] == "-" else { return nil }
        var body = Array(scalars.dropFirst())
        if body.count == 5 { guard body[2] == ":" else { return nil }; body.remove(at: 2) }
        guard body.count == 4, body.allSatisfy({ digits.contains($0) }), let hours = Int(String(String.UnicodeScalarView(body[0...1]))), let minutes = Int(String(String.UnicodeScalarView(body[2...3]))),
              hours <= 14, minutes <= 59, hours * 60 + minutes <= 14 * 60 else { return nil }
        return (scalars[0] == "-" ? -1 : 1) * (hours * 3600 + minutes * 60)
    }
    /// Strict RFC 3339: real calendar date, hour 00–23, offset Z/±HH:MM/±HHMM, no surrounding text or trailing newline.
    static func strictParse(_ text: String) throws -> Date {
        guard let expression = try? NSRegularExpression(pattern: #"\A(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(Z|[+-][0-9:]*)\z"#),
              let match = expression.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) else { throw failure("A timestamp must include a valid date and time zone offset.") }
        func part(_ index: Int) -> String { Range(match.range(at: index), in: text).map { String(text[$0]) } ?? "" }
        guard let offset = offsetSeconds(part(8)) else { throw failure(badOffset) }
        let parts = (1...6).map { Int(part($0)) ?? 0 }
        let wanted = DateComponents(year: parts[0], month: parts[1], day: parts[2], hour: parts[3], minute: parts[4], second: parts[5])
        let calendar = utcCalendar
        guard parts[0] >= 1, let base = calendar.date(from: wanted) else { throw failure(noSuchDate) }
        let back = calendar.dateComponents([.year, .month, .day, .hour, .minute, .second], from: base)
        guard back.year == parts[0], back.month == parts[1], back.day == parts[2], back.hour == parts[3], back.minute == parts[4], back.second == parts[5] else { throw failure(noSuchDate) }
        let milliseconds = Double(Int((part(7) + "000").prefix(3)) ?? 0) / 1000
        let date = base.addingTimeInterval(milliseconds - Double(offset))
        guard date <= latest else { throw failure(tooFar) }
        guard date >= earliest else { throw failure(noSuchDate) }
        return date
    }
    static func parse(_ text: String) -> Date? { try? strictParse(text) }
    /// Canonical UTC text with milliseconds; never more than four year digits (out-of-range dates clamp).
    static func canonical(_ date: Date) -> String {
        let format = ISO8601DateFormatter(); format.timeZone = TimeZone(secondsFromGMT: 0)
        format.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return format.string(from: min(max(date, earliest), latest))
    }
    static func canonical(_ text: String) throws -> String { canonical(try strictParse(text)) }
    static func local(_ date: Date, zone: TimeZone = .autoupdatingCurrent) -> String {
        let format = DateFormatter(); format.locale = Locale(identifier: "en_US_POSIX"); format.calendar = Calendar(identifier: .gregorian)
        format.timeZone = zone; format.dateFormat = "yyyy-MM-dd'T'HH:mm:ss.SSSxxx"
        return format.string(from: min(max(date, earliest), latest))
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
        let expression = try NSRegularExpression(pattern: #"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?\z"#)
        guard let match = expression.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) else { throw failure("Give the local date and time as YYYY-MM-DDTHH:mm:ss, without a time zone.") }
        func part(_ index: Int) -> String { Range(match.range(at: index), in: text).map { String(text[$0]) } ?? "" }
        let parts = (1...6).map { Int(part($0)) ?? 0 }
        let milliseconds = Int((part(7) + "000").prefix(3)) ?? 0
        let fields: Set<Calendar.Component> = [.year, .month, .day, .hour, .minute, .second]
        let wanted = DateComponents(year: parts[0], month: parts[1], day: parts[2], hour: parts[3], minute: parts[4], second: parts[5])
        var utc = Calendar(identifier: .gregorian); utc.timeZone = TimeZone(secondsFromGMT: 0)!
        func sameFields(_ value: DateComponents) -> Bool { fields.allSatisfy { value.value(for: $0) == wanted.value(for: $0) } }
        guard parts[0] >= 1, parts[0] <= 9999, let nominal = utc.date(from: wanted), sameFields(utc.dateComponents(fields, from: nominal)) else { throw failure(noSuchDate) }
        var calendar = Calendar(identifier: .gregorian); calendar.timeZone = zone
        let anchor = nominal.addingTimeInterval(-3 * 86400)
        let dates = [Calendar.RepeatedTimePolicy.first, .last].compactMap { calendar.nextDate(after: anchor, matching: wanted, matchingPolicy: .strict, repeatedTimePolicy: $0, direction: .forward) }
            .filter { sameFields(calendar.dateComponents(fields, from: $0)) }
        let candidates = Array(Set(dates)).sorted()
        guard !candidates.isEmpty else { throw failure("That local time does not exist in \(zone.identifier) because the clock changes. Ask for another time.") }
        var wantedOffset: String?
        if let utcOffset {
            guard let seconds = offsetSeconds(utcOffset) else { throw failure(badOffset) }
            wantedOffset = String(format: "%@%02d:%02d", seconds < 0 ? "-" : "+", abs(seconds) / 3600, abs(seconds) % 3600 / 60)
        }
        let matching = candidates.filter { wantedOffset == nil || String(local($0, zone: zone).suffix(6)) == wantedOffset }
        guard matching.count == 1 else { throw failure("That local time happens twice in \(zone.identifier). Ask which one is meant. Available offsets: \(candidates.map { String(local($0, zone: zone).suffix(6)) }.joined(separator: ", ")).") }
        let result = matching[0].addingTimeInterval(Double(milliseconds) / 1000)
        guard result <= latest else { throw failure(tooFar) }
        return result
    }
    private static func isBool(_ value: Any) -> Bool { (value as? NSNumber).map { CFGetTypeID($0) == CFBooleanGetTypeID() } ?? false }
    /// The due time a reminder call asks for: `delayMinutes` or `dueLocal` (+ optional `utcOffset`). With `requireFuture`, a time more than 60 s before `now` is refused.
    static func schedule(_ args: [String: Any], now: Date = Date(), zone: TimeZone = .autoupdatingCurrent, requireFuture: Bool = false) throws -> Date? {
        guard args["dueAt"] == nil && args["timezone"] == nil else { throw failure("Give the time as a local date and time or a number of minutes from now. Orbit uses this device's time zone.") }
        guard args["dueLocal"] == nil || args["delayMinutes"] == nil else { throw failure("Give either a local date and time or a number of minutes, not both.") }
        var due: Date?
        if let value = args["delayMinutes"] {
            guard !isBool(value), let number = value as? NSNumber, number.doubleValue.isFinite, number.doubleValue > 0 else { throw failure("Use a positive number of minutes.") }
            guard number.doubleValue <= 525600, args["utcOffset"] == nil else { throw failure("Use a number of minutes up to 525,600 (one year), without a local time.") }
            due = now.addingTimeInterval(number.doubleValue * 60)
        } else if let value = args["dueLocal"] {
            guard let text = value as? String, args["utcOffset"] == nil || args["utcOffset"] is String else { throw failure("Give the local date and time as text, and the time zone offset as text if needed.") }
            due = try resolveLocal(text, utcOffset: args["utcOffset"] as? String, zone: zone)
        } else {
            guard args["utcOffset"] == nil else { throw failure("A time zone offset needs a local date and time.") }
            return nil
        }
        if requireFuture, let due, due < now.addingTimeInterval(-60) { throw failure(past) }
        return due
    }
}
/// The arguments of a manage_reminders call, checked before anything is queued: known fields only, exact types, a future due time.
struct ReminderCall {
    static let fields: Set<String> = ["action", "id", "revision", "title", "includeHistory", "offset", "dueLocal", "utcOffset", "delayMinutes"]
    static let actions = ["clock", "create", "list", "edit", "complete", "cancel", "snooze", "reopen"]
    static let notFound = "Reminder not found."
    static let changed = "This reminder changed. Review the latest version before editing."
    let action: String
    let id: String?
    let revision: Int?
    let title: String?
    let includeHistory: Bool
    let offset: Int
    let due: Date?
    private static func number(_ value: Any?) -> NSNumber? {
        guard let value, !(value is NSNull), let n = value as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
        return n
    }
    /// A whole number (2 and 2.0), not a Bool, string, fraction or out-of-range value.
    static func integer(_ value: Any?) -> Int? {
        guard let n = number(value), n.doubleValue.isFinite, n.doubleValue == n.doubleValue.rounded(), abs(n.doubleValue) < 9e15 else { return nil }
        return Int(n.doubleValue)
    }
    init(_ args: [String: Any], now: Date = Date(), zone: TimeZone = .autoupdatingCurrent) throws {
        guard Set(args.keys).isSubset(of: Self.fields) else { throw DeviceTime.failure("That reminder request has something Orbit doesn’t support.") }
        guard let action = args["action"] as? String, Self.actions.contains(action) else { throw DeviceTime.failure(args["action"] is String ? "Unknown reminder action." : "Choose a reminder action.") }
        self.action = action
        if let value = args["includeHistory"] {
            guard let flag = value as? NSNumber, CFGetTypeID(flag) == CFBooleanGetTypeID() else { throw DeviceTime.failure("Say yes or no for including past reminders.") }
            includeHistory = flag.boolValue
        } else { includeHistory = false }
        if let value = args["offset"] {
            guard let n = Self.integer(value), n >= 0 else { throw DeviceTime.failure("Use a whole number, 0 or more, to continue the list.") }
            offset = n
        } else { offset = 0 }
        if let value = args["id"] { guard let text = value as? String, !text.isEmpty else { throw DeviceTime.failure(Self.notFound) }; id = text } else { id = nil }
        if let value = args["revision"] { guard let n = Self.integer(value) else { throw DeviceTime.failure(Self.changed) }; revision = n } else { revision = nil }
        if let value = args["title"] { guard let text = value as? String else { throw DeviceTime.failure("Use a title between 1 and 200 characters.") }; title = text } else { title = nil }
        let timed = ["create", "edit", "snooze"].contains(action)
        due = ["clock", "create", "edit", "snooze"].contains(action) ? try DeviceTime.schedule(args, now: now, zone: zone, requireFuture: timed) : nil
        if action == "edit" && title == nil && due == nil { throw DeviceTime.failure("Say what to change: a new title or a new time.") }
    }
}
