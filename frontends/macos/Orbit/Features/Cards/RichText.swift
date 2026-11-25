import Foundation
/// Rich text in cards (spec: .kiro/specs/rich-text). Remote content arrives as a finished tree (`doc`) from the backend;
/// model-written text (notes, replies) is parsed here with the light markdown subset. The renderer (RichTextView.swift)
/// only ever sees the plan built from the tree. This file is Foundation-only so scripts/check-rich-text.swift can compile it alone.
/// The rules are the same as frontends/web/src/lib/rich-text.ts; shared/fixtures/rich-text-light.json pins them.

// MARK: - Config

struct RichConfig: Sendable {
    let linkSchemes: Set<String>
    let labels: [String: String]
    let refKinds: [String: String]
    func label(_ key: String) -> String { labels[key] ?? RichConfig.defaults[key] ?? key }
    static let shared: RichConfig = {
        let env = ProcessInfo.processInfo.environment["ORBIT_RICH_TEXT_CONFIG"]
        var urls: [URL] = []
        if let bundled = Bundle.main.url(forResource: "RichText", withExtension: "json") { urls.append(bundled) }
        if let env { urls.append(URL(fileURLWithPath: env)) }
        urls.append(URL(fileURLWithPath: "shared/config/rich-text.json"))
        for url in urls {
            if let data = try? Data(contentsOf: url), let root = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] {
                let raw = root["labels"] as? [String: Any] ?? [:]
                let labels = raw.compactMapValues { $0 as? String }
                return RichConfig(linkSchemes: Set((root["linkSchemes"] as? [String] ?? ["https", "http", "mailto"]).map { $0.lowercased() }), labels: labels, refKinds: raw["refKinds"] as? [String: String] ?? defaultRefKinds)
            }
        }
        return RichConfig(linkSchemes: ["https", "http", "mailto"], labels: [:], refKinds: defaultRefKinds)
    }()
    static let defaultRefKinds = ["page": "Page", "database": "Database", "file": "File", "image": "Image", "embed": "Embed"]
    static let defaults = ["copy": "Copy", "copied": "Copied", "quoted": "Quoted text", "imageNotLoaded": "Image not loaded", "more": "…and {count} more", "moreLines": "…and {count} more lines", "opensHost": "Opens {host}"]
}

// MARK: - Tree

enum RichMark: String, Sendable { case bold, italic, strike, code, underline }
indirect enum RichInline: Equatable, Sendable {
    case text(String, [RichMark])
    case link(String, [RichInline])
    case mention(kind: String, label: String, url: String?)
    case lineBreak
}
struct RichListItem: Equatable, Sendable { var checked: Bool?; var blocks: [RichBlock] }
indirect enum RichBlock: Equatable, Sendable {
    case heading(Int, [RichInline])
    case paragraph([RichInline])
    case list(ordered: Bool, start: Int?, items: [RichListItem])
    case quote([RichBlock])
    case callout(tone: String, [RichBlock])
    case details(summary: [RichInline], [RichBlock])
    case code(language: String?, text: String, lines: Bool?)
    case table(header: [[RichInline]], rows: [[[RichInline]]], align: [String?]?)
    case rule
    case columns([[RichBlock]])
    case ref(kind: String, title: String, url: String?)
}
struct RichDoc: Equatable, Sendable {
    var blocks: [RichBlock]
    var truncatedBlocks: Int?
    var truncatedChars: Int?
    init(blocks: [RichBlock], truncatedBlocks: Int? = nil, truncatedChars: Int? = nil) { self.blocks = blocks; self.truncatedBlocks = truncatedBlocks; self.truncatedChars = truncatedChars }
}

// MARK: - Decoding (backend JSON → tree) and encoding (tree → JSON, for fixture comparison)

enum RichTree {
    static let maxDepth = 12
    private static let tones: Set<String> = ["info", "warn", "alert", "ok"]
    private static let refKinds: Set<String> = ["page", "database", "file", "image", "embed"]
    private static let mentionKinds: Set<String> = ["user", "page", "issue", "date"]

