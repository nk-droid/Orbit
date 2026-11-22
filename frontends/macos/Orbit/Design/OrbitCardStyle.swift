import SwiftUI

/// Card design system (glass.json tokens): a Liquid Glass shell on macOS 26+ with a material fallback, and one set of
/// controls (buttons, checkboxes, fields, inset sections, badges) so every card looks the same. TaskCardsView applies the
/// control styles to the whole card body, so feature views only pick a role (`.orbitPrimary`) when an action is the main one.
enum OrbitCardMetrics {
    static let radius: CGFloat = 18
    static let insetRadius: CGFloat = 12
    static let controlRadius: CGFloat = 9
}
private extension Color {
    static var orbitInk: Color { OrbitGlassDesign.color("ink") }
    static var orbitMuted: Color { OrbitGlassDesign.color("muted") }
    static var orbitAccent: Color { OrbitGlassDesign.color("accent") }
    static var orbitCanvas: Color { OrbitGlassDesign.color("canvas") }
}
/// The card's glass: translucent, lit from the top edge, tinted by the card's state colour.
struct OrbitCardShell: ViewModifier {
    var tone: Color
    var lifted = false
    @Environment(\.accessibilityReduceTransparency) private var reduced
    @Environment(\.colorSchemeContrast) private var contrast
    private var shape: RoundedRectangle { RoundedRectangle(cornerRadius: OrbitCardMetrics.radius, style: .continuous) }
    func body(content: Content) -> some View {
        content
            .background { backing }
            .clipShape(shape)
            .overlay(shape.strokeBorder(LinearGradient(colors: [.white.opacity(contrast == .increased ? 0.5 : 0.2), .white.opacity(0.05), tone.opacity(0.28)], startPoint: .topLeading, endPoint: .bottomTrailing), lineWidth: 1).allowsHitTesting(false))
            .overlay(alignment: .top) {  // a thin specular line along the top edge, coloured by state
                LinearGradient(colors: [.clear, tone.opacity(0.55), .clear], startPoint: .leading, endPoint: .trailing).frame(height: 1).padding(.horizontal, 28).allowsHitTesting(false)
            }
            .shadow(color: .black.opacity(lifted ? 0.5 : 0.34), radius: lifted ? 34 : 26, y: lifted ? 22 : 14)
    }
    @ViewBuilder private var backing: some View {
        if reduced || contrast == .increased { shape.fill(OrbitGlassDesign.color("surface")) }
        else if #available(macOS 26.0, *) {
            shape.fill(Color.orbitCanvas.opacity(0.38)).glassEffect(.regular.tint(tone.opacity(0.05)), in: shape)
                .overlay(shape.fill(LinearGradient(colors: [.white.opacity(0.06), .clear, tone.opacity(0.04)], startPoint: .top, endPoint: .bottom)))
        } else {
            shape.fill(.ultraThinMaterial)
                .overlay(shape.fill(LinearGradient(colors: [Color(red: 0.07, green: 0.11, blue: 0.16).opacity(0.62), Color.orbitCanvas.opacity(0.7)], startPoint: .topLeading, endPoint: .bottomTrailing)))
                .overlay(shape.fill(LinearGradient(colors: [.white.opacity(0.07), .clear], startPoint: .top, endPoint: .center)))
        }
    }
}
/// Hover state for controls (`@State` isn't available in the command-line build, so it's a tiny observable object).
@MainActor final class OrbitHover: ObservableObject { @Published var on = false }
// MARK: - Buttons
enum OrbitButtonKind { case secondary, primary, destructive, quiet }
struct OrbitButtonStyle: ButtonStyle {
    var kind: OrbitButtonKind = .secondary
    init(_ kind: OrbitButtonKind = .secondary) { self.kind = kind }
    func makeBody(configuration: Configuration) -> some View { OrbitButtonBody(configuration: configuration, kind: kind) }
}
private struct OrbitButtonBody: View {
    let configuration: ButtonStyleConfiguration
    let kind: OrbitButtonKind
    @Environment(\.isEnabled) private var enabled
    @Environment(\.controlSize) private var size
    @StateObject private var hovering = OrbitHover()
    private var compact: Bool { size == .small || size == .mini }
    private var large: Bool { size == .large || size == .extraLarge }
    var body: some View {
        let shape = Capsule(style: .continuous)
        configuration.label
            .font(OrbitTypography.body(compact ? 12 : large ? 14 : 13).weight(kind == .primary ? .semibold : .medium))
            .lineLimit(1)
            .padding(.horizontal, compact ? 12 : large ? 20 : 15).padding(.vertical, compact ? 5 : large ? 10 : 7)
            .foregroundStyle(foreground)
            .background { fill(shape) }
            .overlay(shape.strokeBorder(stroke, lineWidth: 1))
            .contentShape(shape)
            .scaleEffect(configuration.isPressed ? 0.97 : 1)
            .opacity(enabled ? 1 : 0.42)
            .animation(.easeOut(duration: 0.12), value: configuration.isPressed)
            .animation(.easeOut(duration: 0.15), value: hovering.on)
            .onHover { hovering.on = enabled && $0 }
    }
    private var foreground: Color {
        switch kind {
        case .primary: return Color.orbitCanvas
        case .destructive: return OrbitGlassDesign.color("alert")
        case .quiet: return hovering.on ? .orbitInk : .orbitMuted
        case .secondary: return .orbitInk
        }
    }
    private var stroke: Color {
        switch kind {
        case .primary: return .white.opacity(0.35)
        case .destructive: return OrbitGlassDesign.color("alert").opacity(0.4)
        case .quiet: return .clear
        case .secondary: return .white.opacity(hovering.on ? 0.22 : 0.12)
        }
    }
    @ViewBuilder private func fill(_ shape: Capsule) -> some View {
        switch kind {
        case .primary:
            shape.fill(LinearGradient(colors: [Color.orbitAccent, Color.orbitAccent.opacity(0.78)], startPoint: .top, endPoint: .bottom))
                .brightness(hovering.on ? 0.06 : 0).shadow(color: Color.orbitAccent.opacity(hovering.on ? 0.45 : 0.25), radius: hovering.on ? 12 : 8, y: 2)
        case .destructive: shape.fill(OrbitGlassDesign.color("alert").opacity(hovering.on ? 0.2 : 0.12))
        case .quiet: shape.fill(.white.opacity(hovering.on ? 0.06 : 0))
        case .secondary:
            if #available(macOS 26.0, *) { shape.fill(.white.opacity(hovering.on ? 0.1 : 0.05)).glassEffect(.regular.interactive(), in: shape) }
            else { shape.fill(.white.opacity(hovering.on ? 0.11 : 0.06)) }
        }
    }
}
extension View {
    /// The card's main action (Approve, Connect, Run, Save).
    func orbitPrimary() -> some View { buttonStyle(OrbitButtonStyle(.primary)) }
    func orbitDestructive() -> some View { buttonStyle(OrbitButtonStyle(.destructive)) }
    func orbitQuiet() -> some View { buttonStyle(OrbitButtonStyle(.quiet)) }
}
/// Round window-style controls in a card header (maximize, minimize, close).
struct OrbitHeaderButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View { HeaderButton(configuration: configuration) }
    private struct HeaderButton: View {
        let configuration: ButtonStyleConfiguration
        @StateObject private var hovering = OrbitHover()
        var body: some View {
            configuration.label.font(.system(size: 11, weight: .medium)).frame(width: 26, height: 26)
                .foregroundStyle(hovering.on ? Color.orbitInk : Color.orbitMuted)
                .background(Circle().fill(.white.opacity(configuration.isPressed ? 0.14 : hovering.on ? 0.08 : 0)))
                .contentShape(Circle()).onHover { hovering.on = $0 }.animation(.easeOut(duration: 0.12), value: hovering.on)
        }
    }
}
// MARK: - Checkboxes and fields
struct OrbitCheckboxStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View { Box(configuration: configuration) }
    private struct Box: View {
        let configuration: ToggleStyleConfiguration
        @Environment(\.isEnabled) private var enabled
        var body: some View {
            Button { configuration.isOn.toggle() } label: {
                HStack(alignment: .center, spacing: 10) {
                    ZStack {
                        RoundedRectangle(cornerRadius: 5, style: .continuous).fill(configuration.isOn ? Color.orbitAccent : .white.opacity(0.05))
                        RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(configuration.isOn ? .white.opacity(0.3) : .white.opacity(0.22), lineWidth: 1)
                        if configuration.isOn { Image(systemName: "checkmark").font(.system(size: 9, weight: .bold)).foregroundStyle(Color.orbitCanvas) }
                    }.frame(width: 16, height: 16).shadow(color: configuration.isOn ? Color.orbitAccent.opacity(0.35) : .clear, radius: 6)
                    configuration.label.font(OrbitTypography.body(13)).foregroundStyle(Color.orbitInk)
                }.contentShape(Rectangle())
            }.buttonStyle(.plain).opacity(enabled ? 1 : 0.42)
                .animation(.easeOut(duration: 0.12), value: configuration.isOn)
                .accessibilityRepresentation { Toggle(isOn: configuration.$isOn) { configuration.label } }
        }
    }
}
struct OrbitFieldStyle: TextFieldStyle {
    func _body(configuration: TextField<Self._Label>) -> some View {
        configuration.textFieldStyle(.plain).font(OrbitTypography.body(13)).foregroundStyle(Color.orbitInk)
            .padding(.horizontal, 11).padding(.vertical, 7)
            .background(RoundedRectangle(cornerRadius: OrbitCardMetrics.controlRadius, style: .continuous).fill(.black.opacity(0.28)))
            .overlay(RoundedRectangle(cornerRadius: OrbitCardMetrics.controlRadius, style: .continuous).strokeBorder(.white.opacity(0.12), lineWidth: 1))
    }
}
// MARK: - Sections and badges
/// A grouped inset inside a card (one account, one notice, one change), like a macOS Settings group.
struct OrbitInset: ViewModifier {
    var tone: Color? = nil
    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: OrbitCardMetrics.insetRadius, style: .continuous)
        content.padding(14).frame(maxWidth: .infinity, alignment: .leading)
            .background(shape.fill((tone ?? .white).opacity(tone == nil ? 0.04 : 0.08)))
            .overlay(shape.strokeBorder((tone ?? .white).opacity(tone == nil ? 0.08 : 0.25), lineWidth: 1))
    }
}
extension View {
    func orbitInset(tone: Color? = nil) -> some View { modifier(OrbitInset(tone: tone)) }
    /// Every button in the app uses the card button style (applied at the window root and on sheets).
    func orbitButtons() -> some View { buttonStyle(OrbitButtonStyle()) }
    /// Every control in a card body uses the card design system.
    func orbitCardControls() -> some View {
        buttonStyle(OrbitButtonStyle()).toggleStyle(OrbitCheckboxStyle()).textFieldStyle(OrbitFieldStyle()).tint(Color.orbitAccent)
    }
}
struct OrbitBadge: View {
    var text: String
    var tone: Color = OrbitGlassDesign.color("accent")
    var body: some View {
        Text(text.uppercased()).font(OrbitTypography.mono(8.5)).tracking(0.8).foregroundStyle(tone)
            .padding(.horizontal, 7).padding(.vertical, 3)
            .background(Capsule(style: .continuous).fill(tone.opacity(0.12)))
            .overlay(Capsule(style: .continuous).strokeBorder(tone.opacity(0.3), lineWidth: 1))
    }
}
/// Small secondary text used for hints and notes in cards.
struct OrbitHint: View {
    var text: String
    var body: some View { Text(text).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")).fixedSize(horizontal: false, vertical: true) }
}
