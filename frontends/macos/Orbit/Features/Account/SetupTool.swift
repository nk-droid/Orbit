import FirebaseAILogic

extension SetupDefinition {
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: name, description: description, parameters: [
            "action": .enumeration(values: ["status", "services", "prepare", "next", "skip", "back", "dismiss", "restart"]),
            "step": .enumeration(values: steps.map(\.id)), "services": .array(items: .enumeration(values: services)),
        ], optionalParameters: ["step", "services"])
    }
}
