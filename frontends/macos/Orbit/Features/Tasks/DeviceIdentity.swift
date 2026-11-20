import Foundation
import Security
/// This installation's identity with the Orbit backend. The credential lives in the login keychain (service com.orbit.macos.device), like the sign-in session; the installation ID is not secret.
/// The keychain is read at most once per launch and the value is kept in memory. The task and device-command pollers call read() every few
/// seconds, and on an ad-hoc signed build each keychain read can raise a macOS password prompt.
@MainActor struct DeviceVault {
    /// Per account: the credential, or nil once a read found nothing or was refused. Absent means not read yet in this launch.
    private static var memory: [String: String?] = [:]
    let account: String
    private var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "com.orbit.macos.device", kSecAttrAccount as String: account, kSecUseDataProtectionKeychain as String: false]
    }
    func read() -> String? {
        if let known = Self.memory[account] { return known }
        var request = query; request[kSecReturnData as String] = true; request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let value = SecItemCopyMatching(request as CFDictionary, &result) == errSecSuccess ? (result as? Data).flatMap { String(data: $0, encoding: .utf8) } : nil
        Self.memory[account] = .some(value)
        return value
    }
    /// Keeps the credential in memory even if the keychain refuses the write, so this launch keeps working without asking again.
    @discardableResult func save(_ credential: String) -> Bool {
        Self.memory[account] = .some(credential)
        let value = Data(credential.utf8)
        var status = SecItemUpdate(query as CFDictionary, [kSecValueData as String: value] as CFDictionary)
        if status == errSecItemNotFound { var item = query; item[kSecValueData as String] = value; item[kSecAttrLabel as String] = "Orbit device credential"; status = SecItemAdd(item as CFDictionary, nil) }
        return status == errSecSuccess
    }
    func delete() { Self.memory[account] = .some(nil); SecItemDelete(query as CFDictionary) }
}
enum DeviceIdentity {
    private static var folder: URL { FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("com.orbit.macos", isDirectory: true) }
    static func installationID() -> String {
        let url = folder.appendingPathComponent("installation-id")
        if let value = try? String(contentsOf: url, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines), UUID(uuidString: value) != nil { return value }
        let value = UUID().uuidString.lowercased()
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        try? Data(value.utf8).write(to: url, options: .atomic)
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
        return value
    }
    static func displayName() -> String { String("Mac (\(Host.current().localizedName ?? "Orbit"))".prefix(60)) }
    static func registrationBody() -> [String: Any] { ["installationId": installationID(), "platform": "macos", "displayName": displayName()] }
}