    /// A `doc` object from a tool result or backend response. Nil when it isn't a tree (older backends), so callers fall back to text.
    static func decode(_ value: Any?) -> RichDoc? {
        guard let root = value as? [String: Any], let raw = root["blocks"] as? [Any] else { return nil }
        var doc = RichDoc(blocks: blocks(raw, 0))
        if let cut = root["truncated"] as? [String: Any] {
            doc.truncatedBlocks = (cut["blocks"] as? NSNumber)?.intValue
            doc.truncatedChars = (cut["chars"] as? NSNumber)?.intValue
        }
        return doc
    }
    private static func blocks(_ raw: [Any], _ depth: Int) -> [RichBlock] {
        guard depth <= maxDepth else { return [] }
        return raw.compactMap { block($0 as? [String: Any] ?? [:], depth) }
    }
    private static func inlines(_ raw: Any?, _ depth: Int = 0) -> [RichInline] {
        guard depth <= maxDepth, let list = raw as? [Any] else { return [] }
        return list.compactMap { item in
            guard let node = item as? [String: Any] else { return nil }
            switch node["type"] as? String {
            case "text":
                let marks = (node["marks"] as? [String] ?? []).compactMap { RichMark(rawValue: $0) }
                return .text(node["t"] as? String ?? "", marks)
            case "link": return .link(node["url"] as? String ?? "", inlines(node["inlines"], depth + 1))
            case "mention":
                let kind = node["kind"] as? String ?? "user"
                return .mention(kind: mentionKinds.contains(kind) ? kind : "user", label: node["label"] as? String ?? "", url: node["url"] as? String)
            case "break": return .lineBreak
            default: return nil
            }
        }
    }
    private static func cell(_ raw: Any?) -> [RichInline] { inlines(raw) }
    private static func block(_ node: [String: Any], _ depth: Int) -> RichBlock? {
        guard depth <= maxDepth else { return nil }
        let children = { (key: String) in blocks(node[key] as? [Any] ?? [], depth + 1) }
        switch node["type"] as? String {
        case "heading": return .heading(min(max((node["level"] as? NSNumber)?.intValue ?? 1, 1), 3), inlines(node["inlines"]))
        case "paragraph": return .paragraph(inlines(node["inlines"]))
        case "list":
            let items = (node["items"] as? [[String: Any]] ?? []).map { RichListItem(checked: ($0["checked"] as? NSNumber)?.boolValue, blocks: blocks($0["blocks"] as? [Any] ?? [], depth + 1)) }
            return .list(ordered: (node["ordered"] as? NSNumber)?.boolValue ?? false, start: (node["start"] as? NSNumber)?.intValue, items: items)
        case "quote": return .quote(children("blocks"))
        case "callout":
            let tone = node["tone"] as? String ?? "info"
            return .callout(tone: tones.contains(tone) ? tone : "info", children("blocks"))
        case "details": return .details(summary: inlines(node["summary"]), children("blocks"))
        case "code":
            return .code(language: (node["language"] as? String).flatMap { $0.isEmpty ? nil : $0 }, text: node["text"] as? String ?? "", lines: (node["lines"] as? NSNumber)?.boolValue)
        case "table":
            let header = (node["header"] as? [Any] ?? []).map { cell($0) }
            let rows = (node["rows"] as? [Any] ?? []).map { ($0 as? [Any] ?? []).map { cell($0) } }
            let align = (node["align"] as? [Any]).map { $0.map { $0 as? String } }
            return .table(header: header, rows: rows, align: align)
        case "rule": return .rule
        case "columns": return .columns((node["columns"] as? [Any] ?? []).map { blocks($0 as? [Any] ?? [], depth + 1) })
        case "ref":
            let kind = node["kind"] as? String ?? "embed"
            return .ref(kind: refKinds.contains(kind) ? kind : "embed", title: node["title"] as? String ?? "", url: node["url"] as? String)
        default: return nil
        }
    }

    // MARK: encoding
    static func json(_ doc: RichDoc) -> [String: Any] {
        var out: [String: Any] = ["v": 1, "blocks": doc.blocks.map(json)]
        var cut: [String: Any] = [:]
        if let blocks = doc.truncatedBlocks { cut["blocks"] = blocks }
        if let chars = doc.truncatedChars { cut["chars"] = chars }
        if !cut.isEmpty { out["truncated"] = cut }
        return out
    }
    static func json(_ inline: RichInline) -> [String: Any] {
        switch inline {
        case let .text(t, marks): return marks.isEmpty ? ["type": "text", "t": t] : ["type": "text", "t": t, "marks": marks.map(\.rawValue)]
        case let .link(url, items): return ["type": "link", "url": url, "inlines": items.map(json)]
        case let .mention(kind, label, url): var node: [String: Any] = ["type": "mention", "kind": kind, "label": label]; if let url { node["url"] = url }; return node
        case .lineBreak: return ["type": "break"]
        }
    }
    static func json(_ block: RichBlock) -> [String: Any] {
        switch block {
        case let .heading(level, items): return ["type": "heading", "level": level, "inlines": items.map(json)]
        case let .paragraph(items): return ["type": "paragraph", "inlines": items.map(json)]
        case let .list(ordered, start, items):
            var node: [String: Any] = ["type": "list", "ordered": ordered, "items": items.map { item -> [String: Any] in
                var row: [String: Any] = ["blocks": item.blocks.map(json)]
                if let checked = item.checked { row["checked"] = checked }
                return row
            }]
            if let start { node["start"] = start }
            return node
        case let .quote(blocks): return ["type": "quote", "blocks": blocks.map(json)]
        case let .callout(tone, blocks): return ["type": "callout", "tone": tone, "blocks": blocks.map(json)]
        case let .details(summary, blocks): return ["type": "details", "summary": summary.map(json), "blocks": blocks.map(json)]
        case let .code(language, text, lines):
            var node: [String: Any] = ["type": "code", "text": text]
            if let language { node["language"] = language }
            if let lines { node["lines"] = lines }
            return node
        case let .table(header, rows, align):
            var node: [String: Any] = ["type": "table", "header": header.map { $0.map(json) }, "rows": rows.map { $0.map { $0.map(json) } }]
            if let align { node["align"] = align.map { $0 as Any? ?? NSNull() } }
            return node
        case .rule: return ["type": "rule"]
        case let .columns(columns): return ["type": "columns", "columns": columns.map { $0.map(json) }]
        case let .ref(kind, title, url): var node: [String: Any] = ["type": "ref", "kind": kind, "title": title]; if let url { node["url"] = url }; return node
        }
    }
    /// Canonical JSON text, for comparing trees.
    static func canonical(_ value: Any) -> String {
        guard JSONSerialization.isValidJSONObject(value), let data = try? JSONSerialization.data(withJSONObject: value, options: [.sortedKeys]) else { return "\(value)" }
        return String(decoding: data, as: UTF8.self)
    }
}

// MARK: - URLs

