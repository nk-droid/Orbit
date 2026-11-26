import FirebaseAILogic
import Foundation
import FoundationModels
import SwiftUI

/// Prefer-on-device runner for short, one-shot, cloud-allowed tasks (spec: .kiro/specs/hybrid-inference).
/// The pinned firebase-ios-sdk 13.2.0 has no hybrid model, so Orbit tries Apple's on-device model itself and falls back
/// to the Firebase cloud model when the task and the user's setting allow it. No tools, no history, one request per call.
@MainActor enum HybridTask {
    struct Result { let value: Any; let source: String; let model: String }
    static let localModelName = "apple-foundation-models"

    /// True only when Apple's model is ready now (macOS 26 with Apple Intelligence on).
    static func localReady() -> Bool {
        if #available(macOS 26.0, iOS 26.0, *) { if case .available = SystemLanguageModel.default.availability { return true } }
        return false
    }

    /// `choices` feeds the on-device schema's enums (memory learning: "kinds" and "categories").
    static func run(_ name: String, prompt: String, instruction: String? = nil, cloudModel: String? = nil, schema: Schema? = nil, choices: [String: [String]] = [:],
                    validate: @escaping (Any) -> Bool = { _ in true }) async throws -> Result {
        let model = try HybridTaskModel.bundled()
        guard let task = model.task(name) else { throw HybridTaskModel.failure("Orbit doesn’t know this task.", code: HybridTaskModel.Code.unsupported.rawValue) }
        let fallback = HybridTaskModel.cloudFallbackAllowed()
        let configured = task["cloudModel"] as? String
        let cloud = configured == nil ? nil : (cloudModel ?? (configured == "job" ? nil : configured))
        let cloudAllowed = fallback && cloud != nil
        let text = instruction ?? task["instruction"] as? String ?? ""
        let tokens = task["maxOutputTokens"] as? Int ?? 256
        switch model.route(name, platform: Platform.name, localReady: localReady(), chars: prompt.count, fallback: fallback) {
        case "local":
            do {
                let answer = try await local(name, model.localInstruction(name, instruction: text), prompt: prompt, tokens: tokens, choices: choices)
                if let value = model.check(name, answer, validate: validate) { return Result(value: value, source: "on_device", model: localModelName) }
                guard task["retryInCloudOnInvalid"] as? Bool == true, cloudAllowed, let cloud else {
                    throw HybridTaskModel.failure("The model’s answer wasn’t usable. Nothing was changed.", code: HybridTaskModel.Code.invalidOutput.rawValue)
                }
                return try await inCloud(model, name, prompt: prompt, instruction: text, cloud: cloud, tokens: tokens, schema: schema, validate: validate)
            } catch let error as NSError where error.domain == "OrbitHybrid" { throw error }
            catch {
                // Like PREFER_ON_DEVICE: if Apple's model fails (busy, guardrail, context too long), use the cloud when allowed.
                guard cloudAllowed, let cloud else { throw HybridTaskModel.failure("This device’s model couldn’t finish this.", code: HybridTaskModel.Code.failed.rawValue) }
                return try await inCloud(model, name, prompt: prompt, instruction: text, cloud: cloud, tokens: tokens, schema: schema, validate: validate)
            }
        case "cloud":
            return try await inCloud(model, name, prompt: prompt, instruction: text, cloud: cloud ?? "", tokens: tokens, schema: schema, validate: validate)
        default:
            if !((task["platforms"] as? [String] ?? []).contains(Platform.name)) { throw HybridTaskModel.failure("This isn’t available on this \(Platform.deviceNoun).", code: HybridTaskModel.Code.unsupported.rawValue) }
            throw HybridTaskModel.failure(configured == nil ? "This needs Apple’s on-device model, and it isn’t ready on this \(Platform.deviceNoun)." : "This \(Platform.deviceNoun) can’t run it on the device, and using the cloud is turned off in Settings.", code: HybridTaskModel.Code.localUnavailable.rawValue)
        }
    }

