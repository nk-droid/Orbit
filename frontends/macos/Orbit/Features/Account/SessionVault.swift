import Foundation
import Security
/// App-owned refresh token in the macOS login keychain, stored in Orbit's single keychain item (see OrbitKeychain).
/// Uses the file-based keychain, whose app ACL works for local builds without Keychain Sharing.
/// Passwords and ID tokens are never written to disk.
struct SessionVault {
    let account: String
    private var key: String { "session:" + account }
    func read() throws -> String? {
        do { return try OrbitKeychain.shared.value(key) } catch let failure as OrbitKeychain.Failure { throw VaultError(status: failure.status) }
    }
    func save(_ token: String) throws {
        let status = OrbitKeychain.shared.set(key, token)
        guard status == errSecSuccess else { throw VaultError(status: status) }
    }
    func delete() throws {
        let status = OrbitKeychain.shared.set(key, nil)
        guard status == errSecSuccess else { throw VaultError(status: status) }
    }
    struct VaultError: LocalizedError {
        let status: OSStatus
        var errorDescription: String? { "Orbit could not access its saved sign-in session (keychain error \(status))." }
    }
}
