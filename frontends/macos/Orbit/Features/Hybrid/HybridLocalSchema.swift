import Foundation
import FoundationModels

/// Guided-generation schemas for Apple's on-device model, built without the @Generable macro (not available in the
/// command-line build). Apple's model constrains its output to these, so JSON tasks get valid JSON instead of free text.
@available(macOS 26.0, iOS 26.0, *)
enum HybridLocalSchema {
    private static func string(_ name: String, _ description: String? = nil, optional: Bool = false) -> DynamicGenerationSchema.Property {
        .init(name: name, description: description, schema: DynamicGenerationSchema(type: String.self), isOptional: optional)
    }
    private static func choice(_ name: String, _ values: [String], _ description: String? = nil, optional: Bool = false) -> DynamicGenerationSchema.Property {
        .init(name: name, description: description, schema: DynamicGenerationSchema(name: "\(name)Choice", anyOf: values), isOptional: optional)
    }
    static func memoryLearning(kinds: [String], categories: [String]) throws -> GenerationSchema {
        let operation = DynamicGenerationSchema(name: "Operation", properties: [
            choice("op", ["add", "update"]), string("text", "The fact, a short sentence in the user's voice"),
            choice("kind", kinds.isEmpty ? ["fact"] : kinds, optional: true), choice("category", categories.isEmpty ? ["fact"] : categories),
            string("evidence", "The user's exact words that support the fact"), string("id", "The remembered fact's id, for update only", optional: true)])
        let root = DynamicGenerationSchema(name: "Learned", properties: [.init(name: "operations", schema: DynamicGenerationSchema(arrayOf: operation, maximumElements: 5))])
        return try GenerationSchema(root: root, dependencies: [])
    }
    static func offlineReminder() throws -> GenerationSchema {
        let root = DynamicGenerationSchema(name: "Reminder", properties: [
            .init(name: "isReminder", schema: DynamicGenerationSchema(type: Bool.self)), string("title", "What to be reminded of", optional: true),
            .init(name: "delayMinutes", description: "For relative times like 'in 20 minutes'", schema: DynamicGenerationSchema(type: Double.self), isOptional: true),
            string("dueLocal", "YYYY-MM-DDTHH:MM in the user's local time", optional: true)])
        return try GenerationSchema(root: root, dependencies: [])
    }
    static func workflowTitle() throws -> GenerationSchema {
        try GenerationSchema(root: DynamicGenerationSchema(name: "WorkflowName", properties: [string("name", "At most 40 characters"), string("description", "One sentence")]), dependencies: [])
    }
    /// Runs one guided request in a fresh session with no tools, and returns the output as JSON text.
    @MainActor static func respond(instruction: String, prompt: String, schema: GenerationSchema, tokens: Int) async throws -> String {
        let session = LanguageModelSession(model: SystemLanguageModel.default, tools: [], instructions: instruction)
        return try await session.respond(to: prompt, schema: schema, options: GenerationOptions(maximumResponseTokens: tokens)).content.jsonString
    }
}
