import SwiftUI
import CoreText

private struct GlassTokens: Decodable, Sendable {
    let palette: [String: [String: String]]
    let shape: [String: Double]
    let spacing: [String: Double]
}
enum OrbitGlassDesign {
    private static let tokens: GlassTokens? = {
        guard let url = Bundle.main.url(forResource: "Glass", withExtension: "json"), let data = try? Data(contentsOf: url) else { return nil }
        return try? JSONDecoder().decode(GlassTokens.self, from: data)
    }()
    static var panelRadius: CGFloat { CGFloat(tokens?.shape["panel"] ?? 8) }
    static var fieldRadius: CGFloat { CGFloat(tokens?.shape["field"] ?? 6) }
    static var panelPadding: CGFloat { CGFloat(tokens?.spacing["panel"] ?? 28) }
    static func color(_ role: String, scheme: ColorScheme = .dark) -> Color {
        let fallback = role == "canvas" ? "#04070C" : role == "ink" ? "#D9E8F2" : "#5FDCFF"
        let hex = tokens?.palette["dark"]?[role] ?? fallback
        let value = UInt(hex.dropFirst(), radix: 16) ?? 0
        return Color(red: Double((value >> 16) & 255) / 255, green: Double((value >> 8) & 255) / 255, blue: Double(value & 255) / 255)
    }
}
enum OrbitTypography {
    static func register() {
        guard let directory = Bundle.main.resourceURL?.appendingPathComponent("Fonts"), let urls = try? FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil) else { return }
        for url in urls where url.pathExtension == "ttf" { CTFontManagerRegisterFontsForURL(url as CFURL, .process, nil) }
    }
    static func body(_ size: CGFloat = 13) -> Font { .custom("IBMPlexSans-Regular", size: size) }
    static func title(_ size: CGFloat = 13) -> Font { .custom("ChakraPetch-Medium", size: size) }
    static func mono(_ size: CGFloat = 10) -> Font { .custom("IBMPlexMono-Regular", size: size) }
}
struct OrbitGlassBackdrop: View {
    @Environment(\.accessibilityReduceTransparency) private var reduced
    var body: some View {
        GeometryReader { geometry in
            let size = geometry.size
            ZStack {
                OrbitGlassDesign.color("canvas")
                if !reduced {
                    RadialGradient(colors: [OrbitGlassDesign.color("accent").opacity(0.07), .clear], center: UnitPoint(x: 0.5, y: 0.36), startRadius: 0, endRadius: max(size.width, size.height) * 0.6)
                    Canvas { context, size in
                        var grid = Path()
                        for x in stride(from: CGFloat(0), to: size.width, by: 56) { grid.move(to: CGPoint(x: x, y: 0)); grid.addLine(to: CGPoint(x: x, y: size.height)) }
                        for y in stride(from: CGFloat(0), to: size.height, by: 56) { grid.move(to: CGPoint(x: 0, y: y)); grid.addLine(to: CGPoint(x: size.width, y: y)) }
                        context.stroke(grid, with: .color(OrbitGlassDesign.color("accent").opacity(0.045)), lineWidth: 0.6)
                    }.mask(RadialGradient(colors: [.white, .clear], center: UnitPoint(x: 0.5, y: 0.4), startRadius: 0, endRadius: max(size.width, size.height) * 0.6))
                }
            }
        }.ignoresSafeArea().accessibilityHidden(true).allowsHitTesting(false)
    }
}
struct OrbitCornerFrame: Shape {
    func path(in rect: CGRect) -> Path {
        var path = Path()
        path.move(to: CGPoint(x: 0, y: 12)); path.addLine(to: .zero); path.addLine(to: CGPoint(x: 12, y: 0))
        path.move(to: CGPoint(x: rect.width - 12, y: rect.height)); path.addLine(to: CGPoint(x: rect.width, y: rect.height)); path.addLine(to: CGPoint(x: rect.width, y: rect.height - 12))
        return path
    }
}
struct OrbitGlassPanel: ViewModifier {
    @Environment(\.accessibilityReduceTransparency) private var reduced
    @Environment(\.colorSchemeContrast) private var contrast
    private var shape: RoundedRectangle { RoundedRectangle(cornerRadius: OrbitGlassDesign.panelRadius, style: .continuous) }
    func body(content: Content) -> some View {
        content.background {
            if reduced || contrast == .increased { shape.fill(OrbitGlassDesign.color("surface")) }
            else { shape.fill(.ultraThinMaterial).overlay(shape.fill(LinearGradient(colors: [Color(red: 0.06, green: 0.09, blue: 0.13).opacity(0.9), OrbitGlassDesign.color("canvas").opacity(0.88)], startPoint: .topLeading, endPoint: .bottomTrailing))) }
        }.overlay(shape.strokeBorder(OrbitGlassDesign.color("muted").opacity(contrast == .increased ? 0.7 : 0.22), lineWidth: 1))
            .shadow(color: .black.opacity(0.32), radius: 24, y: 16)
    }
}
struct OrbitGlassAction: ViewModifier {
    func body(content: Content) -> some View { content.buttonStyle(OrbitButtonStyle(.primary)).controlSize(.large) }
}
/// The Orbit logo, the same drawing as the web favicon.svg (scripts/check-logo.py compares every copy).
struct OrbitLogo: View {
    var body: some View {
        Canvas { context, size in
            let scale = min(size.width, size.height) / 32, accent = OrbitGlassDesign.color("accent")
            context.scaleBy(x: scale, y: scale); context.translateBy(x: 16, y: 16)
            context.fill(Path(ellipseIn: CGRect(x: -4.5, y: -4.5, width: 9, height: 9)), with: .color(accent))
            var ring = context; ring.rotate(by: .degrees(-28))
            ring.stroke(Path(ellipseIn: CGRect(x: -13, y: -6, width: 26, height: 12)), with: .color(accent), lineWidth: 1.4)
            context.fill(Path(ellipseIn: CGRect(x: 9.5, y: -8.1, width: 4, height: 4)), with: .color(OrbitGlassDesign.color("warm")))
        }.accessibilityHidden(true)
    }
}
struct OrbitGlassBrand: View {
    var body: some View { HStack(spacing: 12) { OrbitLogo().frame(width: 36, height: 36); Text("orbit").font(OrbitTypography.title(28)) }.accessibilityElement(children: .combine) }
}
