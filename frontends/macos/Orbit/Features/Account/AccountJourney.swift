import Foundation

struct AccountJourney: Decodable {
    let greeting: String; let name: String; let email: String; let signinEmail: String
    let password: String; let signinPassword: String; let verify: String; let reset: String
    static func load() -> Self {
        if let url = Bundle.main.url(forResource: "AccountJourney", withExtension: "json"), let data = try? Data(contentsOf: url), let value = try? JSONDecoder().decode(Self.self, from: data) { return value }
        return Self(greeting: "Hello. I’m Orbit.", name: "What should I call you?", email: "Which email should I use for your account?", signinEmail: "Welcome back. What’s your email?", password: "Choose a password and enter it yourself below.", signinPassword: "Enter your password in the secure field below.", verify: "Open the verification link in your inbox, then return here.", reset: "Which email should I send a reset link to?")
    }
    static func dictation(_ value: String, email: Bool) -> String {
        let prefix = email ? "^(?:my email(?: address)? is|my address is|it is|it's)\\s+" : "^(?:my name is|call me|i am|i'm)\\s+"
        let text = value.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: prefix, with: "", options: [.regularExpression, .caseInsensitive])
        if !email { return String(text.prefix(80)) }
        let symbols = [("\\s+at\\s+", "@"), ("\\s+dot\\s+", "."), ("\\s+underscore\\s+", "_"), ("\\s+(?:dash|hyphen)\\s+", "-"), ("\\s+plus\\s+", "+"), ("\\s+", ""), ("[.,!?]+$", "")]
        return String(symbols.reduce(text.lowercased()) { $0.replacingOccurrences(of: $1.0, with: $1.1, options: .regularExpression) }.prefix(254))
    }
}
