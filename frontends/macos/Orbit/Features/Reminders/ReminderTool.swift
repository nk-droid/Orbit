import Foundation
import FirebaseAILogic

struct ReminderTool: Decodable {
    let name: String; let description: String; let instruction: String
    static func load() throws -> ReminderTool {
        guard let url = Bundle.main.url(forResource: "ReminderTool", withExtension: "json") else { throw VoiceSession.SetupError.message("Reminder tools are missing. Rebuild Orbit using scripts/run-macos.sh.") }
        return try JSONDecoder().decode(ReminderTool.self, from: Data(contentsOf: url))
    }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: name, description: description, parameters: [
            "action": .enumeration(values: ["clock", "create", "list", "edit", "complete", "cancel", "snooze", "reopen"]),
            "id": .string(), "revision": .integer(), "title": .string(), "dueLocal": .string(), "utcOffset": .string(), "delayMinutes": .double(),
            "includeHistory": .boolean(), "offset": .integer(),
        ], optionalParameters: ["id", "revision", "title", "dueLocal", "utcOffset", "delayMinutes", "includeHistory", "offset"])
    }
}
