import Combine
import Foundation

struct OrbitUser: Equatable {
    let id: String
    let email: String
    let name: String
    let emailVerified: Bool
}

/// Firebase Authentication's official REST API avoids the Apple SDK's Data
/// Protection Keychain dependency in this command-line-built macOS application.
@MainActor final class AccountStore: ObservableObject {
    @Published private(set) var user: OrbitUser?
    @Published private(set) var restoring = true
    @Published private(set) var busy = false
    @Published private(set) var onboarded = false
    @Published private(set) var error: String?
    @Published private(set) var notice: String?
    private var restored = false
    private var idToken: String?
    private var refreshToken: String?
    private var expiresAt = Date.distantPast
    private var resendAt = Date.distantPast
    private var apiKey = ""
    private var projectID = ""
    private let memoryOnly: Bool
    private let session = URLSession(configuration: .ephemeral)
    private var vault: SessionVault { SessionVault(account: projectID + (emulatorHost == nil ? "" : ":emulator")) }
    private var emulatorHost: String? {
        #if DEBUG
        let host = ProcessInfo.processInfo.environment["ORBIT_AUTH_EMULATOR_HOST"]
        return host == "127.0.0.1:9099" ? host : nil
        #else
        return nil
        #endif
    }

    init(memoryOnly: Bool = false) { self.memoryOnly = memoryOnly }

    private func configure() throws {
        if !apiKey.isEmpty { return }
        guard let path = Bundle.main.url(forResource: "GoogleService-Info", withExtension: "plist"),
              let options = try PropertyListSerialization.propertyList(from: Data(contentsOf: path), format: nil) as? [String: Any],
              let key = options["API_KEY"] as? String, let project = options["PROJECT_ID"] as? String else {
            throw AccountError.message("Orbit’s account configuration is missing. Rebuild the app after Firebase setup.")
        }
        apiKey = key; projectID = project
    }

    func restore() async {
        guard !restored else { return }
        restored = true; restoring = true
        defer { restoring = false }
        do {
            try configure()
            if !memoryOnly, let token = try vault.read() {
                refreshToken = token
                try await renew()
            }
        } catch {
            self.error = error.localizedDescription
            // Keep saved credentials on temporary network/keychain errors.
            // Invalid/revoked tokens are removed by renew().
        }
    }

    func retryRestore() async { restored = false; await restore() }
    func clearMessages() { error = nil; notice = nil }

    func perform(_ action: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        busy = true; clearMessages()
        Task {
            defer { busy = false }
            do { try await action() } catch { self.error = error.localizedDescription }
        }
    }

