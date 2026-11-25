import Foundation

@main enum DeviceTimeCheck {
    struct Case: Decodable { let local: String; let zone: String; let offset: String?; let utc: String? }
    struct Fixtures: Decodable { let valid: [Case]; let invalid: [Case] }
    static func main() throws {
        let fixtures = try JSONDecoder().decode(Fixtures.self, from: Data(contentsOf: URL(fileURLWithPath: "shared/fixtures/timezones.json")))
        for test in fixtures.valid {
            let value = try DeviceTime.resolveLocal(test.local, utcOffset: test.offset, zone: TimeZone(identifier: test.zone)!)
            guard DeviceTime.canonical(value) == test.utc else { throw DeviceTime.failure("\(test.local) in \(test.zone): got \(DeviceTime.canonical(value)), expected \(test.utc!)") }
        }
        for test in fixtures.invalid {
            do { _ = try DeviceTime.resolveLocal(test.local, utcOffset: test.offset, zone: TimeZone(identifier: test.zone)!) }
            catch { continue }
            throw DeviceTime.failure("Invalid local time accepted: \(test.local) in \(test.zone)")
        }
        let now = DeviceTime.parse("2026-11-16T20:00:00.123Z")!
        guard try DeviceTime.canonical("2026-11-16T20:00:00.123456Z") == "2026-11-16T20:00:00.123Z" else { throw DeviceTime.failure("Incorrect legacy fractional-second conversion") }
        let clock = DeviceTime.clock(now: now, zone: TimeZone(identifier: "Asia/Kolkata")!)
        guard clock["localDate"] == "2026-11-17", clock["localNow"] == "2026-11-17T01:30:00.123+05:30", clock["weekday"] == "Tuesday" else { throw DeviceTime.failure("Incorrect local clock conversion") }
        let due = try DeviceTime.schedule(["delayMinutes": 10.0], now: now)!
        guard DeviceTime.canonical(due) == "2026-11-16T20:10:00.123Z" else { throw DeviceTime.failure("Incorrect relative duration") }
        // R2/R3: strict parsing, future-only schedules, four-digit years, plain messages.
        func refused(_ label: String, _ expected: String, _ work: () throws -> Any?) throws {
            do { _ = try work() } catch { guard error.localizedDescription == expected else { throw DeviceTime.failure("\(label): got \"\(error.localizedDescription)\", expected \"\(expected)\"") }; return }
            throw DeviceTime.failure("\(label): accepted")
        }
        for (text, message) in [("2026-02-30T10:00:00Z", "That date doesn't exist."), ("2026-06-30T24:00:00Z", "That date doesn't exist."), ("2026-06-30T10:00:00+99:99", "That time zone offset isn't valid."),
                                ("2026-06-30T10:00:00+14:01", "That time zone offset isn't valid."), ("2026-06-30T10:00:00+05", "That time zone offset isn't valid."), ("2026-06-30T10:00:00z", "A timestamp must include a valid date and time zone offset."),
                                ("2026-06-30T10:00:00Z\n", "A timestamp must include a valid date and time zone offset."), (" 2026-06-30T10:00:00Z", "A timestamp must include a valid date and time zone offset."),
                                ("9999-12-31T23:59:59-12:00", "That date is too far in the future."), ("2026-06-30T10:00:00-15:00", "That time zone offset isn't valid.")] {
            try refused(text, message) { try DeviceTime.canonical(text) }
        }
        for (text, expected) in [("2026-06-30T10:00:00Z", "2026-06-30T10:00:00.000Z"), ("2026-06-30T10:00:00+0530", "2026-06-30T04:30:00.000Z"), ("2026-06-30T10:00:00-04:00", "2026-06-30T14:00:00.000Z"),
                                 ("2026-06-30T10:00:00+14:00", "2026-06-29T20:00:00.000Z"), ("9999-12-31T23:59:59Z", "9999-12-31T23:59:59.000Z"), ("2028-02-29T10:00:00Z", "2028-02-29T10:00:00.000Z")] {
            guard try DeviceTime.canonical(text) == expected else { throw DeviceTime.failure("\(text) did not canonicalise to \(expected)") }
        }
        guard DeviceTime.canonical(Date(timeIntervalSince1970: 253402300800 + 40000)) == "9999-12-31T23:59:59.999Z", DeviceTime.local(Date(timeIntervalSince1970: 253402300800 + 40000), zone: TimeZone(secondsFromGMT: 0)!).hasPrefix("9999-") else { throw DeviceTime.failure("A five-digit year was emitted") }
        let ny = TimeZone(identifier: "America/New_York")!
        try refused("far dueLocal", "That date is too far in the future.") { try DeviceTime.resolveLocal("9999-12-31T23:59:59", zone: ny) }
        try refused("trailing newline", "Give the local date and time as YYYY-MM-DDTHH:mm:ss, without a time zone.") { try DeviceTime.resolveLocal("2026-01-01T10:00\n", zone: ny) }
        try refused("T24:00", "That date doesn't exist.") { try DeviceTime.resolveLocal("2026-06-30T24:00:00", zone: ny) }
        try refused("Feb 30", "That date doesn't exist.") { try DeviceTime.resolveLocal("2026-02-30T10:00:00", zone: ny) }
        try refused("bad local offset", "That time zone offset isn't valid.") { try DeviceTime.resolveLocal("2026-11-01T01:30:00", utcOffset: "+99:00", zone: ny) }
        guard DeviceTime.canonical(try DeviceTime.resolveLocal("2026-11-01T01:30:00", utcOffset: "-0400", zone: ny)) == "2026-11-01T05:30:00.000Z",
              DeviceTime.canonical(try DeviceTime.resolveLocal("2026-11-01T01:30:00", utcOffset: "-05:00", zone: ny)) == "2026-11-01T06:30:00.000Z" else { throw DeviceTime.failure("Offset forms -HHMM and -HH:MM must both select the occurrence") }
        for bad: Any in [true, false, "5", NSNull(), -1.0, 0.0, Double.nan, Double.infinity] {
            try refused("delayMinutes \(bad)", "Use a positive number of minutes.") { try DeviceTime.schedule(["delayMinutes": bad], now: now) }
        }
        try refused("delay NSNumber bool", "Use a positive number of minutes.") { try DeviceTime.schedule(["delayMinutes": NSNumber(value: true)], now: now) }
        guard DeviceTime.canonical(try DeviceTime.schedule(["delayMinutes": NSNumber(value: 5)], now: now)!) == "2026-11-16T20:05:00.123Z" else { throw DeviceTime.failure("A numeric delay must be accepted") }
        let past = "That time has already passed. Ask the user for a time in the future."
        try refused("past dueLocal", past) { try DeviceTime.schedule(["dueLocal": "2026-11-16T14:00:00"], now: now, zone: TimeZone(secondsFromGMT: 0)!, requireFuture: true) }
        try refused("past 5 min", past) { try DeviceTime.schedule(["dueLocal": "2026-11-16T19:55:00"], now: now, zone: TimeZone(secondsFromGMT: 0)!, requireFuture: true) }
        guard try DeviceTime.schedule(["dueLocal": "2026-11-16T19:59:30"], now: now, zone: TimeZone(secondsFromGMT: 0)!, requireFuture: true) != nil else { throw DeviceTime.failure("Within 60 s of now must be accepted") }
        guard try DeviceTime.schedule(["dueLocal": "2026-11-16T19:00:00"], now: now, zone: TimeZone(secondsFromGMT: 0)!) != nil else { throw DeviceTime.failure("Past times are only refused when asked (outbox replay unaffected)") }
        // R4: no internal field names in any message.
        let messages = [DeviceTime.tooFar, DeviceTime.past, DeviceTime.noSuchDate, DeviceTime.badOffset]
            + [["dueAt": "x"], ["dueLocal": "2026-01-01T10:00:00", "delayMinutes": 5.0], ["delayMinutes": 5.0, "utcOffset": "+01:00"], ["utcOffset": "+01:00"], ["dueLocal": 5], ["delayMinutes": 0.0]].compactMap { (args: [String: Any]) -> String? in do { _ = try DeviceTime.schedule(args, now: now); return nil } catch { return error.localizedDescription } }
        for message in messages { for name in ["delayMinutes", "dueLocal", "utcOffset", "dueAt", "timezone"] where message.contains(name) { throw DeviceTime.failure("Message leaks \(name): \(message)") } }
        // W1/R2: the reminder tool's arguments are checked before anything is queued.
        let utc = TimeZone(secondsFromGMT: 0)!
        func call(_ args: [String: Any]) throws -> ReminderCall { try ReminderCall(args, now: now, zone: utc) }
        try refused("unknown field", "That reminder request has something Orbit doesn’t support.") { try call(["action": "create", "title": "x", "delayMinutes": 5.0, "confirm": true]) }
        try refused("proto field", "That reminder request has something Orbit doesn’t support.") { try call(["action": "list", "__proto__": [String: Any]()]) }
        try refused("offset 1.5", "Use a whole number, 0 or more, to continue the list.") { try call(["action": "list", "offset": 1.5]) }
        try refused("offset string", "Use a whole number, 0 or more, to continue the list.") { try call(["action": "list", "offset": "5"]) }
        try refused("offset negative", "Use a whole number, 0 or more, to continue the list.") { try call(["action": "list", "offset": -1]) }
        try refused("offset bool", "Use a whole number, 0 or more, to continue the list.") { try call(["action": "list", "offset": NSNumber(value: true)]) }
        try refused("includeHistory string", "Say yes or no for including past reminders.") { try call(["action": "list", "includeHistory": "true"]) }
        try refused("numeric id", "Reminder not found.") { try call(["action": "complete", "id": 5, "revision": 1]) }
        try refused("string revision", "This reminder changed. Review the latest version before editing.") { try call(["action": "complete", "id": "a", "revision": "3"]) }
        try refused("edit with nothing to change", "Say what to change: a new title or a new time.") { try call(["action": "edit", "id": "a", "revision": 1]) }
        try refused("past create", past) { try call(["action": "create", "title": "x", "dueLocal": "2026-11-16T10:00:00"]) }
        try refused("past edit", past) { try call(["action": "edit", "id": "a", "revision": 1, "dueLocal": "2026-11-16T10:00:00"]) }
        try refused("past snooze", past) { try call(["action": "snooze", "id": "a", "revision": 1, "dueLocal": "2026-11-16T10:00:00"]) }
        try refused("unknown action", "Unknown reminder action.") { try call(["action": "purge"]) }
        try refused("action missing", "Choose a reminder action.") { try call([:]) }
        let listed = try call(["action": "list", "offset": 2.0, "includeHistory": true])
        guard listed.offset == 2, listed.includeHistory else { throw DeviceTime.failure("offset 2.0 and includeHistory true must be accepted") }
        let edited = try call(["action": "edit", "id": "a", "revision": 2, "title": "New"])
        guard edited.title == "New", edited.due == nil, edited.revision == 2 else { throw DeviceTime.failure("An edit with only a title must be accepted") }
        let created = try call(["action": "create", "title": "x", "delayMinutes": 10.0])
        guard created.due != nil else { throw DeviceTime.failure("A create in the future must be accepted") }
        guard try call(["action": "complete", "id": "a", "revision": 1, "dueLocal": "2020-01-01T10:00:00"]).due == nil else { throw DeviceTime.failure("Only create, edit and snooze take a time") }
        guard try call(["action": "clock", "dueLocal": "2026-11-16T10:00:00"]).due != nil else { throw DeviceTime.failure("The clock action may resolve a past local time") }
        print("ORBIT_TIME_CHECK success: Swift shared timezone/DST vectors, fresh clock, and relative durations passed.")
    }
}
