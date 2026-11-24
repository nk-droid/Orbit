import Foundation
import Security
/// This installation's identity with the Orbit backend. The credential lives in Orbit's single login-keychain item
/// (see OrbitKeychain), next to the sign-in session; the installation ID is not secret. OrbitKeychain reads the keychain at
/// most once per launch, so the task and device-command pollers, which call read() every few seconds, never prompt again.
@MainActor struct DeviceVault {
    let account: String
    private var key: String { "device:" + account }
    /// The credential, or nil when none is stored or the keychain refused this launch.
    func read() -> String? { (try? OrbitKeychain.shared.value(key)) ?? nil }
    /// Keeps the credential in memory even if the keychain refuses the write, so this launch keeps working without asking again.
    @discardableResult func save(_ credential: String) -> Bool { OrbitKeychain.shared.set(key, credential) == errSecSuccess }
    func delete() { OrbitKeychain.shared.set(key, nil) }
}
enum DeviceIdentity {
    private static var folder: URL { FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("com.orbit." + Platform.serviceKey, isDirectory: true) }
    static func installationID() -> String {
        let url = folder.appendingPathComponent("installation-id")
        if let value = try? String(contentsOf: url, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines), UUID(uuidString: value) != nil { return value }
        let value = UUID().uuidString.lowercased()
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        try? Data(value.utf8).write(to: url, options: .atomic)
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
        return value
    }
    @MainActor static func displayName() -> String { String("\(Platform.deviceNoun) (\(Platform.deviceName))".prefix(60)) }
    @MainActor static func registrationBody() -> [String: Any] { ["installationId": installationID(), "platform": Platform.name, "displayName": displayName()] }
}
