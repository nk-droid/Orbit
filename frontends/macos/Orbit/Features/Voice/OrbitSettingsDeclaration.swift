import FirebaseAILogic
/// The model's declaration of `orbit_settings`: operation (list, open, prepare) required; setting, value and panel optional. Same fields as
/// web `firebase.ts` and Android `VoiceViewModel.kt`; the model can't approve anything.
extension SettingsConfig {
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: name, description: description, parameters: [
            "operation": .enumeration(values: operations), "setting": .string(), "value": .enumeration(values: ["on", "off"]), "panel": .enumeration(values: panels),
        ], optionalParameters: ["setting", "value", "panel"])
    }
}