enum RichURL {
    static func hidden(_ scalar: Unicode.Scalar) -> Bool {
        switch scalar.value { case 0x200b...0x200f, 0x202a...0x202e, 0x2060...0x2064, 0x2066...0x2069, 0xfeff: return true; default: return false }
    }
    static func isSpace(_ scalar: Unicode.Scalar) -> Bool { CharacterSet.whitespacesAndNewlines.contains(scalar) || scalar.value == 0xfeff }
    /// https, http or mailto with no credentials, controls or spaces; anything else is nil and renders as text.
    static func safe(_ raw: Any?) -> String? {
        guard let raw = raw as? String else { return nil }
        let value = jsTrim(raw)
        if value.isEmpty || value.utf16.count > 2000 { return nil }
        for scalar in value.unicodeScalars where isSpace(scalar) || scalar.value < 0x20 || scalar.value == 0x7f || hidden(scalar) { return nil }
        guard let parts = URLComponents(string: value), let scheme = parts.scheme?.lowercased(), RichConfig.shared.linkSchemes.contains(scheme) else { return nil }
        if scheme == "mailto" { return value.contains("@") ? value : nil }
        guard let host = parts.host, !host.isEmpty, parts.user == nil, parts.password == nil, value.lowercased().hasPrefix(scheme + "://"), OrbitURL.validate(value) != nil else { return nil }
        return value
    }
    /// The host a link really opens, decoded from punycode for display.
    static func host(_ url: String) -> String {
        guard let parts = URLComponents(string: url), let scheme = parts.scheme?.lowercased() else { return "" }
        if scheme == "mailto" { return parts.path }
        return (parts.host ?? "").lowercased().split(separator: ".", omittingEmptySubsequences: false).map { label -> String in
            let label = String(label)
            return label.hasPrefix("xn--") ? (punycodeDecode(String(label.dropFirst(4))) ?? label) : label
        }.joined(separator: ".")
    }
    private static func punycodeDecode(_ input: String) -> String? {
        let base = 36, tMin = 1, tMax = 26, skew = 38, damp = 700
        var n = 128, i = 0, bias = 72
        let units = Array(input.utf16).map { Int($0) }
        let basic = units.lastIndex(of: 45) ?? -1  // '-'
        var output: [Int] = []
        for j in 0..<max(basic, 0) { output.append(units[j]) }
        var index = basic > 0 ? basic + 1 : 0
        while index < units.count {
            let oldi = i
            var w = 1, k = base
            while true {
                if index >= units.count { return nil }
                let code = units[index]; index += 1
                let digit = code - 48 < 10 ? code - 22 : code - 65 < 26 ? code - 65 : code - 97 < 26 ? code - 97 : base
                if digit >= base { return nil }
                i += digit * w
                let t = k <= bias ? tMin : k >= bias + tMax ? tMax : k - bias
                if digit < t { break }
                w *= base - t
                k += base
            }
            let length = output.count + 1
            var delta = oldi == 0 ? (i - oldi) / damp : (i - oldi) >> 1
            delta += delta / length
            var step = 0
            while delta > ((base - tMin) * tMax) >> 1 { delta /= base - tMin; step += base }
            bias = (step + ((base - tMin + 1) * delta) / (delta + skew))
            n += i / length; i %= length
            output.insert(n, at: i); i += 1
        }
        var scalars = String.UnicodeScalarView()
        for code in output { guard let scalar = Unicode.Scalar(UInt32(code)) else { return nil }; scalars.append(scalar) }
        return String(scalars)
    }
    /// JavaScript's `String.prototype.trim` (white space, line terminators and the byte order mark).
    static func jsTrim(_ text: String) -> String {
        var scalars = Substring(text).unicodeScalars[...]
        while let first = scalars.first, isSpace(first) { scalars = scalars.dropFirst() }
        while let last = scalars.last, isSpace(last) { scalars = scalars.dropLast() }
        return String(scalars)
    }
}
func jsTrim(_ text: String) -> String { RichURL.jsTrim(text) }

/// The model's copy of a tool result never carries render trees (spec §5.2).
func withoutDocs(_ value: Any) -> Any {
    if let list = value as? [Any] { return list.map(withoutDocs) }
    if let object = value as? [String: Any] { return object.filter { $0.key != "doc" && $0.key != "bodyDoc" }.mapValues(withoutDocs) }
    return value
}

// MARK: - Light markdown (model-written text)