    func authenticate(email: String, password: String, name: String, create: Bool) async throws {
        try configure()
        if create && password.count < 8 { throw AccountError.message("Use at least 8 characters for your password.") }
        let result = try await request(create ? "accounts:signUp" : "accounts:signInWithPassword",
            body: ["email": email.trimmingCharacters(in: .whitespacesAndNewlines), "password": password, "returnSecureToken": true])
        try accept(result)
        try await loadUser()
        if create {
            if !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                do {
                    _ = try await request("accounts:update", body: ["idToken": try await validIDToken(), "displayName": String(name.trimmingCharacters(in: .whitespacesAndNewlines).prefix(80))])
                    try await loadUser()
                } catch { notice = "Account created. Your name could not be saved yet." }
            }
            do { try await sendVerification() }
            catch { notice = "Account created. Use Resend verification email to request your link." }
        }
    }

    func sendVerification() async throws {
        if Date() < resendAt { throw AccountError.message("Please wait a minute before requesting another email.") }
        _ = try await request("accounts:sendOobCode", body: ["requestType": "VERIFY_EMAIL", "idToken": try await validIDToken()])
        resendAt = Date().addingTimeInterval(60)
        notice = "Verification email sent. Check your inbox and spam folder."
    }

    func refreshVerification() async throws {
        try await renew()
        if user?.emailVerified != true { notice = "Open the verification link in your inbox first, then try again." }
    }

    func resetPassword(email: String) async throws {
        try configure()
        do { _ = try await request("accounts:sendOobCode", body: ["requestType": "PASSWORD_RESET", "email": email.trimmingCharacters(in: .whitespacesAndNewlines)]) }
        catch AccountError.server(let code) where code == "EMAIL_NOT_FOUND" { /* Avoid account enumeration. */ }
        notice = "If an account uses this email, a reset link is on its way. Check your inbox and spam folder."
    }

    func finishOnboarding() {
        guard let user else { return }
        UserDefaults.standard.set(true, forKey: "orbit.onboarding.v1.\(user.id)")
        onboarded = true
    }

    func signOut() throws {
        if !memoryOnly { try vault.delete() }
        user = nil; idToken = nil; refreshToken = nil; expiresAt = .distantPast
        onboarded = false; clearMessages()
    }

    func prepareVoice() async throws {
        _ = try await validIDToken()
        guard user?.emailVerified == true else { throw AccountError.message("Verify your email before starting voice.") }
    }

    func validIDToken(forceRefresh: Bool = false) async throws -> String {
        if forceRefresh || expiresAt.timeIntervalSinceNow < 60 { try await renew() }
        guard let idToken else { throw AccountError.message("Sign in to your Orbit account again.") }
        return idToken
    }

    private func accept(_ result: [String: Any]) throws {
        guard let token = (result["idToken"] ?? result["id_token"]) as? String,
              let refresh = (result["refreshToken"] ?? result["refresh_token"]) as? String else {
            throw AccountError.message("Orbit received an incomplete sign-in response. Please try again.")
        }
        idToken = token; refreshToken = refresh
        let duration = (result["expiresIn"] ?? result["expires_in"]) as? String ?? "3600"
        expiresAt = Date().addingTimeInterval(Double(duration) ?? 3600)
        if !memoryOnly {
            do { try vault.save(refresh) }
            catch { notice = "Signed in for this session. Orbit could not remember your sign-in for next time." }
        }
    }

    private func renew() async throws {
        guard let refreshToken else { throw AccountError.message("Sign in to your Orbit account again.") }
        do {
            let result = try await request("token", body: ["grant_type": "refresh_token", "refresh_token": refreshToken], secureToken: true)
            try accept(result)
            try await loadUser()
        } catch AccountError.server(let code) where ["INVALID_REFRESH_TOKEN", "TOKEN_EXPIRED", "USER_DISABLED", "USER_NOT_FOUND"].contains(code) {
            try signOut()
            throw AccountError.message("Your session has ended. Sign in again to continue.")
        }
    }

    private func loadUser() async throws {
        guard let idToken else { return }
        let result = try await request("accounts:lookup", body: ["idToken": idToken])
        guard let data = (result["users"] as? [[String: Any]])?.first,
              let uid = data["localId"] as? String, let email = data["email"] as? String else {
            throw AccountError.message("Could not load your Orbit account. Try signing in again.")
        }
        user = OrbitUser(id: uid, email: email, name: data["displayName"] as? String ?? "", emailVerified: data["emailVerified"] as? Bool ?? false)
        onboarded = UserDefaults.standard.bool(forKey: "orbit.onboarding.v1.\(uid)")
    }

    private func request(_ method: String, body: [String: Any], secureToken: Bool = false) async throws -> [String: Any] {
        try configure()
        let origin = secureToken ? "securetoken.googleapis.com" : "identitytoolkit.googleapis.com"
        let base = emulatorHost.map { "http://\($0)/\(origin)" } ?? "https://\(origin)"
        var url = URLComponents(string: "\(base)/v1/\(method)")!
        url.queryItems = [URLQueryItem(name: "key", value: apiKey)]
        var request = URLRequest(url: url.url!); request.httpMethod = "POST"; request.timeoutInterval = 20
        request.setValue("com.orbit.macos", forHTTPHeaderField: "X-Ios-Bundle-Identifier")
        if secureToken {
            var form = URLComponents()
            form.queryItems = body.map { URLQueryItem(name: $0.key, value: String(describing: $0.value)) }
            request.httpBody = Data((form.percentEncodedQuery ?? "").replacingOccurrences(of: "+", with: "%2B").utf8)
            request.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        } else {
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let data: Data
        let response: URLResponse
        do { (data, response) = try await session.data(for: request) }
        catch { throw AccountError.message("Could not connect. Check your internet connection and try again.") }
        guard let result = try JSONSerialization.jsonObject(with: data) as? [String: Any] else { throw AccountError.message("Could not read the sign-in response. Try again.") }
        guard (response as? HTTPURLResponse)?.statusCode == 200 else {
            let code = ((result["error"] as? [String: Any])?["message"] as? String ?? "UNKNOWN").components(separatedBy: " : ").first!
            throw AccountError.server(code)
        }
        return result
    }

    enum AccountError: LocalizedError {
        case message(String)
        case server(String)
        var errorDescription: String? {
            switch self {
            case .message(let message): return message
            case .server(let code):
                switch code {
                case "EMAIL_EXISTS": return "Unable to create this account. Try signing in or resetting your password."
                case "INVALID_EMAIL", "MISSING_EMAIL": return "Enter a valid email address."
                case "WEAK_PASSWORD", "PASSWORD_DOES_NOT_MEET_REQUIREMENTS": return "Choose a stronger password with at least 8 characters."
                case "INVALID_LOGIN_CREDENTIALS", "INVALID_PASSWORD", "EMAIL_NOT_FOUND": return "The email or password is incorrect."
                case "TOO_MANY_ATTEMPTS_TRY_LATER", "RESET_PASSWORD_EXCEED_LIMIT": return "Too many attempts. Wait a little before trying again."
                case "OPERATION_NOT_ALLOWED", "CONFIGURATION_NOT_FOUND": return "Email sign-in is not available right now. Please try again later."
                default: return "Could not complete that request. Please try again."
                }
            }
        }
    }

    #if DEBUG
    static func checkAuthentication() async throws {
        let store = AccountStore(memoryOnly: true)
        guard store.emulatorHost != nil else { throw AccountError.message("The auth diagnostic requires the local Firebase Auth emulator.") }
        let email = "orbit-\(UUID().uuidString.lowercased())@example.invalid"
        let password = UUID().uuidString + "aA1!"
        try await store.authenticate(email: email, password: password, name: "Orbit diagnostic", create: true)
        let uid = store.user?.id
        guard uid != nil, store.user?.emailVerified == false else { throw AccountError.message("New-user state was incorrect.") }
        try store.signOut()
        try await store.authenticate(email: email, password: password, name: "", create: false)
        guard store.user?.id == uid else { throw AccountError.message("Sign-in returned a different account.") }
        func emailCode(_ kind: String) async throws -> String {
            let url = URL(string: "http://127.0.0.1:9099/emulator/v1/projects/\(store.projectID)/oobCodes")!
            let (data, _) = try await store.session.data(from: url)
            let result = try JSONSerialization.jsonObject(with: data) as? [String: Any]
            let codes = result?["oobCodes"] as? [[String: Any]] ?? []
            guard let code = codes.last(where: { $0["email"] as? String == email && $0["requestType"] as? String == kind })?["oobCode"] as? String else {
                throw AccountError.message("The emulator did not generate the expected email link.")
            }
            return code
        }
        _ = try await store.request("accounts:update", body: ["oobCode": try await emailCode("VERIFY_EMAIL")])
        try await store.refreshVerification()
        guard store.user?.emailVerified == true else { throw AccountError.message("Email verification did not refresh.") }
        try await store.resetPassword(email: email)
        let newPassword = UUID().uuidString + "bB2!"
        _ = try await store.request("accounts:resetPassword", body: ["oobCode": try await emailCode("PASSWORD_RESET"), "newPassword": newPassword])
        try store.signOut()
        try await store.authenticate(email: email, password: newPassword, name: "", create: false)
        guard store.user?.id == uid, store.user?.emailVerified == true else { throw AccountError.message("Password reset did not preserve the verified account.") }
        let token = try await store.validIDToken()
        _ = try await store.request("accounts:delete", body: ["idToken": token])
        try store.signOut()
        let probe = SessionVault(account: "diagnostic-\(UUID().uuidString)")
        defer { try? probe.delete() }
        try probe.save("orbit-non-secret-probe")
        guard try probe.read() == "orbit-non-secret-probe" else { throw AccountError.message("Keychain session roundtrip failed.") }
        try probe.delete()
    }
    #endif
}
