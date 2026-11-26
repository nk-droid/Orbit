import SwiftUI
/// Makes a card or settings control usable by saying or typing its name (docs/features/confirmations.md "Buttons and settings by voice or
/// typing"). A control registers in `VoiceControlRegistry` while it is on screen and enabled, and withdraws when it goes away, so a command
/// runs only when exactly one visible control has that name, through the same code as the tap.
/// Never registered: password fields (they aren't buttons or toggles), the card-only browser grant (a plain `Button`), and any label in
/// settings.json `controls.excluded` (Approve, Reject, Send, … are answered with yes or no, and the matcher skips them).
@MainActor final class VoiceControlToken: ObservableObject { let id = UUID().uuidString }
private struct VoiceControlModifier: ViewModifier {
    let label: String
    let toggle: Binding<Bool>?
    let enabled: Bool
    let destructive: Bool
    let action: () -> Void
    @StateObject private var token = VoiceControlToken()
    @Environment(\.isEnabled) private var environmentEnabled
    func body(content: Content) -> some View {
        content.onAppear { sync() }.onChange(of: enabled) { sync() }.onChange(of: environmentEnabled) { sync() }.onChange(of: label) { sync() }
            .onDisappear { VoiceControlRegistry.shared.withdraw(owner: token.id) }
    }
    private func sync() {
        let registry = VoiceControlRegistry.shared
        guard enabled, environmentEnabled, !ControlText.name(label).isEmpty else { registry.set(owner: token.id, []); return }
        let control = VoiceControl(id: token.id, label: label, kind: toggle == nil ? .button : .toggle, destructive: destructive)
        let toggle = toggle, action = action
        registry.set(owner: token.id, [VoiceControlRegistry.Entry(control: control, run: { command in
            if let toggle { if case .toggle(let on) = command, toggle.wrappedValue != on { toggle.wrappedValue = on } } else { action() }
        })])
    }
}
extension View {
    /// Voice and typing can press this control by its label while it is shown and enabled.
    func voiceControl(_ label: String, enabled: Bool = true, destructive: Bool = false, action: @escaping () -> Void) -> some View {
        modifier(VoiceControlModifier(label: label, toggle: nil, enabled: enabled, destructive: destructive, action: action))
    }
    /// Voice and typing can turn this switch on or off by its label ("turn off X", "enable X", "turn X on").
    func voiceToggle(_ label: String, isOn: Binding<Bool>, enabled: Bool = true) -> some View {
        modifier(VoiceControlModifier(label: label, toggle: isOn, enabled: enabled, destructive: false, action: {}))
    }
}
/// A text button that is also a voice control: `OrbitButton("Snooze") { … }` is `Button("Snooze") { … }` plus `.voiceControl("Snooze")` with the
/// same action. `voice: false` keeps a button card-only.
struct OrbitButton: View {
    let title: String
    var role: ButtonRole?
    var voice = true
    let action: () -> Void
    init(_ title: String, role: ButtonRole? = nil, voice: Bool = true, action: @escaping () -> Void) { self.title = title; self.role = role; self.voice = voice; self.action = action }
    var body: some View {
        Button(title, role: role, action: action).voiceControl(title, enabled: voice, destructive: role == .destructive, action: action)
    }
}
/// A labelled switch that is also a voice control ("turn off Learn from conversations", "enable X", "turn X on").
struct OrbitToggle: View {
    let title: String
    @Binding var isOn: Bool
    init(_ title: String, isOn: Binding<Bool>) { self.title = title; self._isOn = isOn }
    var body: some View { Toggle(title, isOn: $isOn).voiceToggle(title, isOn: $isOn) }
}
