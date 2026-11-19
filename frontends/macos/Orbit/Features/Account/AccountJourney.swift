import Foundation

struct AccountJourney: Decodable {
    let greeting: String; let name: String; let email: String; let signinEmail: String
    let password: String; let signinPassword: String; let verify: String; let reset: String
    static func load() -> Self {
        if let url = Bundle.main.url(forResource: "AccountJourney", withExtension: "json"), let data = try? Data(contentsOf: url), let value = try? JSONDecoder().decode(Self.self, from: data) { return value }
        return Self(greeting: "Hello. I’m Orbit.", name: "What should I call you?", email: "Which email should I use for your account?", signinEmail: "Welcome back. What’s your email?", password: "Choose a password and enter it yourself below.", signinPassword: "Enter your password in the secure field below.", verify: "Open the verification link in your inbox, then return here.", reset: "Which email should I send a reset link to?")
    }
    /// The only texts that may be sent for cloud speech before sign-in: Orbit's own fixed prompts, never user input.
    var prompts: Set<String> { [greeting, name, email, signinEmail, password, signinPassword, verify, reset, greeting + " " + name] }
    static func dictation(_ value: String, email: Bool) -> String {
        let prefix = email ? "^(?:my email(?: address)? is|my address is|it is|it's)\\s+" : "^(?:my name is|call me|i am|i'm)\\s+"
        let text = value.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: prefix, with: "", options: [.regularExpression, .caseInsensitive])
        if !email { return String(text.prefix(80)) }
        let symbols = [("\\s+at\\s+", "@"), ("\\s+dot\\s+", "."), ("\\s+underscore\\s+", "_"), ("\\s+(?:dash|hyphen)\\s+", "-"), ("\\s+plus\\s+", "+"), ("\\s+", ""), ("[.,!?]+$", "")]
        return String(symbols.reduce(text.lowercased()) { $0.replacingOccurrences(of: $1.0, with: $1.1, options: .regularExpression) }.prefix(254))
    }
}

/// Audio helpers for spoken account prompts (pure, shared with scripts/check-account-prompts.swift).
enum PromptAudio {
    /// Returns WAV bytes, wrapping raw 16-bit mono PCM (`audio/L16;rate=…`) when needed.
    static func wav(_ bytes: Data, mime: String) -> Data {
        if bytes.prefix(4) == Data("RIFF".utf8) || mime.lowercased().contains("wav") { return bytes }
        let rate = UInt32(mime.range(of: "rate=(\\d+)", options: .regularExpression).map { String(mime[$0].dropFirst(5)) }.flatMap { UInt32($0) } ?? 24_000)
        var header = Data()
        func append<T: FixedWidthInteger>(_ value: T) { var little = value.littleEndian; header.append(Data(bytes: &little, count: MemoryLayout<T>.size)) }
        header.append(Data("RIFF".utf8)); append(UInt32(36 + bytes.count)); header.append(Data("WAVEfmt ".utf8)); append(UInt32(16))
        append(UInt16(1)); append(UInt16(1)); append(rate); append(rate * 2); append(UInt16(2)); append(UInt16(16))
        header.append(Data("data".utf8)); append(UInt32(bytes.count))
        return header + bytes
    }
}
