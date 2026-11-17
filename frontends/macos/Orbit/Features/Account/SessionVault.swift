import Foundation
import Security

/// App-owned refresh token in the macOS login keychain. Uses the file-based
/// keychain, whose app ACL works for local builds without Keychain Sharing.
/// Passwords and ID tokens are never written to disk.
struct SessionVault {
    let account: String
    private var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: "com.orbit.macos.firebase-auth",
         kSecAttrAccount as String: account,
         kSecUseDataProtectionKeychain as String: false]
    }
    func read() throws -> String? {
        var request = query
        request[kSecReturnData as String] = true
        request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = result as? Data,
              let token = String(data: data, encoding: .utf8) else { throw VaultError(status: status) }
        return token
    }
    func save(_ token: String) throws {
        let value = Data(token.utf8)
        var status = SecItemUpdate(query as CFDictionary, [kSecValueData as String: value] as CFDictionary)
        if status == errSecItemNotFound {
            var item = query
            item[kSecValueData as String] = value
            item[kSecAttrLabel as String] = "Orbit sign-in session"
            status = SecItemAdd(item as CFDictionary, nil)
        }
        guard status == errSecSuccess else { throw VaultError(status: status) }
    }
    func delete() throws {
        let status = SecItemDelete(query as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw VaultError(status: status) }
    }
    struct VaultError: LocalizedError {
        let status: OSStatus
        var errorDescription: String? { "Orbit could not access its saved sign-in session (keychain error \(status))." }
    }
}
