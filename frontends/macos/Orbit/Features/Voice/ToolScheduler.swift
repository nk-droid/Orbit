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
