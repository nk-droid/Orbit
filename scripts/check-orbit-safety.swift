// Compile with the shared safety rules and run from the repo root:
// swiftc -parse-as-library frontends/macos/Orbit/Features/Core/OrbitSafety.swift scripts/check-orbit-safety.swift -o .cache/check-orbit-safety
import Foundation
@main enum OrbitSafetyCheck {
    static func fail(_ message: String) -> Never { print("FAIL: \(message)"); exit(1) }
    static func expect(_ condition: @autoclosure () -> Bool, _ message: @autoclosure () -> String) { if !condition() { fail(message()) } }
    static func main() {
        let family = "👨‍👩‍👧‍👦" // 1 grapheme, 7 Unicode scalars
        // R5: empty means nothing visible. Whitespace and invisible characters don't count.
        for blank in ["", " ", "\n\t ", "\u{200B}", "\u{2060}", "\u{FEFF}", "\u{3164}", "\u{115F}", "\u{1160}", "\u{FFA0}", "\u{200E}", "\u{202E}", " \u{3164}\u{200B}\u{FFA0} "] {
            expect(OrbitText.isBlank(blank) && OrbitText.validTitle(blank, max: 200) == nil, "blank text accepted: \(blank.unicodeScalars.map(\.value))")
        }
        expect(OrbitText.validTitle("  hi\u{200B} ", max: 200) == "hi", "invisible characters at the ends are trimmed")
        expect(OrbitText.validTitle("a\u{200D}b", max: 200) == "a\u{200D}b", "invisible characters inside a title are kept (emoji joiners)")
        // R5: limits count Unicode scalars, as the backend counts code points.
        expect(OrbitText.scalarCount(family) == 7 && family.count == 1, "the family emoji is 7 scalars and 1 grapheme")
        expect(OrbitText.validTitle(String(repeating: family, count: 200), max: 200) == nil, "200 family emoji (1400 scalars) must not pass a 200 limit")
        expect(OrbitText.validTitle(String(repeating: family, count: 28), max: 200) != nil && OrbitText.validTitle(String(repeating: family, count: 29), max: 200) == nil, "28 family emoji = 196 scalars pass, 29 = 203 do not")
        expect(OrbitText.validTitle(String(repeating: "é", count: 200), max: 200) != nil && OrbitText.validTitle(String(repeating: "é", count: 201), max: 200) == nil, "200 characters pass, 201 do not")
        // R5: truncation keeps grapheme boundaries.
        expect(OrbitText.truncated(String(repeating: family, count: 3), scalars: 10) == family, "a cut never splits a grapheme")
        expect(OrbitText.truncated("abc", scalars: 2) == "ab" && OrbitText.truncated("abc", scalars: 9) == "abc" && OrbitText.truncated(family, scalars: 3) == "", "plain cuts")
        expect(OrbitText.truncated("e\u{301}e\u{301}", scalars: 3) == "e\u{301}", "a combining accent stays with its letter")
        // R6: names lose bidi controls and zero-width characters.
        expect(OrbitText.removingHidden("a\u{202A}b\u{202E}c\u{2066}d\u{2069}e\u{200E}f\u{200F}g\u{200B}h\u{FEFF}") == "abcdefgh", "hidden characters are removed")
        // R8: the composer.
        expect(OrbitComposer.limit == 2000 && OrbitComposer.counterFrom == 1800, "composer limits")
        expect(OrbitComposer.counter(String(repeating: "a", count: 1799)) == nil, "no counter below 1800")
        expect(OrbitComposer.counter(String(repeating: "a", count: 1800)) == "1800/2000" && OrbitComposer.counter(String(repeating: "a", count: 1950)) == "1950/2000", "counter from 1800")
        expect(!OrbitComposer.isOver(String(repeating: "a", count: 2000)) && OrbitComposer.isOver(String(repeating: "a", count: 2001)), "2000 is the limit")
        expect(OrbitComposer.tooLong == "That message is longer than 2000 characters. Shorten it and send again.", "over-limit message")
        // R9: the end-of-conversation text.
        expect(OrbitComposer.ended == "Conversation ended. Type or tap the mic to start again.", "ended text")
        // R4: raw Foundation text never reaches the user or the model.
        let raw = ["The data couldn’t be read because it isn’t in the correct format.", "Unable to parse empty data", "The Internet connection appears to be offline.", "The operation couldn’t be completed. (NSURLErrorDomain error -1004.)", "A server with the specified hostname could not be found."]
        let errors: [Error] = [URLError(.notConnectedToInternet), URLError(.cannotFindHost), URLError(.cannotConnectToHost), URLError(.timedOut), URLError(.badServerResponse), URLError(.secureConnectionFailed),
                               NSError(domain: NSCocoaErrorDomain, code: 3840, userInfo: [NSLocalizedDescriptionKey: raw[1]]), NSError(domain: NSCocoaErrorDomain, code: 4864, userInfo: [NSLocalizedDescriptionKey: raw[0]]),
                               NSError(domain: NSURLErrorDomain, code: -1004, userInfo: nil), NSError(domain: "NSPOSIXErrorDomain", code: 61, userInfo: nil),
                               DecodingError.dataCorrupted(.init(codingPath: [], debugDescription: "bad")), (try? JSONSerialization.jsonObject(with: Data("<html>".utf8))).map { _ in URLError(.unknown) as Error } ?? NSError(domain: NSCocoaErrorDomain, code: 3840)]
        for error in errors {
            let message = error.orbitMessage
            expect(!message.isEmpty && !raw.contains(message) && !message.contains("NSURLErrorDomain") && !message.contains("couldn’t be completed") && !message.contains("data couldn"), "raw error text leaked: \(message)")
        }
        expect(URLError(.notConnectedToInternet).orbitMessage == OrbitMessage.offline && URLError(.timedOut).orbitMessage == OrbitMessage.slow && URLError(.cannotFindHost).orbitMessage == OrbitMessage.unreachable, "network errors map to fixed text")
        expect(NSError(domain: NSCocoaErrorDomain, code: 3840).orbitMessage == OrbitMessage.unreadable && DecodingError.dataCorrupted(.init(codingPath: [], debugDescription: "x")).orbitMessage == OrbitMessage.unreadable, "unreadable replies map to fixed text")
        expect(NSError(domain: "OrbitReminders", code: 1, userInfo: [NSLocalizedDescriptionKey: "Reminder not found."]).orbitMessage == "Reminder not found.", "Orbit's own messages pass through")
        struct Plain: Error {}
        expect(!Plain().orbitMessage.contains("couldn’t be completed") && !Plain().orbitMessage.contains("Plain"), "an unlabelled Swift error becomes plain text")
        for message in [OrbitMessage.offline, OrbitMessage.slow, OrbitMessage.unreachable, OrbitMessage.unreadable, OrbitMessage.generic] {
            for name in ["delayMinutes", "dueLocal", "utcOffset", "dueAt", "operationId", "JSON", "NSError"] { expect(!message.contains(name), "fixed message names \(name)") }
        }
        // R7: hostname and port details of the shared validator.
        for url in ["https://a.b-c.example", "https://EXAMPLE.com/Path?q=1#f", "https://exa_mple.com", "http://[::1]:8080/", "https://example.com.", "https://münchen.de/", "https://example.com:1", "https://example.com:65535"] { expect(OrbitURL.validate(url) != nil, "valid URL refused: \(url)") }
        for url in ["https:evil.com", "https:/evil.com", "https://.", "https://a..b", "https://.a.com", "https://%00.com", "https://a b.com", "https://example.com:0", "https://example.com:65536", "https://example.com:abc", "https://example.com:", "https://u:p@example.com", "https://@example.com", "mailto:a@b.c", "javascript:alert(1)", "//example.com", "https://", "https://example.com\\@evil.com",
                    "https://example.com/\u{202E}", "https://exa\u{200B}mple.com", "https://example.com/\u{2060}", "https://example.com/\u{0000}", "https://example.com/\n", "https://" + String(repeating: "a", count: 2041)] { expect(OrbitURL.validate(url) == nil, "invalid URL accepted: \(url.debugDescription)") }
        expect(OrbitURL.validate("https://" + String(repeating: "a", count: 63) + "." + String(repeating: "b", count: 63) + ".com/" + String(repeating: "p", count: 1900)) != nil, "a long but valid URL under 2048 is accepted")
        expect(OrbitURL.validate("https://example.com/" + String(repeating: "p", count: 2040)) == nil, "over 2048 characters is refused")
        print("ORBIT_SAFETY_CHECK success: invisible-text and scalar-length rules, grapheme-safe truncation, composer limit and counter, fixed user messages for Foundation errors, and the shared URL validator passed.")
    }
}
