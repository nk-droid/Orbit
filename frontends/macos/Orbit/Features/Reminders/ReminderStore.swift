import Combine
import CryptoKit
import Foundation
import UserNotifications

struct OrbitReminder: Codable, Identifiable, Equatable, Sendable {
    var id: String; var title: String; var dueAt: String; var timezone: String
    var status: String; var revision: Int; var dueVersion: Int; var createdAt: String; var updatedAt: String
    var date: Date { Self.parse(dueAt) ?? .distantPast }
    static func parse(_ value: String) -> Date? {
        DeviceTime.parse(value)
    }
    static func iso(_ value: Date) -> String { DeviceTime.canonical(value) }
    func localLabel(_ zone: String = TimeZone.autoupdatingCurrent.identifier) -> String {
        let format = DateFormatter(); format.dateStyle = .medium; format.timeStyle = .short
        format.timeZone = TimeZone(identifier: zone)
        return "\(format.string(from: date)) · \(zone)"
    }
    var dueLabel: String { localLabel() }
    func canonicalized() throws -> OrbitReminder { var row = self; row.dueAt = try DeviceTime.canonical(dueAt); row.createdAt = try DeviceTime.canonical(createdAt); row.updatedAt = try DeviceTime.canonical(updatedAt); return row }
    func forTool() throws -> [String: Any] {
        var value = try JSONSerialization.jsonObject(with: JSONEncoder().encode(self)) as! [String: Any]
        value["localDueAt"] = DeviceTime.local(date); value["displayTimezone"] = TimeZone.autoupdatingCurrent.identifier; value["dueLabel"] = dueLabel
        return value
    }
}

struct ReminderChange: Codable, Identifiable, Sendable {
    var operationId: String; var id: String; var action: String; var expectedRevision: Int
    var title: String?; var dueAt: String?; var timezone: String?; var error: String?; var current: OrbitReminder?
    var body: Data {
        var value = self; value.error = nil; value.current = nil
        return try! JSONEncoder().encode(value)
    }
}

private struct ReminderCache: Codable { let uid: String; let items: [OrbitReminder]; let queue: [ReminderChange] }
private struct ReminderPage: Decodable { let items: [OrbitReminder]; let nextCursor: String? }
private struct ReminderReply: Decodable { let reminder: OrbitReminder }

private final class ReminderNotificationDelegate: NSObject, UNUserNotificationCenterDelegate, @unchecked Sendable {
    static let category = "orbit.reminder", doneAction = "orbit.reminder.done", snoozeAction = "orbit.reminder.snooze"
    /// Set by the store: receives the reminder ID and "complete" or "snooze" for a notification button.
    var onAction: (@Sendable (String, String) -> Void)?
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification, withCompletionHandler completion: @escaping (UNNotificationPresentationOptions) -> Void) {
        completion([.banner, .sound])
    }
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse, withCompletionHandler completion: @escaping () -> Void) {
        let id = response.notification.request.content.userInfo["reminderId"] as? String
        if let id, response.actionIdentifier == Self.doneAction || response.actionIdentifier == Self.snoozeAction {
            onAction?(id, response.actionIdentifier == Self.doneAction ? "complete" : "snooze"); completion(); return
        }
        DispatchQueue.main.async { NotificationCenter.default.post(name: .init("OrbitOpenReminders"), object: id) }
        completion()
    }
}

@MainActor final class ReminderStore: ObservableObject {
    @Published private(set) var items: [OrbitReminder] = []
    @Published private(set) var queue: [ReminderChange] = []
    @Published private(set) var syncing = false
    @Published private(set) var online = false
    @Published private(set) var lastSync: Date?
    @Published private(set) var message = ""
    @Published private(set) var alertStatus = "Alerts are off"
    @Published private(set) var alertsEnabled = false
    @Published private(set) var deviceTimezone = TimeZone.autoupdatingCurrent.identifier
    func refreshDeviceTime() { deviceTimezone = TimeZone.autoupdatingCurrent.identifier }
    private var uid: String?
    private weak var account: AccountStore?
    private var generation = 0
    private var syncAgain = false
    private var poll: Task<Void, Never>?
    private let delegate = ReminderNotificationDelegate()
    private let session = URLSession(configuration: .ephemeral)
    private let center = UNUserNotificationCenter.current()
    private var notificationTask: Task<Void, Never>?

