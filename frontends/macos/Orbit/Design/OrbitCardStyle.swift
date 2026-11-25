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
        // iPhone cards stack over each other, so their glass is near-opaque (Android: CARD_GLASS_ALPHA = 0.95).
        else if Platform.isPhone { shape.fill(OrbitGlassDesign.color("surface").opacity(0.95)) }
        else if #available(macOS 26.0, iOS 26.0, *) {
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
            .fixedSize(horizontal: true, vertical: false)  // labels never truncate; OrbitFlow wraps rows instead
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
            if #available(macOS 26.0, iOS 26.0, *) { shape.fill(.white.opacity(hovering.on ? 0.1 : 0.05)).glassEffect(.regular.interactive(), in: shape) }
            else { shape.fill(.white.opacity(hovering.on ? 0.11 : 0.06)) }
        }
    }
}
extension View {
    /// The system checkbox on the Mac; Orbit's own checkbox on iOS, which has no `.checkbox` toggle style.
    @ViewBuilder func platformCheckbox() -> some View {
        #if os(macOS)
        toggleStyle(.checkbox)
        #else
        toggleStyle(OrbitCheckboxStyle())
        #endif
    }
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
            configuration.label.font(.system(size: 11, weight: .medium)).frame(width: Platform.headerControlSize, height: Platform.headerControlSize)
                .foregroundStyle(hovering.on ? Color.orbitInk : Color.orbitMuted)
                .background(Circle().fill(.white.opacity(configuration.isPressed ? 0.14 : hovering.on ? 0.08 : 0)))
                .contentShape(Circle()).onHover { hovering.on = $0 }.animation(.easeOut(duration: 0.12), value: hovering.on)
        }
    }
}
/// An inline text link (accent colour, underline on hover or press). `.buttonStyle(.link)` doesn't exist on iOS.
struct OrbitLinkButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View { LinkBody(configuration: configuration) }
    private struct LinkBody: View {
        let configuration: ButtonStyleConfiguration
        @StateObject private var hovering = OrbitHover()
        var body: some View {
            configuration.label.foregroundStyle(Color.orbitAccent).underline(configuration.isPressed || hovering.on)
                .opacity(configuration.isPressed ? 0.7 : 1).onHover { hovering.on = $0 }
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
// MARK: - Layout
/// A row of actions that wraps onto the next line instead of truncating labels ("Allow clicks on this…").
struct OrbitFlow: Layout {
    var spacing: CGFloat = 8
    var lineSpacing: CGFloat = 8
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let rows = arrange(width: proposal.width ?? .infinity, subviews: subviews)
        let width = rows.map { $0.width }.max() ?? 0, height = rows.map(\.height).reduce(0, +) + lineSpacing * CGFloat(max(rows.count - 1, 0))
        return CGSize(width: proposal.width.map { min($0, width) } ?? width, height: height)
    }
    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var y = bounds.minY
        for row in arrange(width: bounds.width, subviews: subviews) {
            var x = bounds.minX
            for index in row.items {
                let size = Self.measure(subviews[index], width: bounds.width)
                subviews[index].place(at: CGPoint(x: x, y: y + (row.height - size.height) / 2), proposal: ProposedViewSize(size))
                x += size.width + spacing
            }
            y += row.height + lineSpacing
        }
    }
    /// An item's one-line size, but never wider than the row: a longer label wraps inside its own line instead of
    /// pushing the whole card past the screen (long Maps source titles on a phone).
    private static func measure(_ view: LayoutSubview, width: CGFloat) -> CGSize {
        let ideal = view.sizeThatFits(.unspecified)
        guard width.isFinite, ideal.width > width else { return ideal }
        return view.sizeThatFits(ProposedViewSize(width: width, height: nil))
    }
    private struct Row { var items: [Int] = []; var width: CGFloat = 0; var height: CGFloat = 0 }
    private func arrange(width: CGFloat, subviews: Subviews) -> [Row] {
        var rows: [Row] = [Row()]
        for index in subviews.indices {
            let size = Self.measure(subviews[index], width: width)
            if size.width == 0 && size.height == 0 { continue }  // spacers and empty views take no room
            let extra = rows[rows.count - 1].items.isEmpty ? size.width : rows[rows.count - 1].width + spacing + size.width
            if extra > width && !rows[rows.count - 1].items.isEmpty { rows.append(Row()) }
            var row = rows[rows.count - 1]
            row.width = row.items.isEmpty ? size.width : row.width + spacing + size.width
            row.height = max(row.height, size.height); row.items.append(index)
            rows[rows.count - 1] = row
        }
        return rows.filter { !$0.items.isEmpty }
    }
}
/// Card bodies scroll without a visible scroll bar; content fades out at the edges instead of being cut hard.
/// Offscreen renders (`--check-stage`) can't draw scroll views; this flag draws the content directly.
@MainActor enum OrbitRender { static var flat = false }
struct OrbitCardScroll<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        if OrbitRender.flat { content } else { scroller }
    }
    private var scroller: some View {
        ScrollView { content }
            .scrollIndicators(.never)
            .mask(LinearGradient(stops: [.init(color: .clear, location: 0), .init(color: .black, location: 0.035), .init(color: .black, location: 0.94), .init(color: .clear, location: 1)], startPoint: .top, endPoint: .bottom))
    }
}
/// One result in a list card: title, a quieter detail line, and a trailing action, highlighted on hover.
struct OrbitListRow<Trailing: View>: View {
    var title: String
    var detail: String = ""
    /// When set, the whole row is the button (voice-first cards: no separate "Open ↗" button on the row).
    var open: (() -> Void)? = nil
    @ViewBuilder var trailing: Trailing
    @StateObject private var hovering = OrbitHover()
    var body: some View {
        if let open { Button(action: open) { row }.buttonStyle(.plain).accessibilityLabel("Open \(title)") } else { row }
    }
    private var row: some View {
        HStack(alignment: .center, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(OrbitTypography.body(13).weight(.medium)).foregroundStyle(OrbitGlassDesign.color("ink")).lineLimit(2)
                if !detail.isEmpty { Text(detail).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted")).lineLimit(2) }
            }
            Spacer(minLength: 8)
            trailing
        }
        .padding(.horizontal, 12).padding(.vertical, 9)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(.white.opacity(hovering.on ? 0.06 : 0.025)))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(.white.opacity(hovering.on ? 0.1 : 0.05), lineWidth: 1))
        .onHover { hovering.on = $0 }.animation(.easeOut(duration: 0.12), value: hovering.on)
    }
}
extension OrbitListRow where Trailing == EmptyView {
    init(title: String, detail: String = "", open: (() -> Void)?) { self.title = title; self.detail = detail; self.open = open; self.trailing = EmptyView() }
}
// MARK: - Panels (Settings, Conversation, About Google)
/// A sheet drawn as an Orbit glass card: the same shell, header and controls as the cards on the stage.
struct OrbitPanel<Content: View>: View {
    var title: String
    var eyebrow: String = "ORBIT"
    var closeLabel: String = "Done"
    var close: () -> Void
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .center, spacing: 12) {
                VStack(alignment: .leading, spacing: 3) {
                    Text(eyebrow.uppercased()).font(OrbitTypography.mono(8.5)).tracking(1.2).foregroundStyle(OrbitGlassDesign.color("muted"))
                    Text(title).font(OrbitTypography.title(17)).foregroundStyle(OrbitGlassDesign.color("ink"))
                }
                Spacer()
                Button(closeLabel, action: close).keyboardShortcut(.cancelAction)
            }.padding(.horizontal, 22).padding(.vertical, 16)
            .overlay(alignment: .bottom) { LinearGradient(colors: [.white.opacity(0.02), .white.opacity(0.1), .white.opacity(0.02)], startPoint: .leading, endPoint: .trailing).frame(height: 1) }
            content
        }
        .font(OrbitTypography.body(13)).foregroundStyle(OrbitGlassDesign.color("ink"))
        .toggleStyle(OrbitSwitchStyle()).orbitCardControls()
        .modifier(OrbitCardShell(tone: OrbitGlassDesign.color("accent")))
        .padding(1)
        .presentationBackground(.clear)
    }
}
/// A titled group of settings: a small label above an inset whose rows are split by hairlines.
struct OrbitSettingsSection<Content: View>: View {
    var title: String
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title.uppercased()).font(OrbitTypography.mono(9)).tracking(1.2).foregroundStyle(OrbitGlassDesign.color("muted")).padding(.leading, 4)
            VStack(alignment: .leading, spacing: 12) { content }.orbitInset()
        }
    }
}
/// A label with its value on the right, for read-only settings.
struct OrbitValueRow: View {
    var label: String
    var value: String
    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(label).foregroundStyle(OrbitGlassDesign.color("ink"))
            Spacer(minLength: 8)
            Text(value).foregroundStyle(OrbitGlassDesign.color("muted")).multilineTextAlignment(.trailing).textSelection(.enabled)
        }
    }
}
/// A settings switch: the label on the left, an accent capsule switch on the right.
struct OrbitSwitchStyle: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View { SwitchRow(configuration: configuration) }
    private struct SwitchRow: View {
        let configuration: ToggleStyleConfiguration
        @Environment(\.isEnabled) private var enabled
        var body: some View {
            Button { configuration.isOn.toggle() } label: {
                HStack(alignment: .center, spacing: 12) {
                    configuration.label.font(OrbitTypography.body(13)).foregroundStyle(OrbitGlassDesign.color("ink")).multilineTextAlignment(.leading)
                    Spacer(minLength: 8)
                    ZStack(alignment: configuration.isOn ? .trailing : .leading) {
                        Capsule(style: .continuous).fill(configuration.isOn ? AnyShapeStyle(LinearGradient(colors: [OrbitGlassDesign.color("accent"), OrbitGlassDesign.color("accent").opacity(0.75)], startPoint: .top, endPoint: .bottom)) : AnyShapeStyle(Color.white.opacity(0.1)))
                        Capsule(style: .continuous).strokeBorder(.white.opacity(configuration.isOn ? 0.3 : 0.16), lineWidth: 1)
                        Circle().fill(configuration.isOn ? OrbitGlassDesign.color("canvas") : Color.white.opacity(0.85)).padding(3).shadow(color: .black.opacity(0.3), radius: 2, y: 1)
                    }.frame(width: 36, height: 21).shadow(color: configuration.isOn ? OrbitGlassDesign.color("accent").opacity(0.35) : .clear, radius: 6)
                }.contentShape(Rectangle())
            }.buttonStyle(.plain).opacity(enabled ? 1 : 0.42)
                .animation(.spring(response: 0.25, dampingFraction: 0.8), value: configuration.isOn)
                .accessibilityRepresentation { Toggle(isOn: configuration.$isOn) { configuration.label } }
        }
    }
}
