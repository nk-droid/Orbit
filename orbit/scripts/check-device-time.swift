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
        print("ORBIT_TIME_CHECK success: Swift shared timezone/DST vectors, fresh clock, and relative durations passed.")
    }
}
