import Foundation
/// Text rules shared by every feature: what counts as empty, how length is counted, and how long text is cut.
/// Lengths count Unicode scalars, as the backend counts code points; cuts never split a grapheme.
enum OrbitText {
    /// Format (Cf) characters, the Hangul fillers and other blank-looking scalars.
    static func invisible(_ scalar: Unicode.Scalar) -> Bool {
        if scalar.properties.generalCategory == .format { return true }
        switch scalar.value { case 0x3164, 0x115f, 0x1160, 0xffa0: return true; default: return false }
    }
    static func blank(_ scalar: Unicode.Scalar) -> Bool { CharacterSet.whitespacesAndNewlines.contains(scalar) || invisible(scalar) }
    /// Bidi controls and zero-width characters, for text shown as a name.
    static func hidden(_ scalar: Unicode.Scalar) -> Bool {
        switch scalar.value { case 0x200b...0x200f, 0x202a...0x202e, 0x2060...0x2064, 0x2066...0x2069, 0xfeff: return true; default: return false }
    }
    static func isBlank(_ text: String) -> Bool { text.unicodeScalars.allSatisfy(blank) }
    /// The text without leading and trailing whitespace or invisible characters.
    static func trimmed(_ text: String) -> String {
        let scalars = Array(text.unicodeScalars)
        guard let first = scalars.firstIndex(where: { !blank($0) }), let last = scalars.lastIndex(where: { !blank($0) }) else { return "" }
        var view = String.UnicodeScalarView(); view.append(contentsOf: scalars[first...last]); return String(view)
    }
    static func removingHidden(_ text: String) -> String {
        var view = String.UnicodeScalarView(); view.append(contentsOf: text.unicodeScalars.filter { !hidden($0) }); return String(view)
    }
    /// The trimmed title, or nil when it is blank (whitespace and invisible characters only) or longer than `max` scalars.
    static func validTitle(_ raw: String, max: Int) -> String? {
        let text = trimmed(raw)
        return text.isEmpty || scalarCount(text) > max ? nil : text
    }
    static func scalarCount(_ text: String) -> Int { text.unicodeScalars.count }
    /// At most `limit` scalars, ending on a grapheme boundary.
    static func truncated(_ text: String, scalars limit: Int) -> String {
        var used = 0, out = ""
        for character in text {
            let size = character.unicodeScalars.count
            if used + size > limit { break }
            used += size; out.append(character)
        }
        return out
    }
}
/// The typed-message box: 2000 characters (Unicode scalars), a counter from 1800, and a refusal instead of a silent cut.
enum OrbitComposer {
    static let limit = 2000, counterFrom = 1800
    static let ended = "Conversation ended. Type or tap the mic to start again."
    static let tooLong = "That message is longer than 2000 characters. Shorten it and send again."
    static func count(_ text: String) -> Int { OrbitText.scalarCount(text) }
    /// "1950/2000" once the text reaches 1800 characters, otherwise nil.
    static func counter(_ text: String) -> String? { count(text) >= counterFrom ? "\(count(text))/\(limit)" : nil }
    static func isOver(_ text: String) -> Bool { count(text) > limit }
}
/// The one web-address check behind device commands, the Orbit browser, Chrome requests and rich links.
enum OrbitURL {
    static let maxLength = 2048
    /// A validated http or https address, or nil. The scheme is case-insensitive and must be followed by `//`.
    static func validate(_ raw: String) -> URL? {
        guard !raw.isEmpty, raw.unicodeScalars.count <= maxLength else { return nil }
        for scalar in raw.unicodeScalars where OrbitText.blank(scalar) || scalar.properties.generalCategory == .control || OrbitText.hidden(scalar) || scalar.value == 0x7f { return nil }
        guard !raw.contains("\\"), let separator = raw.range(of: "://") else { return nil }
        let scheme = raw[..<separator.lowerBound].lowercased()
        guard scheme == "http" || scheme == "https" else { return nil }
        let rest = raw[separator.upperBound...]
        let authority = rest.prefix { $0 != "/" && $0 != "?" && $0 != "#" }
        guard !authority.contains("@") else { return nil }
        var host = Substring(authority), port: Substring?
        if authority.hasPrefix("[") {
            guard let close = authority.firstIndex(of: "]") else { return nil }
            host = authority[authority.startIndex...close]
            let after = authority[authority.index(after: close)...]
            if !after.isEmpty { guard after.hasPrefix(":") else { return nil }; port = after.dropFirst() }
            guard host.count > 2, host.dropFirst().dropLast().allSatisfy({ $0.isHexDigit || $0 == ":" || $0 == "." }) else { return nil }
        } else {
            if let colon = authority.lastIndex(of: ":") { host = authority[..<colon]; port = authority[authority.index(after: colon)...] }
            guard isHostname(host) else { return nil }
        }
        if let port {
            guard !port.isEmpty, port.count <= 5, port.allSatisfy({ $0.isASCII && $0.isNumber }), let number = Int(port), (1...65535).contains(number) else { return nil }
        }
        return URL(string: raw)
    }
    /// Dot-separated labels of letters, digits, hyphens and underscores; no empty label (one trailing dot is allowed).
    static func isHostname(_ host: Substring) -> Bool {
        var name = host
        if name.hasSuffix(".") { name = name.dropLast() }
        guard !name.isEmpty, name.count <= 253 else { return false }
        for label in name.split(separator: ".", omittingEmptySubsequences: false) {
            guard !label.isEmpty, label.count <= 63 else { return false }
            for scalar in label.unicodeScalars {
                let ok = scalar == "-" || scalar == "_" || scalar.properties.isAlphabetic || scalar.properties.numericType != nil
                if !ok { return false }
            }
        }
        return true
    }
}
extension Error {
    /// Plain text for the user and the model. Orbit's own messages pass through; Foundation's raw network and parsing text becomes a fixed sentence.
    var orbitMessage: String { OrbitMessage.text(for: self) }
}
enum OrbitMessage {
    static let offline = "Orbit can’t reach the network. Check the connection and try again."
    static let slow = "The server took too long to answer. Try again in a moment."
    static let unreachable = "Orbit can’t connect right now."
    static let unreadable = "The server sent a reply Orbit couldn’t read. Try again in a moment."
    static let generic = "Something went wrong. Try again."
    static func text(for error: Error) -> String {
        if let url = error as? URLError {
            switch url.code {
            case .notConnectedToInternet, .networkConnectionLost, .dataNotAllowed, .internationalRoamingOff: return offline
            case .timedOut: return slow
            case .cancelled: return generic
            default: return unreachable
            }
        }
        if error is DecodingError || error is EncodingError { return unreadable }
        let ns = error as NSError
        switch ns.domain {
        case NSURLErrorDomain: return text(for: URLError(URLError.Code(rawValue: ns.code)))
        case NSCocoaErrorDomain, NSPOSIXErrorDomain, NSOSStatusErrorDomain: return (ns.code == 3840 || ns.domain == NSCocoaErrorDomain && (3840...3850).contains(ns.code) || ns.code == 4864 || ns.code == 4865) ? unreadable : generic
        default:
            let message = error.localizedDescription
            return message.isEmpty || message.hasPrefix("The operation couldn’t be completed") || message.hasPrefix("The operation couldn't be completed") ? generic : message
        }
    }
}