    /// Notification-button actions that arrived before the account was ready; applied once the reminders are loaded.
    private var heldActions: [(String, String)] = []
    init() {
        center.delegate = delegate
        // Done and Snooze (10 minutes) buttons on every reminder notification, on the Mac and on iPhone and iPad.
        center.setNotificationCategories([UNNotificationCategory(identifier: ReminderNotificationDelegate.category, actions: [
            UNNotificationAction(identifier: ReminderNotificationDelegate.doneAction, title: "Done", options: [.foreground]),
            UNNotificationAction(identifier: ReminderNotificationDelegate.snoozeAction, title: "Snooze 10 min", options: [.foreground])
        ], intentIdentifiers: [], options: [])])
        delegate.onAction = { [weak self] id, action in Task { @MainActor in self?.notificationAction(id, action) } }
    }
    private func notificationAction(_ id: String, _ action: String) {
        guard uid != nil, items.contains(where: { $0.id == id }) else { heldActions.append((id, action)); return }
        guard let item = items.first(where: { $0.id == id }), item.status == "pending" else { return }
        do {
            if action == "complete" { try enqueue("complete", id: id, revision: item.revision) }
            else { try enqueue("snooze", id: id, revision: item.revision, due: Date().addingTimeInterval(600), timezone: item.timezone) }
        } catch { message = error.localizedDescription }
    }
    private func applyHeldActions() { let held = heldActions; heldActions = []; for (id, action) in held { notificationAction(id, action) } }

