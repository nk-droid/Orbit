import Foundation

/// shared/config/parallel.json (spec: .kiro/specs/parallel-tools). Bundled as Parallel.json; checks load it from the repo by URL.
/// A tool missing from `tools` runs ordered: parallel is opt-in.
struct ParallelRules: @unchecked Sendable {
    let clientCalls: Int
    let batchMax: Int
    let batchReads: Int
    let tools: [String: String]
    let batchChars: [String: Int]
    let group: [String: Any]
    init(_ config: [String: Any]) {
        clientCalls = max(1, config["clientCalls"] as? Int ?? 1); batchMax = config["batchMax"] as? Int ?? 10; batchReads = config["batchReads"] as? Int ?? 3
        tools = config["tools"] as? [String: String] ?? [:]; batchChars = config["batchChars"] as? [String: Int] ?? [:]; group = config["group"] as? [String: Any] ?? [:]
    }
    init(url: URL) throws {
        guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { throw NSError(domain: "OrbitParallel", code: 1, userInfo: [NSLocalizedDescriptionKey: "The parallel tool settings are unreadable. Rebuild Orbit."]) }
        self.init(value)
    }
    /// Loaded once from the app bundle. Without the file every tool runs ordered, one call at a time.
    static let shared: ParallelRules = {
        guard let url = Bundle.main.url(forResource: "Parallel", withExtension: "json"), let rules = try? ParallelRules(url: url) else { return ParallelRules([:]) }
        return rules
    }()
    private func text(_ key: String, _ fallback: String) -> String { group[key] as? String ?? fallback }
    var groupMax: Int { group["max"] as? Int ?? 10 }
    var groupTitle: String { text("title", "Pending changes") }
    var approveAll: String { text("approveAll", "Approve all") }
    var rejectAll: String { text("rejectAll", "Reject all") }
    var ownConfirmation: String { text("ownConfirmation", "Needs its own confirmation") }
    var groupIntro: String { text("intro", "Changes prepared together. Nothing runs until you approve.") }
    var groupMessage: String { text("message", "") }
    func sourceLabel(_ source: String) -> String { (group["sources"] as? [String: String])?[source] ?? source }
}

/// shared/config/confirmations.json (docs/features/confirmations.md). Bundled as Confirmations.json; checks load it from the repo by URL.
/// Holds the sentences the assistant asks, the status-line replies, the source labels and the card-command phrases.
struct ConfirmationRules: @unchecked Sendable {
    let config: [String: Any]
    init(_ config: [String: Any]) { self.config = config }
    init(url: URL) throws {
        guard let value = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any] else { throw NSError(domain: "OrbitConfirmations", code: 1, userInfo: [NSLocalizedDescriptionKey: "The confirmation settings are unreadable. Rebuild Orbit."]) }
        self.init(value)
    }
    /// Loaded once from the app bundle. Without the file prompts are empty and no card command matches. The checks, which have no bundle, set it from the repo's file before anything reads it.
    nonisolated(unsafe) static var shared: ConfirmationRules = {
        guard let url = Bundle.main.url(forResource: "Confirmations", withExtension: "json"), let rules = try? ConfirmationRules(url: url) else { return ConfirmationRules([:]) }
        return rules
    }()
    /// Card wording where only a tap used to work: the buttons stay, and a spoken or typed answer works too.
    static let voiceHint = "Say yes or no, or use the buttons."
    var sources: [String: String] { config["sources"] as? [String: String] ?? [:] }
    var prompts: [String: String] { config["prompts"] as? [String: String] ?? [:] }
    var replies: [String: String] { config["replies"] as? [String: String] ?? [:] }
    /// What the model is told with every pending review's approvalPrompt.
    var message: String { config["message"] as? String ?? "" }
    /// Card commands: command name to phrases (the description entry is not a phrase list).
    var phrases: [String: [String]] { (config["phrases"] as? [String: Any] ?? [:]).compactMapValues { $0 as? [String] } }
    func sourceLabel(_ source: String) -> String { sources[source] ?? ParallelRules.shared.sourceLabel(source) }
    /// The named prompt with {placeholders} filled. Values are flattened to one line and clipped (display text only), like the backend's `prompt`.
    func prompt(_ name: String, _ values: [String: String] = [:]) -> String {
        var text = prompts[name] ?? (name == "single" ? "{summary} Should I go ahead? Say yes or no." : "")
        for (key, value) in values { text = text.replacingOccurrences(of: "{\(key)}", with: String(value.split(whereSeparator: \.isWhitespace).joined(separator: " ").prefix(200))) }
        return text
    }
    /// A summary ready to precede a question: one line, ending with a full stop.
    static func sentence(_ text: String) -> String {
        let line = text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        guard let last = line.last else { return "" }
        return ".!?".contains(last) ? line : line + "."
    }
    /// The status line for a decision `hear` returned without deciding (clarify, typed_needed, expired), or nil.
    func reply(for decision: String?, text: String? = nil) -> String? {
        let key: String
        switch decision { case "clarify": key = "clarify"; case "typed_needed": key = "typedNeeded"; case "expired": key = "expired"; default: return nil }
        return (replies[key]).map { $0.replacingOccurrences(of: "{text}", with: text ?? "") }
    }
}
enum ToolClass: Sendable { case parallel, ordered }