    private static func local(_ name: String, _ instruction: String, prompt: String, tokens: Int, choices: [String: [String]]) async throws -> String {
        guard #available(macOS 26.0, iOS 26.0, *) else { throw HybridTaskModel.failure("Apple’s on-device model needs macOS 26 or iOS 26.", code: HybridTaskModel.Code.failed.rawValue) }
        // JSON tasks use guided generation, so Apple's model can only produce the expected shape.
        switch name {
        case "memory_learning": return try await HybridLocalSchema.respond(instruction: instruction, prompt: prompt, schema: HybridLocalSchema.memoryLearning(kinds: choices["kinds"] ?? [], categories: choices["categories"] ?? []), tokens: tokens)
        case "offline_reminder": return try await HybridLocalSchema.respond(instruction: instruction, prompt: prompt, schema: HybridLocalSchema.offlineReminder(), tokens: tokens)
        case "workflow_title": return try await HybridLocalSchema.respond(instruction: instruction, prompt: prompt, schema: HybridLocalSchema.workflowTitle(), tokens: tokens)
        default: break
        }
        // A fresh session per request, with no tools: nothing carries over between tasks.
        let session = LanguageModelSession(model: SystemLanguageModel.default, tools: [], instructions: instruction)
        return try await session.respond(to: prompt, options: GenerationOptions(maximumResponseTokens: tokens)).content
    }

    private static func inCloud(_ model: HybridTaskModel, _ name: String, prompt: String, instruction: String, cloud: String, tokens: Int, schema: Schema?, validate: @escaping (Any) -> Bool) async throws -> Result {
        try VoiceSession.configureFirebase()
        let generator = FirebaseAI.firebaseAI(backend: .googleAI(), useLimitedUseAppCheckTokens: true).generativeModel(modelName: cloud,
            generationConfig: GenerationConfig(maxOutputTokens: tokens, responseMIMEType: schema == nil ? nil : "application/json", responseSchema: schema),
            systemInstruction: ModelContent(role: "system", parts: [TextPart(instruction)]))
        let response = try await generator.generateContent(prompt)
        guard let value = model.check(name, response.text ?? "", validate: validate) else {
            throw HybridTaskModel.failure("The model’s answer wasn’t usable. Nothing was changed.", code: HybridTaskModel.Code.invalidOutput.rawValue)
        }
        return Result(value: value, source: "in_cloud", model: cloud)
    }
}

/// "On this device" or "In the cloud", shown with every hybrid result.
struct HybridSourceBadge: View {
    let source: String
    var body: some View {
        Text((try? HybridTaskModel.bundled())?.label(source) ?? source).font(OrbitTypography.body(11)).padding(.horizontal, 6).padding(.vertical, 2)
            .background(.primary.opacity(0.07), in: Capsule()).accessibilityLabel("Produced \(((try? HybridTaskModel.bundled())?.label(source) ?? source).lowercased())")
    }
}

/// Summarize on a mail thread or Chat messages card. Shown here only: never sent to the conversation, stored or synced.
struct HybridSummaryView: View {
    let text: String
    @StateObject private var state = HybridSummaryState()
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            offerSummarize
            if let summary = state.summary {
                Text(summary).font(OrbitTypography.body(12)).textSelection(.enabled)
                HStack(spacing: 6) { Text("Summary").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")); HybridSourceBadge(source: state.source); Text("may miss details").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
            } else if !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                Button { state.run(text) } label: { Image(systemName: state.busy ? "hourglass" : "sparkles") }.buttonStyle(OrbitHeaderButtonStyle()).accessibilityLabel("Summarize").help("Summarize").disabled(state.busy)
            }
            if !state.error.isEmpty { Text(state.error).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("alert")) }
        }
    }
}
extension HybridSummaryView {
    /// Offers "summarize" to a spoken or typed command while the Summarize button shows; it runs the button's own code.
    fileprivate var offerSummarize: some View {
        Color.clear.frame(height: 0).offersCardCommands(["summarize"], enabled: state.summary == nil && !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !state.busy) { _ in state.run(text) }
    }
}
@MainActor final class HybridSummaryState: ObservableObject {
    @Published var busy = false
    @Published var summary: String?
    @Published var source = ""
    @Published var error = ""
    func run(_ text: String) {
        busy = true; error = ""
        Task {
            defer { busy = false }
            do {
                let model = try HybridTaskModel.bundled()
                let result = try await HybridTask.run("card_summary", prompt: model.framed(text))
                summary = result.value as? String; source = result.source
            } catch { self.error = error.orbitMessage }
        }
    }
}