    private func file(_ uid: String) -> URL {
        let name = SHA256.hash(data: Data(uid.utf8)).map { String(format: "%02x", $0) }.joined()
        return FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("com.orbit.macos/reminders", isDirectory: true).appendingPathComponent(name + ".json")
    }
    private func save(_ rows: [OrbitReminder], _ changes: [ReminderChange]) throws {
        let rows = try rows.map { try $0.canonicalized() }
        // Keep old queued request bodies unchanged so committed retries retain their receipt hash.
        guard let uid else { throw failure("Sign in again to save reminders.") }
        let url = file(uid)
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        do {
            try JSONEncoder().encode(ReminderCache(uid: uid, items: rows, queue: changes)).write(to: url, options: .atomic)
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
        } catch { throw failure("Device storage is unavailable. The reminder change was not saved.") }
        items = rows; queue = changes
        requestSchedule()
    }
    private func requestSchedule() {
        let previous = notificationTask
        notificationTask = Task { await previous?.value; await self.schedule() }
    }
    func activate(_ account: AccountStore) async {
        guard !account.restoring else { return }
        let next = account.user?.emailVerified == true ? account.user?.id : nil
        if next == uid && (next != nil || UserDefaults.standard.string(forKey: "orbit.reminders.owner") == nil) { return }
        generation += 1; syncAgain = false; poll?.cancel(); poll = nil
        let activation = generation
        let previous = uid ?? UserDefaults.standard.string(forKey: "orbit.reminders.owner")
        uid = nil
        await notificationTask?.value
        guard generation == activation else { return }
        if let previous, previous != next {
            try? FileManager.default.removeItem(at: file(previous))
            await cancelAlerts(previous)
        }
        guard generation == activation else { return }
        uid = next; self.account = account
        items = []; queue = []; syncing = false; online = false; message = ""; lastSync = nil
        guard let next else { UserDefaults.standard.removeObject(forKey: "orbit.reminders.owner"); return }
        UserDefaults.standard.set(next, forKey: "orbit.reminders.owner")
        if let data = try? Data(contentsOf: file(next)), let saved = try? JSONDecoder().decode(ReminderCache.self, from: data), saved.uid == next {
            items = saved.items.map { (try? $0.canonicalized()) ?? $0 }; queue = saved.queue
        }
        applyHeldActions()
        requestSchedule()
        poll = Task { [weak self] in
            while !Task.isCancelled {
                await self?.sync()
                do { try await Task.sleep(for: .seconds(20)) } catch { break }
            }
        }
    }
    func maySignOut() async -> Bool {
        guard !queue.isEmpty else { return true }
        return await Platform.confirm(title: "Sign out with pending reminder changes?", message: "Local unsynced changes will be discarded. Synced reminders stay in your account.", keep: "Keep working", discard: "Discard and sign out")
    }
    private func failure(_ text: String) -> NSError { NSError(domain: "OrbitReminders", code: 1, userInfo: [NSLocalizedDescriptionKey: text]) }
    private func checkOwner() throws {
        guard let uid, account?.user?.id == uid else { throw failure("The account changed. Sign in again.") }
    }
    private func request(_ path: String, body: Data? = nil, retry: Bool = true) async throws -> (Data, Int) {
        try checkOwner()
        guard let config = Bundle.main.url(forResource: "Service", withExtension: "json"),
              let value = try JSONSerialization.jsonObject(with: Data(contentsOf: config)) as? [String: String],
              let base = value[Platform.serviceKey], let url = URL(string: base + "/reminders" + path), let account else { throw failure("Orbit’s sync server configuration is missing.") }
        var request = URLRequest(url: url); request.timeoutInterval = 10
        request.httpMethod = body == nil ? "GET" : "POST"; request.httpBody = body
        request.setValue("Bearer \(try await account.validIDToken(forceRefresh: !retry))", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        let (data, response) = try await session.data(for: request)
        try checkOwner()
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        if status == 401 && retry { return try await self.request(path, body: body, retry: false) }
        return (data, status)
    }
    @discardableResult func enqueue(_ action: String, id: String? = nil, revision: Int? = nil, title: String? = nil, due: Date? = nil, timezone: String? = nil) throws -> ReminderChange {
        try checkOwner()
        let old = items.first { $0.id == id }
        guard action == "create" || (old != nil && old?.revision == revision) else { throw failure("This reminder changed. Review the latest version before editing.") }
        if let old, queue.contains(where: { $0.id == old.id && $0.error != nil }) { throw failure("Resolve this reminder’s sync conflict first.") }
        let title = title?.trimmingCharacters(in: .whitespacesAndNewlines)
        if let title, title.isEmpty || title.count > 200 { throw failure("Use a title between 1 and 200 characters.") }
        if let timezone, TimeZone(identifier: timezone) == nil { throw failure("Use a valid IANA timezone.") }
        if action == "create" && (title == nil || due == nil || timezone == nil) { throw failure("Choose a title, due date/time, and timezone.") }
        if action == "snooze" && due == nil { throw failure("Choose a new due time.") }
        let identifier = old?.id ?? UUID().uuidString.lowercased(), now = OrbitReminder.iso(Date())
        let change = ReminderChange(operationId: UUID().uuidString.lowercased(), id: identifier, action: action, expectedRevision: old?.revision ?? 0, title: title, dueAt: due.map(OrbitReminder.iso), timezone: timezone)
        let status = ["complete": "completed", "cancel": "cancelled", "reopen": "pending"][action] ?? old?.status ?? "pending"
        let rearm = old.map { (change.dueAt != nil && change.dueAt != OrbitReminder.iso($0.date)) || (status == "pending" && $0.status != "pending") } ?? false
        let item = OrbitReminder(id: identifier, title: title ?? old!.title, dueAt: change.dueAt ?? old!.dueAt, timezone: timezone ?? old!.timezone, status: status,
            revision: (old?.revision ?? 0) + 1, dueVersion: (old?.dueVersion ?? 1) + (rearm ? 1 : 0), createdAt: old?.createdAt ?? now, updatedAt: now)
        try save(items.filter { $0.id != identifier } + [item], queue + [change])
        message = "Saved on this device: \(item.title) — \(item.dueLabel). Sync pending."
        Task { await sync() }
        return change
    }
    func sync() async {
        guard uid != nil else { return }
        if syncing { syncAgain = true; return }
        syncAgain = false
        let current = generation
        syncing = true
        defer { if generation == current { syncing = false; if syncAgain { Task { await sync() } } } }
        do {
            for change in queue {
                if change.error != nil || queue.contains(where: { $0.id == change.id && $0.error != nil }) { continue }
                let (data, status) = try await request("/operations", body: change.body)
                guard generation == current else { return }
                if status == 200 {
                    let result = try JSONDecoder().decode(ReminderReply.self, from: data).reminder
                    let remaining = queue.filter { $0.operationId != change.operationId }
                    let optimistic = items.first { $0.id == result.id }
                    let item = remaining.contains { $0.id == result.id } ? optimistic ?? result : result
                    try save(items.filter { $0.id != result.id } + [item], remaining)
                    message = "Synced: \(result.title) — \(result.dueLabel)"
                } else if [400, 404, 409, 422].contains(status) {
                    let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
                    let detail = json?["detail"] as? [String: Any]
                    var failed = change
                    failed.error = detail?["message"] as? String ?? json?["detail"] as? String ?? "The reminder change was rejected. Review its title and due time."
                    if let object = detail?["current"], let bytes = try? JSONSerialization.data(withJSONObject: object) { failed.current = try? JSONDecoder().decode(OrbitReminder.self, from: bytes) }
                    try save(items, queue.map { $0.operationId == failed.operationId ? failed : $0 })
                } else { throw failure("The sync server is unavailable.") }
            }
            var remote: [OrbitReminder] = [], cursor: String?
            repeat {
                let (data, status) = try await request(cursor.map { "?after=\($0)" } ?? "")
                guard generation == current else { return }
                guard status == 200 else { throw failure("Could not sync your reminders.") }
                let page = try JSONDecoder().decode(ReminderPage.self, from: data)
                remote += page.items; cursor = page.nextCursor
            } while cursor != nil
            let pending = Set(queue.map(\.id))
            try save(remote.filter { !pending.contains($0.id) } + items.filter { pending.contains($0.id) }, queue)
            online = true; lastSync = Date()
        } catch { if current == generation { online = false } }
    }
    func discard(_ id: String) throws {
        let latest = queue.first { $0.id == id && $0.current != nil }?.current
        try save(items.filter { $0.id != id } + (latest.map { [$0] } ?? []), queue.filter { $0.id != id })
        Task { await sync() }
    }
    func enableAlerts() async {
        do {
            let granted = try await center.requestAuthorization(options: [.alert, .sound])
            message = granted ? "\(Platform.deviceNoun) alerts enabled for reminders saved on this device." : Platform.notificationSettingsHint
            requestSchedule(); await notificationTask?.value
        } catch { message = "Could not enable notifications: \(error.localizedDescription)" }
    }
    private func cancelAlerts(_ owner: String) async {
        let prefix = "orbit.reminder.\(owner)."
        let pending = await center.pendingNotificationRequests().filter { $0.identifier.hasPrefix(prefix) }.map(\.identifier)
        center.removePendingNotificationRequests(withIdentifiers: pending)
        let delivered = await center.deliveredNotifications().filter { $0.request.identifier.hasPrefix(prefix) }.map { $0.request.identifier }
        center.removeDeliveredNotifications(withIdentifiers: delivered)
    }
    private func schedule() async {
        guard let uid else { return }
        let settings = await center.notificationSettings()
        guard self.uid == uid else { return }
        alertsEnabled = settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional
        alertStatus = alertsEnabled ? "\(Platform.deviceNoun) alerts on · next 60 upcoming reminders" : "Alerts are off — enable notifications"
        guard alertsEnabled else { return }
        let upcoming = items.filter { $0.status == "pending" && $0.date > Date() }.sorted { $0.date < $1.date }.prefix(60)
        let prefix = "orbit.reminder.\(uid)."
        let ids = Set(upcoming.map { prefix + $0.id + ".\($0.dueVersion)" })
        let pending = await center.pendingNotificationRequests()
        guard self.uid == uid else { return }
        center.removePendingNotificationRequests(withIdentifiers: pending.filter { $0.identifier.hasPrefix(prefix) && !ids.contains($0.identifier) }.map(\.identifier))
        let active = Set(items.filter { $0.status == "pending" }.map { prefix + $0.id + ".\($0.dueVersion)" })
        let delivered = await center.deliveredNotifications()
        center.removeDeliveredNotifications(withIdentifiers: delivered.filter { $0.request.identifier.hasPrefix(prefix) && !active.contains($0.request.identifier) }.map { $0.request.identifier })
        for item in upcoming {
            guard self.uid == uid else { return }
            let content = UNMutableNotificationContent(); content.title = "Orbit reminder"; content.body = item.title; content.sound = .default; content.categoryIdentifier = ReminderNotificationDelegate.category
            content.userInfo = ["reminderId": item.id, "owner": uid]
            var calendar = Calendar(identifier: .gregorian); calendar.timeZone = TimeZone(secondsFromGMT: 0)!
            var components = calendar.dateComponents([.year, .month, .day, .hour, .minute, .second], from: item.date)
            components.timeZone = calendar.timeZone; components.calendar = calendar
            do { try await center.add(UNNotificationRequest(identifier: prefix + item.id + ".\(item.dueVersion)", content: content, trigger: UNCalendarNotificationTrigger(dateMatching: components, repeats: false))) }
            catch { alertStatus = "Some alerts could not be scheduled. Open Reminders and retry." }
        }
    }
    func tool(_ args: [String: Any]) async -> [String: Any] {
        do {
            try checkOwner()
            guard let action = args["action"] as? String else { throw failure("Choose a reminder action.") }
            if action == "clock" {
                var result: [String: Any] = DeviceTime.clock()
                if let due = try DeviceTime.schedule(args) { result["resolvedTime"] = ["dueAt": DeviceTime.canonical(due), "localDueAt": DeviceTime.local(due), "timezone": TimeZone.autoupdatingCurrent.identifier] }
                return result
            }
            if action == "list" {
                await sync()
                let active = items.filter { args["includeHistory"] as? Bool == true || $0.status == "pending" }.sorted { $0.date < $1.date }
                let offset = args["offset"] as? Int ?? 0
                guard offset >= 0 && offset <= Int.max - 50 else { throw failure("Use a nonnegative integer offset.") }
                var result: [String: Any] = DeviceTime.clock()
                result.merge(["items": try active.dropFirst(offset).prefix(50).map { try $0.forTool() }, "hasMore": active.count > offset + 50, "nextOffset": active.count > offset + 50 ? offset + 50 : NSNull(),
                        "complete": online && !syncing && queue.isEmpty, "source": online && !syncing && queue.isEmpty ? "synced" : "device cache"]) { _, new in new }
                return result
            }
            guard ["create", "edit", "complete", "cancel", "snooze", "reopen"].contains(action) else { throw failure("Unknown reminder action.") }
            let due = try DeviceTime.schedule(args)
            let change = try enqueue(action, id: args["id"] as? String, revision: args["revision"] as? Int, title: args["title"] as? String,
                due: due, timezone: due != nil ? TimeZone.autoupdatingCurrent.identifier : nil)
            for _ in 0..<100 where syncing { try await Task.sleep(for: .milliseconds(100)) }
            await notificationTask?.value
            let waiting = queue.first { $0.operationId == change.operationId }
            let item = items.first { $0.id == change.id }!
            return ["status": waiting?.error != nil ? "conflict" : waiting != nil ? "queued" : "synced",
                    "reminder": try item.forTool(), "deviceTime": DeviceTime.clock(), "alerts": alertStatus, "error": waiting?.error ?? ""]
        } catch { return ["status": "error", "error": error.localizedDescription, "deviceTime": DeviceTime.clock()] }
    }
}