/// Runs one model turn's tool calls (spec: parallel-tools §4.2); mirrors frontends/web/src/lib/tool-scheduler.ts.
/// Calls to `parallel` tools run concurrently, at most `clientCalls` at a time; every other call runs one after another, in
/// request order, alongside them. Everything stays on the main actor, so the concurrency is in the awaits (network), never in the stores' state.
/// The lanes are unstructured main-actor tasks awaited together (a TaskGroup of main-actor closures trips the Swift 6.2 region checker here).
@MainActor enum ToolScheduler {
    static func toolClass(_ name: String?, rules: ParallelRules = .shared) -> ToolClass { rules.tools[name ?? ""] == "parallel" ? .parallel : .ordered }

    /// `handle` runs the call at an index and returns its response; a throw becomes `fail`'s result. Results come back in request order.
    /// Returns nil when `alive` turns false before the batch finishes, so the caller drops every late result (sign-out, account switch, stopped session).
    static func run<R>(names: [String?], rules: ParallelRules = .shared, cap: Int? = nil, alive: @escaping @MainActor () -> Bool = { true },
                       handle: @escaping @MainActor (Int) async throws -> R, fail: @escaping @MainActor (Int, Error) -> R) async -> [R]? {
        let kinds = names.indices.map { toolClass(names[$0], rules: rules) }
        let batch = Batch<R>(count: names.count, ordered: names.indices.filter { kinds[$0] == .ordered }, concurrent: names.indices.filter { kinds[$0] == .parallel }, alive: alive, handle: handle, fail: fail)
        let workers = min(max(1, cap ?? rules.clientCalls), batch.concurrent.count)
        // Child tasks on the main actor: one ordered lane plus up to `cap` parallel workers. Cancelling the caller cancels them all.
        let lanes = [Task { @MainActor in await batch.orderedLane() }] + (0..<workers).map { _ in Task { @MainActor in await batch.worker() } }
        await withTaskCancellationHandler { for lane in lanes { await lane.value } } onCancel: { for lane in lanes { lane.cancel() } }
        guard !batch.stopped, alive() else { return nil }
        return batch.results.compactMap { $0 }
    }

    /// Tools that get more than `batchReads` parallel reads in one turn: the model's copy of each result is cut to the tool's batchChars (cards keep the full text).
    static func budgetedTools(names: [String?], rules: ParallelRules = .shared) -> Set<String> {
        var counts: [String: Int] = [:]
        for case let name? in names where toolClass(name, rules: rules) == .parallel { counts[name, default: 0] += 1 }
        return Set(counts.filter { $0.value > rules.batchReads }.keys)
    }

