import Foundation
import Security
/// Every Orbit secret on this Mac (the sign-in refresh token and the device credential) in ONE login-keychain item,
/// read at most once per launch and kept in memory.
///
/// Why one item: each keychain item has its own access list, tied to the app's code signature. An ad-hoc signed
/// development build gets a new signature every build, so macOS asks for the login password once per item it opens.
/// One item means one prompt per build (choose "Always Allow" and the rest of that launch asks nothing).
///
/// Earlier builds used two items (services com.orbit.macos.firebase-auth and com.orbit.macos.device). They are moved
/// into this item the first time it is missing, then deleted; that one launch can still ask for each old item.
final class OrbitKeychain: @unchecked Sendable { // all state is guarded by `lock`
    static let shared = OrbitKeychain()
    let service: String
    private let legacy: [(service: String, prefix: String)]
    /// Tests pass throwaway service names; the app uses the defaults.
    init(service: String = "com.orbit.macos.secrets", legacy: [(service: String, prefix: String)] = [("com.orbit.macos.firebase-auth", "session:"), ("com.orbit.macos.device", "device:")]) {
        self.service = service; self.legacy = legacy
    }
    private let lock = NSLock()
    private var values: [String: String] = [:]
    private var loaded = false
    /// Set when the keychain refused the read (for example the user chose Deny). Writes then stay in memory, so a
    /// partial copy never overwrites secrets this launch couldn't see.
    private var refused: OSStatus?
    private var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: "vault", kSecUseDataProtectionKeychain as String: false]
    }
    struct Failure: Error { let status: OSStatus }

    /// The stored value, or nil. Throws only when the keychain refused the read.
    func value(_ key: String) throws -> String? {
        lock.lock(); defer { lock.unlock() }
        load()
        if let refused { throw Failure(status: refused) }
        return values[key]
    }
    /// Stores (or with nil removes) a value. Returns the keychain status of the write.
    @discardableResult func set(_ key: String, _ value: String?) -> OSStatus {
        lock.lock(); defer { lock.unlock() }
        load()
        values[key] = value
        if let refused { return refused }
        return write()
    }

    private func load() {
        guard !loaded else { return }
        loaded = true
        var request = query; request[kSecReturnData as String] = true; request[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(request as CFDictionary, &result)
        if status == errSecSuccess, let data = result as? Data, let stored = try? JSONDecoder().decode([String: String].self, from: data) { values = stored; return }
        if status == errSecSuccess { return } // unreadable contents: start empty and overwrite on the next save
        if status != errSecItemNotFound { refused = status; return }
        migrate()
    }
    /// Moves secrets from the two items earlier builds used. Attribute lookups need no password; each data read may.
    private func migrate() {
        var moved: [(String, String)] = []
        for (service, prefix) in legacy {
            let base: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecUseDataProtectionKeychain as String: false]
            var lookup = base; lookup[kSecReturnAttributes as String] = true; lookup[kSecMatchLimit as String] = kSecMatchLimitAll
            var found: CFTypeRef?
            guard SecItemCopyMatching(lookup as CFDictionary, &found) == errSecSuccess, let items = found as? [[String: Any]] else { continue }
            for account in items.compactMap({ $0[kSecAttrAccount as String] as? String }) {
                var read = base; read[kSecAttrAccount as String] = account; read[kSecReturnData as String] = true; read[kSecMatchLimit as String] = kSecMatchLimitOne
                var data: CFTypeRef?
                guard SecItemCopyMatching(read as CFDictionary, &data) == errSecSuccess, let bytes = data as? Data, let text = String(data: bytes, encoding: .utf8) else { continue }
                values[prefix + account] = text
                moved.append((service, account))
            }
        }
        guard !moved.isEmpty, write() == errSecSuccess else { return }
        for (service, account) in moved {
            SecItemDelete([kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: account, kSecUseDataProtectionKeychain as String: false] as CFDictionary)
        }
    }
    private func write() -> OSStatus {
        if values.isEmpty {
            let status = SecItemDelete(query as CFDictionary)
            return status == errSecItemNotFound ? errSecSuccess : status
        }
        guard let data = try? JSONEncoder().encode(values) else { return errSecParam }
        var status = SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if status == errSecItemNotFound {
            var item = query; item[kSecValueData as String] = data; item[kSecAttrLabel as String] = "Orbit secrets"
            status = SecItemAdd(item as CFDictionary, nil)
        }
        return status
    }
}
