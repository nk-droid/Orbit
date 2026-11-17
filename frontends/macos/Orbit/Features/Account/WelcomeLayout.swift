import SwiftUI

struct WelcomeLayout<Actions: View, Content: View>: View {
    let phase: String
    let caption: String?
    let actionLabel: String
    let orbitEnabled: Bool
    let onOrbit: () -> Void
    let actions: Actions
    let content: Content
    init(phase: String = "idle", caption: String? = nil, actionLabel: String = "Read prompt aloud", orbitEnabled: Bool = true, onOrbit: @escaping () -> Void, @ViewBuilder actions: () -> Actions, @ViewBuilder content: () -> Content) {
        self.phase = phase; self.caption = caption; self.actionLabel = actionLabel; self.orbitEnabled = orbitEnabled; self.onOrbit = onOrbit; self.actions = actions(); self.content = content()
    }
    var body: some View {
        GeometryReader { geometry in
            if geometry.size.width >= 760 {
                HStack(spacing: 48) {
                    presence(compact: false, orbSize: min(260, max(150, geometry.size.height * 0.35))).frame(maxWidth: .infinity)
                    ScrollView { content.frame(maxWidth: 480, alignment: .leading).frame(minHeight: max(0, geometry.size.height - 64), alignment: .center).padding(.vertical, 32).frame(maxWidth: .infinity) }.frame(maxWidth: .infinity)
                }.padding(.horizontal, 48).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView { VStack(alignment: .leading, spacing: 30) { presence(compact: true); content }.padding(24).frame(maxWidth: .infinity, alignment: .leading) }
            }
        }.background { OrbitGlassBackdrop() }.foregroundStyle(OrbitGlassDesign.color("ink")).tint(OrbitGlassDesign.color("accent")).frame(minWidth: 400, minHeight: 520)
    }
    @ViewBuilder private func presence(compact: Bool, orbSize: CGFloat = 260) -> some View {
        VStack(alignment: compact ? .leading : .center, spacing: 22) {
            if compact {
                HStack(spacing: 20) { orb(size: 76); identity }.frame(maxWidth: .infinity, alignment: .leading)
            } else { orb(size: orbSize); identity }
            VStack(alignment: compact ? .leading : .center, spacing: 12) { actions }.font(OrbitTypography.body(12)).foregroundStyle(.secondary).frame(maxWidth: compact ? .infinity : 330, alignment: compact ? .leading : .center)
        }.frame(maxWidth: .infinity)
    }
    private var identity: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("ORBIT").font(OrbitTypography.title(20)).tracking(3).foregroundStyle(OrbitGlassDesign.color("accent"))
            if let caption, !caption.isEmpty { Text(caption).font(OrbitTypography.body(14)).foregroundStyle(.secondary) }
        }
    }
    private func orb(size: CGFloat) -> some View {
        Button(action: onOrbit) { OrbitPresence(phase: phase).frame(width: size, height: size) }.buttonStyle(.plain).disabled(!orbitEnabled).accessibilityLabel(actionLabel).help(actionLabel)
    }
}
