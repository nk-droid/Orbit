// Compile with the macOS keychain store and run from the repo root:
// swiftc -parse-as-library frontends/macos/Orbit/Features/Account/OrbitKeychain.swift scripts/check-keychain.swift -o .cache/check-keychain
// Uses throwaway service names in the login keychain and deletes them; Orbit's real items are never touched.
import Foundation
import Security
@main struct CheckKeychain {
    static func item(_ service: String, _ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: account, kSecUseDataProtectionKeychain as String: false]
    }
    static func put(_ service: String, _ account: String, _ value: String) {
        SecItemDelete(item(service, account) as CFDictionary)
        var add = item(service, account); add[kSecValueData as String] = Data(value.utf8)
        precondition(SecItemAdd(add as CFDictionary, nil) == errSecSuccess, "test item added")
    }
    static func count(_ service: String) -> Int {
        var q: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecUseDataProtectionKeychain as String: false]
        q[kSecReturnAttributes as String] = true; q[kSecMatchLimit as String] = kSecMatchLimitAll
        var found: CFTypeRef?
        return SecItemCopyMatching(q as CFDictionary, &found) == errSecSuccess ? (found as? [[String: Any]])?.count ?? 0 : 0
    }
    static func main() throws {
        let tag = UUID().uuidString.prefix(8), main = "orbit-check-\(tag).secrets", oldSession = "orbit-check-\(tag).session", oldDevice = "orbit-check-\(tag).device"
        defer { for s in [main, oldSession, oldDevice] { SecItemDelete([kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: s, kSecUseDataProtectionKeychain as String: false] as CFDictionary) } }
        put(oldSession, "project-1", "refresh-token"); put(oldDevice, "uid-1", "device-credential")
        let legacy = [(service: oldSession, prefix: "session:"), (service: oldDevice, prefix: "device:")]
        // First launch: both old items move into one item and are removed.
        let first = OrbitKeychain(service: main, legacy: legacy)
        let s1 = try first.value("session:project-1"), d1 = try first.value("device:uid-1")
        precondition(s1 == "refresh-token" && d1 == "device-credential", "migrated values")
        precondition(count(main) == 1 && count(oldSession) == 0 && count(oldDevice) == 0, "one item remains, old items deleted")
        // Next launch: one item holds both secrets; writes keep the other secret.
        let second = OrbitKeychain(service: main, legacy: legacy)
        precondition(second.set("session:project-1", "rotated") == errSecSuccess)
        let third = OrbitKeychain(service: main, legacy: legacy)
        let s3 = try third.value("session:project-1"), d3 = try third.value("device:uid-1")
        precondition(s3 == "rotated" && d3 == "device-credential", "a write keeps the other secret")
        // Removing the last secret removes the item.
        precondition(third.set("session:project-1", nil) == errSecSuccess && third.set("device:uid-1", nil) == errSecSuccess && count(main) == 0, "empty vault deletes the item")
        let gone = try OrbitKeychain(service: main, legacy: legacy).value("session:project-1")
        precondition(gone == nil, "nothing left")
        print("ORBIT_KEYCHAIN_CHECK success: two legacy items migrated into one keychain item and deleted, values cached per launch, writes keep other secrets, empty vault removes the item.")
    }
}