private func rx(_ pattern: String) -> NSRegularExpression { try! NSRegularExpression(pattern: pattern) }
private func groups(_ regex: NSRegularExpression, _ text: String) -> [String?]? {
    let ns = text as NSString
    guard let match = regex.firstMatch(in: text, range: NSRange(location: 0, length: ns.length)) else { return nil }
    return (0..<match.numberOfRanges).map { match.range(at: $0).location == NSNotFound ? nil : ns.substring(with: match.range(at: $0)) }
}
// The fence-open, heading and list rules are single left-to-right scans. The regexes they replace backtracked quadratically
// (`# x` + blanks + `y`, a fence followed by blanks and `!`, `- ` + blanks + U+2028). They keep the regexes' results, including
// that `.` never matches \n \r U+0085 U+2028 U+2029 and that `$` also matches before one final line terminator.
private func isLineTerminator(_ scalar: Unicode.Scalar) -> Bool { scalar == "\n" || scalar == "\r" || scalar == "\u{85}" || scalar == "\u{2028}" || scalar == "\u{2029}" }
private func isBlank(_ scalar: Unicode.Scalar) -> Bool { scalar == " " || scalar == "\t" }
/// The line's scalars without one final terminator, or nil when another terminator remains (`.` can't cross it).
private func singleLine(_ line: String) -> [Unicode.Scalar]? {
    var scalars = Array(line.unicodeScalars)
    if let last = scalars.last, isLineTerminator(last) { scalars.removeLast() }
    return scalars.contains(where: isLineTerminator) ? nil : scalars
}
private func scalarString(_ scalars: ArraySlice<Unicode.Scalar>) -> String { var view = String.UnicodeScalarView(); view.append(contentsOf: scalars); return String(view) }
/// ICU's `\s`: white space, including the line terminators and the Unicode separators.
private func isRegexSpace(_ scalar: Unicode.Scalar) -> Bool {
    switch scalar.value { case 9...13, 0x20, 0x85: return true; default: break }
    switch scalar.properties.generalCategory { case .spaceSeparator, .lineSeparator, .paragraphSeparator: return true; default: return false }
}
/// ```` ```lang ````: up to three spaces, three backticks, blanks, an optional language of `[A-Za-z0-9_+#.-]`, blanks, end. Returns the language.
private func fenceLanguage(_ line: String) -> String? {
    let s = Array(line.unicodeScalars)
    var k = 0
    while k < 3, k < s.count, s[k] == " " { k += 1 }
    guard k + 3 <= s.count, s[k] == "`", s[k + 1] == "`", s[k + 2] == "`" else { return nil }
    k += 3
    while k < s.count, isRegexSpace(s[k]) { k += 1 }
    let from = k
    while k < s.count, s[k].isASCII, let c = Optional(s[k].value), (c >= 48 && c <= 57) || (c >= 65 && c <= 90) || (c >= 97 && c <= 122) || c == 95 || c == 43 || c == 35 || c == 46 || c == 45 { k += 1 }
    let language = scalarString(s[from..<k])
    while k < s.count, isRegexSpace(s[k]) { k += 1 }
    return k == s.count || (k == s.count - 1 && isLineTerminator(s[k])) ? language : nil
}
/// ATX heading: one to six `#`, a space or tab, the content, then optional closing `#`s. Level is not capped here.
private func atxHeading(_ line: String) -> (level: Int, content: String)? {
    guard let s = singleLine(line) else { return nil }
    var level = 0
    while level < 7, level < s.count, s[level] == "#" { level += 1 }
    if level == 0 || level > 6 { return nil }
    var start = level
    while start < s.count, isBlank(s[start]) { start += 1 }
    if start == level { return nil }
    var end = s.count
    while end > start, isBlank(s[end - 1]) { end -= 1 }
    while end > start, s[end - 1] == "#" { end -= 1 }
    while end > start, isBlank(s[end - 1]) { end -= 1 }
    if end > start { return (level, scalarString(s[start..<end])) }
    // Only closing marks follow: the content is the first remaining scalar, or the last blank when two or more blanks follow the #s (the regex gave the last one back to `.+?`).
    if start < s.count { return (level, scalarString(s[start...start])) }
    return start - level >= 2 ? (level, scalarString(s[(start - 1)...(start - 1)])) : nil
}
/// List item: indent spaces, a marker (`-*+` or 1–9 digits then `.` or `)`), blanks, content. Same groups as the old regex: [line, indent, marker, content].
private func listGroups(_ line: String) -> [String?]? {
    guard let s = singleLine(line) else { return nil }
    var k = 0
    while k < s.count, s[k] == " " { k += 1 }
    let indent = k
    guard k < s.count else { return nil }
    let markerStart = k
    if s[k] == "-" || s[k] == "*" || s[k] == "+" { k += 1 } else {
        while k < s.count, k - markerStart < 9, s[k].value >= 48, s[k].value <= 57 { k += 1 }
        guard k > markerStart, k < s.count, s[k] == "." || s[k] == ")" else { return nil }
        k += 1
    }
    let markerEnd = k
    while k < s.count, isBlank(s[k]) { k += 1 }
    if k == markerEnd { return nil }
    return [line, String(repeating: " ", count: indent), scalarString(s[markerStart..<markerEnd]), scalarString(s[k...])]
}
private let fenceClose = rx(#"^ {0,3}```\s*$"#)
private let fenceStart = rx(#"^ {0,3}```"#)
private let headingStart = rx(#"^#{1,6}[ \t]"#)
private let ruleRule = rx(#"^ {0,3}([-*_])( *\1){2,} *$"#)
private let quoteStart = rx(#"^ {0,3}>"#)
private let quoteStrip = rx(#"^ {0,3}> ?"#)
private let taskRule = rx(#"^\[([ xX])\][ \t]+(.*)$"#)

enum RichText {
    private typealias S = [Unicode.Scalar]
    private static let escapable = Set(Array("\\`*_~[]()#>-+.!|{}").flatMap { $0.unicodeScalars })
    private static let markOrder: [RichMark] = [.bold, .code, .italic, .strike, .underline]
    private static let delimiters: [(String, [RichMark])] = [("***", [.bold, .italic]), ("**", [.bold]), ("__", [.bold]), ("~~", [.strike]), ("*", [.italic]), ("_", [.italic])]
    private static let trailing = Set(Array(".,;:!?'\")]}").flatMap { $0.unicodeScalars })
    private static func sortMarks(_ marks: [RichMark]) -> [RichMark] { markOrder.filter { marks.contains($0) } }
    private static func isSpace(_ scalar: Unicode.Scalar?) -> Bool { scalar.map { RichURL.isSpace($0) } ?? true }
    private static func isWord(_ scalar: Unicode.Scalar?) -> Bool {
        guard let scalar else { return false }
        switch scalar.properties.generalCategory {
        case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter, .decimalNumber, .letterNumber, .otherNumber: return true
        default: return false
        }
    }
    private static func string(_ scalars: ArraySlice<Unicode.Scalar>) -> String { var view = String.UnicodeScalarView(); view.append(contentsOf: scalars); return String(view) }
    private static func at(_ source: S, _ index: Int) -> Unicode.Scalar? { index >= 0 && index < source.count ? source[index] : nil }
    private static func starts(_ source: S, _ pattern: String, _ index: Int) -> Bool {
        guard index >= 0 else { return false }
        var k = index
        for scalar in pattern.unicodeScalars {
            guard k < source.count, source[k] == scalar else { return false }
            k += 1
        }
        return true
    }
    private static func text(_ value: String, _ marks: [RichMark]) -> RichInline { .text(value, sortMarks(marks)) }
    private static func push(_ out: inout [RichInline], _ node: RichInline) {
        if case let .text(value, marks) = node {
            if value.isEmpty { return }
            if case let .text(previous, previousMarks)? = out.last, previousMarks == marks { out[out.count - 1] = .text(previous + value, marks); return }
        }
        out.append(node)
    }
    private static func stripHidden(_ value: String) -> String { var view = String.UnicodeScalarView(); view.append(contentsOf: value.unicodeScalars.filter { !RichURL.hidden($0) }); return String(view) }

    /// Inline rules, scanned left to right; the first rule that matches at a position wins.
    static func parseInline(_ text: String, marks: [RichMark] = [], links: Bool = true) -> [RichInline] { parseInline(Array(text.unicodeScalars), marks, links) }
    private static func parseInline(_ source: S, _ marks: [RichMark], _ links: Bool) -> [RichInline] {
        var out: [RichInline] = []
        var buffer = String.UnicodeScalarView(), i = 0
        let n = source.count
        func flush() { if !buffer.isEmpty { push(&out, text(String(buffer), marks)); buffer = String.UnicodeScalarView() } }
        var urlSpan = (from: Int.max, end: -1, trimmed: 0)
        var closerCache: [String: [Int]] = [:], newlineCache: [Int]? = nil
        func newlines() -> [Int] {
            if let newlineCache { return newlineCache }
            let found = (0..<n).filter { source[$0] == "\n" }
            newlineCache = found; return found
        }
        /// Every position where `delimiter` can close an emphasis run, ascending.
        func closers(_ delimiter: String) -> [Int] {
            if let cached = closerCache[delimiter] { return cached }
            let width = delimiter.unicodeScalars.count, underscore = delimiter.hasPrefix("_")
            var found: [Int] = []
            var k = 0
            while k <= n - width {
                defer { k += 1 }
                if !starts(source, delimiter, k) || isSpace(at(source, k - 1)) { continue }
                if delimiter == "*", at(source, k + 1) == "*" || at(source, k - 1) == "*" { continue }
                if delimiter == "_", at(source, k + 1) == "_" || at(source, k - 1) == "_" { continue }
                if underscore, isWord(at(source, k + width)) { continue }
                found.append(k)
            }
            closerCache[delimiter] = found
            return found
        }
        scan: while i < n {
            let char = source[i]
            if char == "\\", i + 1 < n, escapable.contains(source[i + 1]) { buffer.append(source[i + 1]); i += 2; continue }
            if char == "\n" { flush(); out.append(.lineBreak); i += 1; continue }
            if char == "`" {
                if let close = ((i + 1)..<n).first(where: { source[$0] == "`" }), close > i + 1, !source[(i + 1)..<close].contains("\n") {
                    flush(); push(&out, text(string(source[(i + 1)..<close]), marks + [.code])); i = close + 1; continue
                }
            }
            if links, char == "[" {
                var j = i + 1
                while j < n, source[j] != "[", source[j] != "]", source[j] != "\n" { j += 1 }
                if j > i + 1, j < n, source[j] == "]", j + 1 < n, source[j + 1] == "(" {
                    var k = j + 2
                    while k < n, source[k] != "(", source[k] != ")", !RichURL.isSpace(source[k]) { k += 1 }
                    if k > j + 2, k < n, source[k] == ")" {
                        flush()
                        let url = RichURL.safe(string(source[(j + 2)..<k]))
                        let inner = parseInline(Array(source[(i + 1)..<j]), marks, false)
                        if let url {
                            out.append(.link(url, inner.map { node in if case let .text(value, nodeMarks) = node { return .text(stripHidden(value), nodeMarks) }; return node }))
                        } else { inner.forEach { push(&out, $0) } }
                        i = k + 1; continue
                    }
                }
            }
            if links, starts(source, "https://", i) || starts(source, "http://", i), !isWord(at(source, i - 1)) {
                let begin = i + (starts(source, "https://", i) ? 8 : 7)
                // The end of a URL doesn't depend on where it starts, so glued "http://http://…" runs share one scan.
                if !(begin >= urlSpan.from && begin <= urlSpan.end) {
                    var j = begin
                    while j < n, !RichURL.isSpace(source[j]), !"<>()[]".unicodeScalars.contains(source[j]) { j += 1 }
                    var trimmed = j
                    while trimmed > begin, trailing.contains(source[trimmed - 1]) { trimmed -= 1 }
                    urlSpan = (begin, j, trimmed)
                }
                // More than 2000 scalars can never pass RichURL.safe, so skip building the string.
                if urlSpan.end > begin, urlSpan.trimmed - i <= 2000 {
                    let url = Array(source[i..<urlSpan.trimmed])
                    if let safe = RichURL.safe(string(url[...])) {
                        flush(); out.append(.link(safe, [text(string(url[...]), marks)])); i += url.count; continue
                    }
                }
            }
            for (delimiter, added) in delimiters {
                guard starts(source, delimiter, i) else { continue }
                let width = delimiter.unicodeScalars.count
                let underscore = delimiter.hasPrefix("_")
                if isSpace(at(source, i + width)) || (underscore && isWord(at(source, i - 1))) { break }
                // Closers don't depend on the opener, so each delimiter's closer positions are found once per call and searched by bisection.
                var close = -1
                let from = i + width + 1
                let list = closers(delimiter)
                var lo = 0, hi = list.count
                while lo < hi { let mid = (lo + hi) / 2; if list[mid] < from { lo = mid + 1 } else { hi = mid } }
                if lo < list.count {
                    let candidate = list[lo]
                    let breaks = newlines()
                    var a = 0, b = breaks.count
                    while a < b { let mid = (a + b) / 2; if breaks[mid] < i + width { a = mid + 1 } else { b = mid } }
                    if !(a < breaks.count && breaks[a] < candidate) { close = candidate }
                }
                if close < 0 { break }
                flush()
                parseInline(Array(source[(i + width)..<close]), marks + added, links).forEach { push(&out, $0) }
                i = close + width
                continue scan
            }
            buffer.append(char); i += 1
        }
        flush()
        return out
    }
    private static func isBlank(_ node: RichInline) -> Bool {
        switch node { case .lineBreak: return true; case let .text(value, _): return jsTrim(value).isEmpty; default: return false }
    }
    private static func trimInlines(_ items: [RichInline]) -> [RichInline] {
        var out = items
        while let last = out.last, isBlank(last) { out.removeLast() }
        while let first = out.first, isBlank(first) { out.removeFirst() }
        if case let .text(value, marks)? = out.first { out[0] = .text(String(String.UnicodeScalarView(value.unicodeScalars.drop { RichURL.isSpace($0) })), marks) }
        if case let .text(value, marks)? = out.last {
            var scalars = value.unicodeScalars[...]
            while let last = scalars.last, RichURL.isSpace(last) { scalars = scalars.dropLast() }
            out[out.count - 1] = .text(String(scalars), marks)
        }
        return out
    }
    private static func itemOf(_ content: String) -> RichListItem {
        let task = groups(taskRule, content)
        let inlines = trimInlines(parseInline(Array((task?[2] ?? content).unicodeScalars), [], true))
        let blocks: [RichBlock] = inlines.isEmpty ? [] : [.paragraph(inlines)]
        if let task { return RichListItem(checked: task[1] != " ", blocks: blocks) }
        return RichListItem(checked: nil, blocks: blocks)
    }
    private static func matches(_ regex: NSRegularExpression, _ line: String) -> Bool { regex.firstMatch(in: line, range: NSRange(location: 0, length: (line as NSString).length)) != nil }

    /// The light subset (spec §5.3): paragraphs, breaks, emphasis, code, lists (one nesting level), quotes, fences, headings, links.
    static func parseLight(_ source: String, depth: Int = 0) -> RichDoc {
        let lines = source.replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n").components(separatedBy: "\n")
        var blocks: [RichBlock] = []
        var i = 0
        func paragraph(_ value: String) {
            let inlines = trimInlines(parseInline(Array(value.unicodeScalars), [], true))
            if !inlines.isEmpty { blocks.append(.paragraph(inlines)) }
        }
        while i < lines.count {
            let line = lines[i]
            if jsTrim(line).isEmpty { i += 1; continue }
            if let language = fenceLanguage(line) {
                var body: [String] = []; i += 1
                while i < lines.count, !matches(fenceClose, lines[i]) { body.append(lines[i]); i += 1 }
                i += 1
                var value = body.joined(separator: "\n")
                while value.hasSuffix("\n") { value.removeLast() }
                if !jsTrim(value).isEmpty { blocks.append(.code(language: language.isEmpty ? nil : language.lowercased(), text: value, lines: nil)) }
                continue
            }
            if let heading = atxHeading(line) {
                let inlines = trimInlines(parseInline(Array(heading.content.unicodeScalars), [], true))
                if !inlines.isEmpty { blocks.append(.heading(min(heading.level, 3), inlines)) }
                i += 1; continue
            }
            if matches(ruleRule, line) {
                if let last = blocks.last, last != .rule { blocks.append(.rule) }
                i += 1; continue
            }
            if matches(quoteStart, line) {
                var body: [String] = []
                while i < lines.count, matches(quoteStart, lines[i]) {
                    let ns = lines[i] as NSString
                    let range = quoteStrip.firstMatch(in: lines[i], range: NSRange(location: 0, length: ns.length))?.range ?? NSRange(location: 0, length: 0)
                    body.append(ns.replacingCharacters(in: range, with: "")); i += 1
                }
                let joined = body.joined(separator: "\n")
                let inner: [RichBlock] = depth < 4 ? parseLight(joined, depth: depth + 1).blocks : [.paragraph(trimInlines(parseInline(Array(joined.unicodeScalars), [], true)))]
                if !inner.isEmpty { blocks.append(.quote(inner)) }
                continue
            }
            if let marker = listGroups( line), (marker[1] ?? "").count < 2 {
                let ordered = (marker[2] ?? "").contains { $0.isASCII && $0.isNumber }
                let start = ordered ? Int((marker[2] ?? "").filter { $0.isASCII && $0.isNumber }) ?? 1 : 1
                var items: [RichListItem] = []
                while i < lines.count {
                    guard let current = listGroups( lines[i]), (current[1] ?? "").count < 2, (current[2] ?? "").contains(where: { $0.isASCII && $0.isNumber }) == ordered else { break }
                    var item = itemOf(current[3] ?? "")
                    i += 1
                    var nested: [RichListItem] = []
                    var nestedOrdered: Bool? = nil
                    while i < lines.count {
                        guard let child = listGroups( lines[i]), (child[1] ?? "").count >= 2 else { break }
                        let childOrdered = (child[2] ?? "").contains { $0.isASCII && $0.isNumber }
                        if nestedOrdered == nil { nestedOrdered = childOrdered }
                        if childOrdered != nestedOrdered { break }
                        nested.append(itemOf(child[3] ?? "")); i += 1
                    }
                    if !nested.isEmpty { item.blocks.append(.list(ordered: nestedOrdered ?? false, start: nil, items: nested)) }
                    items.append(item)
                }
                blocks.append(.list(ordered: ordered, start: ordered && start != 1 ? start : nil, items: items))
                continue
            }
            var body: [String] = []
            while i < lines.count, !jsTrim(lines[i]).isEmpty, !matches(fenceStart, lines[i]), !matches(headingStart, lines[i]), !matches(quoteStart, lines[i]),
                  !(listGroups( lines[i]).map { ($0[1] ?? "").count < 2 } ?? false), !matches(ruleRule, lines[i]) {
                body.append(lines[i]); i += 1
            }
            // A line that only looks like an opener ("# ", "```a b") is ordinary text, so the scan always moves forward.
            if body.isEmpty { body.append(lines[i]); i += 1 }
            paragraph(body.joined(separator: "\n"))
        }
        while let last = blocks.last, last == .rule { blocks.removeLast() }
        return RichDoc(blocks: blocks)
    }
}

// MARK: - Plan (what the renderer draws; checks assert on it without rendering)

/// One styled stretch of text. `link` is set only for URLs that passed `RichURL.safe`.
struct RichRun: Equatable, Sendable {
    var text: String
    var marks: [RichMark] = []
    var link: String? = nil
    var mention: String? = nil
    /// The host shown after a link whose text names another domain, or the "Opens host" hint on a link run.
    var note = false
    var title: String? = nil
}
enum CodeToken: String, Sendable { case plain, key, string, number, literal }
enum CodeLineStyle: String, Sendable { case plain, add, del, hunk }
struct CodeSpan: Equatable, Sendable { var text: String; var token: CodeToken }
struct CodeRow: Equatable, Sendable { var number: Int?; var style: CodeLineStyle; var spans: [CodeSpan] }
struct CodePlan: Equatable, Sendable {
    var text: String
    var language: String
    var kind: String
    var rows: [CodeRow]
    var copyLabel: String
    var copiedLabel: String
    var more: String?
}
struct RichPlanItem: Equatable, Sendable { var checked: Bool?; var blocks: [PlanBlock] }
struct RichPlanTable: Equatable, Sendable { var header: [[RichRun]]; var rows: [[[RichRun]]]; var align: [String?] }
struct RichPlanRef: Equatable, Sendable { var kind: String; var kindLabel: String; var icon: String; var title: String; var host: String?; var link: String? }
indirect enum PlanBlock: Equatable, Sendable {
    case heading(level: Int, runs: [RichRun])
    case paragraph([RichRun])
    case list(ordered: Bool, start: Int, items: [RichPlanItem])
    case quote([PlanBlock])
    case callout(tone: String, icon: String, [PlanBlock])
    case details(summary: [RichRun], collapsed: Bool, [PlanBlock])
    case code(CodePlan)
    case table(RichPlanTable)
    case rule
    case columns([[PlanBlock]])
    case ref(RichPlanRef)
    case more(String)

    var kind: String {
        switch self {
        case .heading: return "heading"; case .paragraph: return "paragraph"; case .list: return "list"; case .quote: return "quote"
        case .callout: return "callout"; case .details: return "details"; case .code: return "code"; case .table: return "table"
        case .rule: return "rule"; case .columns: return "columns"; case .ref: return "ref"; case .more: return "more"
        }
    }
    /// Direct child blocks (list items, quote and callout bodies, columns).
    var children: [PlanBlock] {
        switch self {
        case let .list(_, _, items): return items.flatMap(\.blocks)
        case let .quote(blocks), let .callout(_, _, blocks), let .details(_, _, blocks): return blocks
        case let .columns(columns): return columns.flatMap { $0 }
        default: return []
        }
    }
    /// Every run in this block and below, in reading order.
    var runs: [RichRun] {
        switch self {
        case let .heading(_, runs), let .paragraph(runs): return runs
        case let .details(summary, _, blocks): return summary + blocks.flatMap(\.runs)
        case let .table(table): return (table.header + table.rows.flatMap { $0 }).flatMap { $0 }
        case let .ref(ref): return [RichRun(text: ref.title, link: ref.link)]
        default: return children.flatMap(\.runs)
        }
    }
    /// This block and every block below it.
    var all: [PlanBlock] { [self] + children.flatMap(\.all) }
}

struct RichPlan: Equatable, Sendable {
    var blocks: [PlanBlock]
    var all: [PlanBlock] { blocks.flatMap(\.all) }
    var runs: [RichRun] { blocks.flatMap(\.runs) }

    static func build(_ doc: RichDoc, moreHint: String? = nil) -> RichPlan {
        let config = RichConfig.shared
        var blocks = doc.blocks.map { block($0, config) }
        let cut = (doc.truncatedBlocks ?? 0) + ((doc.truncatedChars ?? 0) > 0 ? 1 : 0)
        if cut > 0 {
            let count = (doc.truncatedBlocks ?? 0) > 0 ? "\(doc.truncatedBlocks ?? 0) blocks" : "\(doc.truncatedChars ?? 0) characters"
            blocks.append(.more(config.label("more").replacingOccurrences(of: "{count}", with: count) + (moreHint.map { " · \($0)" } ?? "")))
        }
        return RichPlan(blocks: blocks)
    }
    static func light(_ text: String) -> RichPlan { build(RichText.parseLight(text)) }

    private static let domain = try! NSRegularExpression(pattern: #"^(?:https?://)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)/?$"#, options: [.caseInsensitive])
    private static func plain(_ items: [RichInline]) -> String {
        items.map { item -> String in
            switch item {
            case let .text(value, _): return value
            case let .link(_, inner): return plain(inner)
            case let .mention(_, label, _): return label
            case .lineBreak: return " "
            }
        }.joined()
    }
    /// The host to show after link text that names a different domain, or nil.
    static func mismatch(label: String, url: String) -> String? {
        let host = RichURL.host(url)
        let text = jsTrim(label) as NSString
        guard !host.isEmpty, let match = domain.firstMatch(in: text as String, range: NSRange(location: 0, length: text.length)), match.numberOfRanges > 1 else { return nil }
        let claimed = text.substring(with: match.range(at: 1)).lowercased()
        return claimed != host && !host.hasSuffix("." + claimed) ? host : nil
    }
    static func runs(_ items: [RichInline], _ config: RichConfig = .shared, link: String? = nil, title: String? = nil) -> [RichRun] {
        var out: [RichRun] = []
        func add(_ run: RichRun) {
            if run.note == false, run.mention == nil, let last = out.last, last.note == false, last.mention == nil, last.marks == run.marks, last.link == run.link { out[out.count - 1].text += run.text } else { out.append(run) }
        }
        for item in items {
            switch item {
            case .lineBreak: add(RichRun(text: "\n", link: link, title: title))
            case let .text(value, marks): add(RichRun(text: value, marks: marks, link: link, title: title))
            case let .mention(kind, label, url):
                let safe = link ?? url.flatMap { RichURL.safe($0) }
                let hint = safe.map { config.label("opensHost").replacingOccurrences(of: "{host}", with: RichURL.host($0)) }
                out.append(RichRun(text: label, link: safe, mention: kind, title: hint))
                if link == nil, let safe, let host = mismatch(label: label, url: safe) { out.append(RichRun(text: " (\(host))", note: true)) }
            case let .link(url, inner):
                guard let safe = RichURL.safe(url) else { out += runs(inner, config, link: link, title: title); continue }
                let hint = config.label("opensHost").replacingOccurrences(of: "{host}", with: RichURL.host(safe))
                out += runs(inner, config, link: safe, title: hint)
                if let host = mismatch(label: plain(inner), url: safe) { out.append(RichRun(text: " (\(host))", note: true)) }
            }
        }
        return out
    }
    private static func block(_ block: RichBlock, _ config: RichConfig) -> PlanBlock {
        switch block {
        case let .heading(level, items): return .heading(level: min(max(level, 1), 3), runs: runs(items, config))
        case let .paragraph(items): return .paragraph(runs(items, config))
        case let .list(ordered, start, items): return .list(ordered: ordered, start: start ?? 1, items: items.map { RichPlanItem(checked: $0.checked, blocks: $0.blocks.map { Self.block($0, config) }) })
        case let .quote(blocks): return .quote(blocks.map { Self.block($0, config) })
        case let .callout(tone, blocks): return .callout(tone: tone, icon: tone == "alert" ? "!" : tone == "warn" ? "△" : tone == "ok" ? "✓" : "i", blocks.map { Self.block($0, config) })
        case let .details(summary, blocks): return .details(summary: runs(summary, config), collapsed: true, blocks.map { Self.block($0, config) })
        case let .code(language, text, lines): return .code(CodePlanner.plan(text: text, language: language, lines: lines ?? false, config: config))
        case let .table(header, rows, align):
            return .table(RichPlanTable(header: header.map { runs($0, config) }, rows: rows.map { $0.map { runs($0, config) } }, align: align ?? []))
        case .rule: return .rule
        case let .columns(columns): return .columns(columns.map { $0.map { Self.block($0, config) } })
        case let .ref(kind, title, url):
            let icon = kind == "page" ? "▤" : kind == "database" ? "▦" : kind == "image" ? "▨" : kind == "embed" ? "◫" : "⎙"
            // An image is never loaded: it shows its title and a note, and has no link target.
            let label = kind == "image" ? "\(title) · \(config.label("imageNotLoaded"))" : title
            let host = kind == "image" ? url.map { RichURL.host($0) }.flatMap { $0.isEmpty ? nil : $0 } : nil
            return .ref(RichPlanRef(kind: kind, kindLabel: config.refKinds[kind] ?? kind, icon: icon, title: label, host: host, link: kind == "image" ? nil : url.flatMap { RichURL.safe($0) }))
        }
    }
}

enum CodePlanner {
    private static let jsonToken = try! NSRegularExpression(pattern: #"("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|(-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)"#)
    static func kind(_ language: String?) -> String {
        switch language { case "diff", "patch": return "diff"; case "json": return "json"; case "log": return "log"; default: return "code" }
    }
    static func jsonSpans(_ line: String) -> [CodeSpan] {
        let ns = line as NSString
        var spans: [CodeSpan] = [], last = 0
        for match in jsonToken.matches(in: line, range: NSRange(location: 0, length: ns.length)) {
            if match.range.location > last { spans.append(CodeSpan(text: ns.substring(with: NSRange(location: last, length: match.range.location - last)), token: .plain)) }
            if match.range(at: 1).location != NSNotFound {
                spans.append(CodeSpan(text: ns.substring(with: match.range(at: 1)), token: match.range(at: 2).location != NSNotFound ? .key : .string))
                if match.range(at: 2).location != NSNotFound { spans.append(CodeSpan(text: ns.substring(with: match.range(at: 2)), token: .plain)) }
            } else if match.range(at: 3).location != NSNotFound { spans.append(CodeSpan(text: ns.substring(with: match.range(at: 3)), token: .literal)) }
            else { spans.append(CodeSpan(text: ns.substring(with: match.range(at: 4)), token: .number)) }
            last = match.range.location + match.range.length
        }
        if last < ns.length { spans.append(CodeSpan(text: ns.substring(from: last), token: .plain)) }
        return spans
    }
    static func plan(text: String, language: String?, lines: Bool = false, more: Int? = nil, config: RichConfig = .shared) -> CodePlan {
        let kind = kind(language?.lowercased())
        var body = text
        if body.hasSuffix("\n") { body.removeLast() }
        let rows = body.components(separatedBy: "\n").enumerated().map { index, row -> CodeRow in
            var style = CodeLineStyle.plain
            if kind == "diff" { style = row.hasPrefix("+") && !row.hasPrefix("+++") ? .add : row.hasPrefix("-") && !row.hasPrefix("---") ? .del : row.hasPrefix("@@") ? .hunk : .plain }
            return CodeRow(number: lines ? index + 1 : nil, style: style, spans: kind == "json" ? jsonSpans(row) : [CodeSpan(text: row, token: .plain)])
        }
        return CodePlan(text: text, language: language ?? "", kind: kind, rows: rows, copyLabel: config.label("copy"), copiedLabel: config.label("copied"),
                        more: more.flatMap { $0 > 0 ? config.label("moreLines").replacingOccurrences(of: "{count}", with: String($0)) : nil })
    }
}
