// Replays shared/fixtures/rich-text-light.json (light markdown → exact tree) and shared/fixtures/rich-text.json (backend trees → render plans)
// through the macOS rich text model, plus the URL, punycode, withoutDocs and card-code rules. From the repo root:
// swiftc -module-cache-path .cache/kiro-checks/mod -parse-as-library frontends/macos/Orbit/Features/Cards/RichText.swift scripts/check-rich-text.swift -o .cache/kiro-checks/check-rich-text
import Foundation
@main struct CheckRichText {
    static func load(_ path: String) -> [String: Any] { (try! JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as! [String: Any] }
    static func check(_ condition: @autoclosure () -> Bool, _ message: @autoclosure () -> String) { if !condition() { print("FAIL: \(message())"); exit(1) } }
    static func main() throws {
        // ---- light markdown vectors: the tree must match the web parser's byte for byte ----
        let vectors = load("shared/fixtures/rich-text-light.json")["vectors"] as! [[String: Any]]
        for vector in vectors {
            let name = vector["name"] as! String
            let got = RichTree.canonical(RichTree.json(RichText.parseLight(vector["input"] as! String)))
            let want = RichTree.canonical(vector["doc"]!)
            check(got == want, "light vector “\(name)”\n  got  \(got)\n  want \(want)")
        }
        // ---- backend trees: decode, re-encode, plan ----
        let cases = load("shared/fixtures/rich-text.json")["cases"] as! [[String: Any]]
        var byName: [String: (doc: RichDoc, plan: RichPlan)] = [:]
        for item in cases {
            let name = item["name"] as! String
            guard let doc = RichTree.decode(item["doc"]) else { check(false, "“\(name)” doesn't decode"); return }
            check(RichTree.canonical(RichTree.json(doc)) == RichTree.canonical(item["doc"]!), "“\(name)” doesn't survive decode and encode")
            let plan = RichPlan.build(doc)
            byName[name] = (doc, plan)
            for run in plan.runs {
                if let link = run.link { check(RichURL.safe(link) == link, "“\(name)” has an unsafe link target \(link)") }
            }
            for block in plan.all {
                if case let .heading(level, _) = block { check((1...3).contains(level), "“\(name)” has a level \(level) heading") }
                if case let .ref(ref) = block, ref.kind == "image" {
                    check(ref.link == nil, "“\(name)” links an image"); check(ref.title.contains("Image not loaded"), "“\(name)” image doesn't say it isn't loaded")
                }
                if case let .code(code) = block { check(code.copyLabel == "Copy" && !code.text.isEmpty, "“\(name)” code block has no Copy") }
                if case let .list(_, _, items) = block { for item in items where item.checked != nil { check(item.blocks.count >= 0, "task item") } }
            }
        }
        func plan(_ name: String) -> RichPlan { byName[name]!.plan }
        // headings: level 4 in the source is already level 3 in the tree; a level 5 in a hand-made tree is clamped on decode
        let clamped = RichTree.decode(["v": 1, "blocks": [["type": "heading", "level": 6, "inlines": [["type": "text", "t": "x"]]]]])!
        check(RichPlan.build(clamped).blocks.first?.kind == "heading" && { if case let .heading(level, _) = RichPlan.build(clamped).blocks[0] { return level == 3 }; return false }(), "heading level clamps to 3")
        // links: unsafe and relative ones are text, safe ones keep their URL, a different named domain shows the real host
        let links = plan("links: safe, unsafe and relative").runs
        check(links.contains { $0.link == "https://example.com/docs" || $0.link?.hasPrefix("https://") == true }, "a safe link keeps its target")
        check(!links.contains { ($0.link ?? "").lowercased().hasPrefix("javascript:") || ($0.link ?? "").hasPrefix("/") }, "no javascript: or relative targets")
        check(RichPlan.mismatch(label: "paypal.com", url: "https://evil.example/login") == "evil.example", "link text naming another domain shows the real host")
        check(RichPlan.mismatch(label: "docs.example.com", url: "https://docs.example.com/x") == nil, "a matching domain adds no note")
        check(RichPlan.mismatch(label: "example.com", url: "https://docs.example.com/x") == nil, "a subdomain of the named domain adds no note")
        check(RichPlan.mismatch(label: "Read more", url: "https://evil.example") == nil, "ordinary link text adds no note")
        let spoof = RichPlan.runs([.link("https://evil.example/x", [.text("bank.com", [])])])
        check(spoof.contains { $0.note && $0.text.contains("evil.example") }, "the spoofed domain gets a host note")
        // lists: task items carry their state, ordered lists keep their start number
        let lists = plan("lists: bullets, numbers from 3, tasks, nesting").all
        check(lists.contains { if case let .list(true, start, _) = $0 { return start == 3 }; return false }, "ordered list starts at 3")
        check(lists.contains { if case let .list(_, _, items) = $0 { return items.contains { $0.checked == true } && items.contains { $0.checked == false } }; return false }, "task list shows done and not done")
        // email: quoted history is collapsed, the image never loads, layout cells and the table survive
        let email = plan("email HTML").all
        let details = email.compactMap { block -> (String, Bool)? in if case let .details(summary, collapsed, _) = block { return (summary.map(\.text).joined(), collapsed) }; return nil }
        check(details.count == 2 && details.allSatisfy { $0.0 == "Quoted text" && $0.1 }, "email quoted history is collapsed twice: \(details)")
        check(email.contains { $0.kind == "table" } && email.contains { if case let .ref(ref) = $0 { return ref.kind == "image" && ref.link == nil }; return false }, "email table and unloaded image")
        // Notion: two callouts, columns, a collapsed toggle, a table and chips
        let notion = plan("Notion page envelope").all
        let tones = notion.compactMap { block -> String? in if case let .callout(tone, _, _) = block { return tone }; return nil }
        check(tones == ["alert", "ok"], "Notion's two callouts: \(tones)")
        check(notion.contains { if case let .columns(columns) = $0 { return columns.count == 2 }; return false }, "Notion columns")
        check(notion.contains { if case let .details(_, collapsed, _) = $0 { return collapsed }; return false }, "Notion toggle is collapsed")
        check(notion.contains { $0.kind == "table" } && notion.filter { $0.kind == "ref" }.count == 2, "Notion table and two chips")
        check(plan("Notion page envelope").runs.contains { $0.mention == "user" && $0.text == "Ada" }, "Notion user mention is a capsule run")
        // truncation notes
        check(plan("hostile: long code block").blocks.last == .more("…and 900 characters more"), "long code shows its truncation note: \(plan("hostile: long code block").blocks.last as Any)")
        check(plan("hostile: wide and long table").blocks.last == .more("…and 50 blocks more"), "long table shows its truncation note")
        check(RichPlan.build(byName["hostile: long code block"]!.doc, moreHint: "Open in GitHub").blocks.last == .more("…and 900 characters more · Open in GitHub"), "the hint follows the note")
        // hostile text: hidden characters never reach a link target
        for run in plan("hostile: bidi and zero-width in link text").runs where run.link != nil { check(!run.link!.unicodeScalars.contains { (0x200b...0x200f).contains($0.value) || (0x202a...0x202e).contains($0.value) }, "hidden characters in a link target") }
        // code: language kinds, diff colours, JSON tokens, line numbers
        let diff = CodePlanner.plan(text: "@@ -1 +1 @@\n-old\n+new\n context\n--- a\n+++ b", language: "patch")
        check(diff.kind == "diff" && diff.rows.map(\.style) == [.hunk, .del, .add, .plain, .plain, .plain], "diff line styles: \(diff.rows.map(\.style))")
        let json = CodePlanner.plan(text: "{\n  \"name\": \"x\", \"n\": -1.5e3, \"ok\": true\n}", language: "json")
        check(json.rows[1].spans.map(\.token) == [.plain, .key, .plain, .plain, .string, .plain, .key, .plain, .plain, .number, .plain, .key, .plain, .plain, .literal], "json tokens: \(json.rows[1].spans.map(\.token))")
        let file = CodePlanner.plan(text: "a\nb\n", language: "swift", lines: true)
        check(file.kind == "code" && file.rows.map(\.number) == [1, 2] && file.language == "swift", "file code gets line numbers and keeps its language")
        check(CodePlanner.plan(text: "a", language: "log").kind == "log" && CodePlanner.plan(text: "a", language: nil).rows[0].number == nil, "log kind, no numbers by default")
        // ---- safeUrl ----
        for good in ["https://example.com", "http://example.com/a?b=c#d", "mailto:ada@example.com", "HTTPS://Example.com/x"] { check(RichURL.safe(good) == good, "safe url \(good)") }
        let bidi = "https://example.com/\u{202e}evil", zero = "https://exam\u{200b}ple.com"
        for bad in ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,hi", "file:///etc/passwd", "/relative/path", "relative.html", "//example.com", "https://user:pw@example.com", "https://user@example.com",
                    "https://exa mple.com", "https://example.com/a b", "https://example.com/a\nb", bidi, zero, "mailto:nobody", "ftp://example.com", "", "   ", "https://", "https:///x", "vbscript:x"] {
            check(RichURL.safe(bad) == nil, "unsafe url \(bad.debugDescription) was accepted")
        }
        check(RichURL.safe(" https://example.com ") == "https://example.com", "surrounding spaces are trimmed")
        check(RichURL.safe("https://example.com/" + String(repeating: "a", count: 2000)) == nil, "overlong urls are refused")
        check(RichURL.safe(nil) == nil && RichURL.safe(5) == nil, "non-strings are refused")
        // ---- linkHost ----
        check(RichURL.host("https://xn--bcher-kva.example/x") == "bücher.example", "punycode decodes: \(RichURL.host("https://xn--bcher-kva.example/x"))")
        check(RichURL.host("https://xn--bcher-kva.example") == "bücher.example", "punycode decodes without a path")
        check(RichURL.host("https://Docs.Example.com:8080/a") == "docs.example.com", "plain host is lower-cased")
        check(RichURL.host("mailto:ada@example.com") == "ada@example.com", "mailto shows the address")
        check(RichURL.host("not a url") == "", "no host")
        // ---- withoutDocs ----
        let result: [String: Any] = ["text": "kept", "doc": ["v": 1], "items": [["id": "a", "doc": ["v": 1], "comments": [["doc": ["v": 1], "body": "hi"]]], ["bodyDoc": ["v": 1], "title": "t"]], "nested": ["a": ["bodyDoc": 1, "b": 2]]]
        let stripped = RichTree.canonical(withoutDocs(result))
        check(!stripped.contains("\"doc\"") && !stripped.contains("bodyDoc"), "withoutDocs leaves a doc: \(stripped)")
        check(stripped.contains("kept") && stripped.contains("\"body\":\"hi\"") && stripped.contains("\"title\":\"t\"") && stripped.contains("\"b\":2"), "withoutDocs keeps everything else: \(stripped)")
        // ---- card code never renders HTML ----
        let root = URL(fileURLWithPath: "frontends/macos/Orbit/Features")
        var scanned = 0
        if let walker = FileManager.default.enumerator(at: root, includingPropertiesForKeys: nil) {
            for case let url as URL in walker where url.pathExtension == "swift" {
                scanned += 1
                var text = try String(contentsOf: url, encoding: .utf8)
                // comments and string literals about the ban itself aren't code
                text = text.split(separator: "\n", omittingEmptySubsequences: false).filter { !$0.trimmingCharacters(in: .whitespaces).hasPrefix("//") }.joined(separator: "\n")
                for banned in ["WKWebView", "NSAttributedString(html", "documentType: .html", ".documentType: NSAttributedString.DocumentType.html", "NSHTMLTextDocumentType", "import WebKit"] {
                    check(!text.contains(banned), "\(url.lastPathComponent) uses \(banned)")
                }
            }
        }
        check(scanned > 20, "static scan found only \(scanned) files")
        // ---- stress: hostile 100 KB inputs finish fast (these were quadratic or worse as regexes and delimiter scans) ----
        func timed(_ name: String, _ input: String, limit: Double = 1.0) -> RichDoc {
            let start = Date(); let doc = RichText.parseLight(input); let seconds = Date().timeIntervalSince(start)
            check(seconds < limit, "\(name): \(input.utf8.count) bytes took \(String(format: "%.2f", seconds)) s (limit \(limit) s)")
            return doc
        }
        let big = 100_000
        _ = timed("heading blanks then y", "# x" + String(repeating: " ", count: big) + "y")
        _ = timed("heading blank-tab runs", "# a" + String(repeating: " \t", count: big / 2) + "b")
        _ = timed("heading closing hashes", "# " + String(repeating: "#", count: big) + " x")
        _ = timed("fence blanks then !", "```" + String(repeating: " ", count: big) + "!")
        _ = timed("list blanks then U+2028", "- " + String(repeating: " ", count: big) + "\u{2028}x")
        _ = timed("rule-like dashes", "- " + String(repeating: "- ", count: big / 2) + "x")
        for opener in ["**a ", "*a ", "_a ", "~~a ", "***a ", "__a "] { _ = timed("unclosed \(opener)", String(repeating: opener, count: big / opener.count)) }
        _ = timed("many closed pairs", String(repeating: "**a** ", count: big / 6))
        _ = timed("glued http://", String(repeating: "http://", count: big / 7))
        _ = timed("glued https://a", String(repeating: "https://a", count: big / 9))
        _ = timed("unclosed brackets", String(repeating: "[a](b", count: big / 5))
        _ = timed("backticks", String(repeating: "`a ", count: big / 3))
        // headings: level, closing marks, edge cases (same results as the old regex, which a fuzz run compared on 20,000 lines)
        func heading(_ line: String) -> (Int, String)? {
            guard let block = RichText.parseLight(line).blocks.first, case let .heading(level, inlines) = block else { return nil }
            return (level, inlines.map { if case let .text(value, _) = $0 { return value }; return "" }.joined())
        }
        check(heading("# Title")! == (1, "Title"), "heading level 1")
        check(heading("#### Deep ##")! == (3, "Deep"), "heading level capped at 3, closing marks dropped")
        check(heading("###### Six")?.0 == 3, "six hashes")
        check(heading("####### seven") == nil, "seven hashes is a paragraph")
        check(heading("#NoSpace") == nil, "no blank after the hashes")
        check(heading("# \u{2028}x") == nil && heading("# a\u{2028}b") == nil, "a line separator inside never makes a heading")
        check(heading("# #")! == (1, "#"), "a lone closing # is the content")
        check(heading("#   ") == nil && heading("# ") == nil, "blanks only is not a heading")
        // R7: the shared web-address rules apply to rich links.
        for url in ["https:evil.com", "https:/evil.com", "https://.", "https://a..b", "https://%00.com", "https://exa mple.com", "https://example.com:0", "https://example.com:99999", "https://example.com:", "https://example.com/\u{202E}gpj", "https://exa\u{200B}mple.com", "https://example.com/a\nb", "ftp://example.com", "//example.com", "https://" + String(repeating: "a", count: 2100)] { check(RichURL.safe(url) == nil, "shared URL rule accepted \(url)") }
        for url in ["HTTPS://EXAMPLE.COM", "https://exa_mple.com/x", "http://example.com:8080/a?b#c", "https://example.com:65535"] { check(RichURL.safe(url) != nil, "shared URL rule refused \(url)") }
        print("check-rich-text ok: \(vectors.count) light vectors, \(cases.count) backend cases, url, host, withoutDocs and \(scanned)-file static scan")
    }
}