    /// A deep copy of `value` with every string longer than the tool's batchChars cut to that length plus "…". Other tools come back unchanged.
    static func trimForModel(_ name: String, _ value: Any, rules: ParallelRules = .shared) -> Any {
        guard let limit = rules.batchChars[name], limit > 0 else { return value }
        func visit(_ item: Any) -> Any {
            if let text = item as? String { return text.count > limit ? String(text.prefix(limit)) + "…" : text }
            if let list = item as? [Any] { return list.map(visit) }
            if let object = item as? [String: Any] { return object.mapValues(visit) }
            return item
        }
        return visit(value)
    }

    @MainActor private final class Batch<R> {
        var results: [R?]
        var stopped = false
        private var next = 0
        let ordered: [Int], concurrent: [Int]
        private let alive: @MainActor () -> Bool
        private let handle: @MainActor (Int) async throws -> R
        private let fail: @MainActor (Int, Error) -> R
        init(count: Int, ordered: [Int], concurrent: [Int], alive: @escaping @MainActor () -> Bool, handle: @escaping @MainActor (Int) async throws -> R, fail: @escaping @MainActor (Int, Error) -> R) {
            results = Array(repeating: nil, count: count); self.ordered = ordered; self.concurrent = concurrent; self.alive = alive; self.handle = handle; self.fail = fail
        }
        private func execute(_ index: Int) async {
            if stopped || Task.isCancelled || !alive() { stopped = true; return }
            do { results[index] = try await handle(index) } catch { results[index] = fail(index, error) }
        }
        func orderedLane() async { for index in ordered { await execute(index) } }
        func worker() async {
            while next < concurrent.count { let index = concurrent[next]; next += 1; await execute(index) }
        }
    }
}
/// Ending the conversation by voice (voice-first cards §21): the user's OWN final input transcription for a turn, or a typed
/// message, normalised, equals one of `voice.json` `endPhrases`. Model output and tool arguments are never matched.
enum EndPhrases {
    /// The phrases from the bundled shared/config/voice.json (empty when the bundle has no Voice.json, as in the check scripts).
    static var bundled: [String] {
        guard let url = Bundle.main.url(forResource: "Voice", withExtension: "json"), let data = try? Data(contentsOf: url),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return [] }
        return (object["endPhrases"] as? [String] ?? []).map(normalizeEndPhrase)
    }
}
/// Lowercase, trim, strip surrounding quotes and trailing . ! ?, collapse spaces.
func normalizeEndPhrase(_ text: String) -> String {
    let quotes = CharacterSet(charactersIn: "\"'\u{201C}\u{201D}\u{2018}\u{2019}")
    let trailing = CharacterSet(charactersIn: ".!?")
    let scalars = Array(text.lowercased().replacingOccurrences(of: "\u{2019}", with: "'").unicodeScalars)
    // Indices move instead of removing from the front of the array, so a long run of quotes stays linear.
    var lo = 0, hi = scalars.count
    func trim() { while lo < hi, CharacterSet.whitespacesAndNewlines.contains(scalars[lo]) { lo += 1 }; while lo < hi, CharacterSet.whitespacesAndNewlines.contains(scalars[hi - 1]) { hi -= 1 } }
    trim()
    var changed = true
    while changed {
        changed = false
        if lo < hi, quotes.contains(scalars[lo]) { lo += 1; changed = true }
        if lo < hi, quotes.contains(scalars[hi - 1]) || trailing.contains(scalars[hi - 1]) { hi -= 1; changed = true }
        trim()
    }
    var view = String.UnicodeScalarView(); view.append(contentsOf: scalars[lo..<hi])
    return String(view).split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
}
func isEndPhrase(_ text: String, phrases: [String] = EndPhrases.bundled) -> Bool {
    let normal = normalizeEndPhrase(text)
    return !normal.isEmpty && phrases.map(normalizeEndPhrase).contains(normal)
}