/// Shorter and Friendlier on a pending email or Chat review. The rewrite becomes a new review that still needs Send or Post.
struct HybridRewriteView: View {
    let row: [String: Any]
    @ObservedObject var store: WorkspaceStore
    @StateObject private var state = HybridRewriteState()
    var body: some View {
        if let target = GoogleModel.rewriteTarget(row), row["status"] as? String == "pending" {
            VStack(alignment: .leading, spacing: 4) {
                Color.clear.frame(height: 0).offersCardCommands(["shorter", "friendlier"], enabled: state.busy.isEmpty && !store.busy) { command in state.rewrite(command, text: target.text, row: row, store: store) }
                Menu(state.busy.isEmpty ? "Rewrite" : "Rewriting…") {
                    Button("Shorter") { state.rewrite("shorter", text: target.text, row: row, store: store) }
                    Button("Friendlier") { state.rewrite("friendlier", text: target.text, row: row, store: store) }
                }.controlSize(.small).fixedSize().disabled(!state.busy.isEmpty || store.busy)
                .voiceControl("Shorter", enabled: state.busy.isEmpty && !store.busy) { state.rewrite("shorter", text: target.text, row: row, store: store) }
                .voiceControl("Friendlier", enabled: state.busy.isEmpty && !store.busy) { state.rewrite("friendlier", text: target.text, row: row, store: store) }
                Text("Rewriting makes a new draft for you to review. Nothing is sent until you approve it.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
                if !state.error.isEmpty { Text(state.error).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            }
        }
    }
}
@MainActor final class HybridRewriteState: ObservableObject {
    @Published var busy = ""
    @Published var error = ""
    func rewrite(_ style: String, text: String, row: [String: Any], store: WorkspaceStore) {
        busy = style; error = ""
        Task {
            defer { busy = "" }
            do {
                let model = try HybridTaskModel.bundled()
                let task = model.task("draft_rewrite") ?? [:]
                let instruction = "\((task["styles"] as? [String: String])?[style] ?? "") \(task["instruction"] as? String ?? "")"
                let result = try await HybridTask.run("draft_rewrite", prompt: model.framed(text), instruction: instruction)
                guard let rewritten = result.value as? String else { return }
                try await store.rewrite(row, text: rewritten)
            } catch { self.error = error.orbitMessage }
        }
    }
}

/// The per-Mac "Use the cloud when this device can't run it" setting. On unless turned off.
@MainActor final class HybridSettingState: ObservableObject {
    @Published var allowed = HybridTaskModel.cloudFallbackAllowed() { didSet { UserDefaults.standard.set(allowed, forKey: HybridTaskModel.fallbackKey) } }
}

/// A suggested name and description for a saved-workflow draft, from its step metadata. The user edits before applying.
struct WorkflowNameSuggestionView: View {
    let steps: [String]
    let busy: Bool
    let apply: (String, String) -> Void
    @StateObject private var state = WorkflowNameState()
    var body: some View {
        if !steps.isEmpty {
            VStack(alignment: .leading, spacing: 6) {
                if state.suggested {
                    TextField("Name", text: $state.name)
                    TextField("Description", text: $state.description)
                    HStack(spacing: 6) { Text("Suggested").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")); HybridSourceBadge(source: state.source); Text("Edit before using it.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")) }
                    HStack { OrbitButton("Use this name") { apply(String(state.name.prefix(40)), String(state.description.prefix(140))) }.disabled(busy || state.name.trimmingCharacters(in: .whitespaces).isEmpty); OrbitButton("Dismiss") { state.suggested = false } }.controlSize(.small)
                } else {
                    OrbitButton(state.busy ? "Suggesting…" : "Suggest a name") { state.run(steps) }.controlSize(.small).disabled(state.busy)
                }
                if !state.error.isEmpty { Text(state.error).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            }
        }
    }
}
@MainActor final class WorkflowNameState: ObservableObject {
    @Published var busy = false
    @Published var suggested = false
    @Published var name = ""
    @Published var description = ""
    @Published var source = ""
    @Published var error = ""
    func run(_ steps: [String]) {
        busy = true; error = ""
        Task {
            defer { busy = false }
            do {
                let model = try HybridTaskModel.bundled()
                let schema = Schema.object(properties: ["name": .string(), "description": .string()])
                let result = try await HybridTask.run("workflow_title", prompt: model.framed(steps.enumerated().map { "\($0.offset + 1). \($0.element)" }.joined(separator: "\n")), schema: schema,
                    validate: { (($0 as? [String: Any])?["name"] as? String)?.isEmpty == false })
                let value = result.value as? [String: Any] ?? [:]
                name = String((value["name"] as? String ?? "").prefix(40)); description = String((value["description"] as? String ?? "").prefix(140)); source = result.source; suggested = true
            } catch { self.error = error.orbitMessage }
        }
    }
}
