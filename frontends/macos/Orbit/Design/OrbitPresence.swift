import SwiftUI

/** Concentric geometry ported from Personal/orbit's SVG, with native state animation. */
struct OrbitPresence: View {
    let phase: String
    var small = false
    @Environment(\.accessibilityReduceMotion) private var reduced
    /// Kept across frames: a change of phase morphs from what is on screen (OrbitMotion.swift).
    @State private var motion: OrbitMotion
    init(phase: String, small: Bool = false) { self.phase = phase; self.small = small; _motion = State(initialValue: OrbitMotion(phase)) }
    private static func rgb(_ name: String) -> [Double] { OrbitGlassDesign.components(name) }
    private var accent: Color {
        let base = Self.rgb("accent"), warm = Self.rgb("warm"), alert = Self.rgb("alert")
        let mixed = base.indices.map { i -> Double in let first = base[i] + (warm[i] - base[i]) * motion.warm; return first + (alert[i] - first) * motion.alert }
        return Color(red: mixed[0], green: mixed[1], blue: mixed[2])
    }
    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 60, paused: reduced)) { timeline in
            let _ = motion.advance(to: timeline.date, phase: phase, reduced: reduced)
            let accent = accent, head = OrbitMotion.head + motion.comet, glow = motion.cometOpacity
            Canvas { context, size in
                let unit = min(size.width, size.height) / 200
                context.translateBy(x: (size.width - unit * 200) / 2, y: (size.height - unit * 200) / 2); context.scaleBy(x: unit, y: unit)
                let center = CGPoint(x: 100, y: 100)
                let halo = Path(ellipseIn: CGRect(x: -10, y: -10, width: 220, height: 220))
                context.fill(halo, with: .radialGradient(Gradient(colors: [accent.opacity(0.14 + 0.06 * glow), .clear]), center: center, startRadius: 0, endRadius: 110))
                func ring(_ radius: Double, _ opacity: Double, _ width: Double = 0.8) {
                    context.stroke(Path(ellipseIn: CGRect(x: 100-radius, y: 100-radius, width: radius*2, height: radius*2)), with: .color(accent.opacity(opacity)), lineWidth: width)
                }
                if !small {
                    // One dashed stroke per ring of dots, so 60 frames a second stays cheap.
                    func dots(_ radius: Double, _ count: Int, _ dot: Double, _ opacity: Double) {
                        let step = 2 * Double.pi * radius / Double(count)
                        context.stroke(Path(ellipseIn: CGRect(x: 100-radius, y: 100-radius, width: radius*2, height: radius*2)), with: .color(accent.opacity(opacity)), style: StrokeStyle(lineWidth: dot, lineCap: .round, dash: [0.001, step - 0.001]))
                    }
                    dots(96, 120, 0.64, 0.5); dots(63, 60, 0.6, 0.45)
                }
                ring(88, motion.ring, small ? 2.6 : 0.8)
                if glow > 0.004 {
                    for (length, opacity) in OrbitPresence.comet {
                        var tail = Path(); tail.addArc(center: center, radius: 88, startAngle: .degrees(head - length), endAngle: .degrees(head), clockwise: false)
                        context.stroke(tail, with: .color(accent.opacity(opacity * glow)), style: StrokeStyle(lineWidth: small ? 3 : 2, lineCap: .round))
                    }
                    let tip = CGPoint(x: 100 + cos(head * .pi / 180) * 88, y: 100 + sin(head * .pi / 180) * 88), radius = small ? 4.0 : 2.2
                    context.fill(Path(ellipseIn: CGRect(x: tip.x - radius * 2.2, y: tip.y - radius * 2.2, width: radius * 4.4, height: radius * 4.4)), with: .radialGradient(Gradient(colors: [accent.opacity(0.45 * glow), .clear]), center: tip, startRadius: 0, endRadius: radius * 2.2))
                    context.fill(Path(ellipseIn: CGRect(x: tip.x - radius, y: tip.y - radius, width: radius * 2, height: radius * 2)), with: .color(accent.opacity(glow)))
                }
                let outer = motion.outer, inner = motion.inner
                for (radius, rotation, segments, opacity) in [(80.0,outer,[(0.0,64.0),(104.0,122.0)],1.0),(71.0,inner,[(0.0,26.0),(120.0,250.0)],0.55)] {
                    for segment in segments {
                        var arc = Path(); arc.addArc(center: center, radius: radius, startAngle: .degrees(rotation+segment.0), endAngle: .degrees(rotation+segment.1), clockwise: false)
                        context.stroke(arc, with: .color(accent.opacity(opacity)), style: StrokeStyle(lineWidth: small ? 2.6 : 0.8, lineCap: .round))
                    }
                }
                if !small {
                    for index in 0..<48 {
                        let angle = Double(index) * .pi / 24 - .pi/2
                        let (length, opacity) = { (13 * $0.length, $0.opacity) }(motion.bar(index))
                        var bar = Path(); bar.move(to: CGPoint(x: 100+cos(angle)*45, y: 100+sin(angle)*45)); bar.addLine(to: CGPoint(x: 100+cos(angle)*(45+length), y: 100+sin(angle)*(45+length)))
                        context.stroke(bar, with: .color(accent.opacity(opacity)), style: StrokeStyle(lineWidth: 1.6, lineCap: .round))
                    }
                }
                let pulse = motion.pulse
                context.fill(Path(ellipseIn: CGRect(x: 62, y: 62, width: 76, height: 76)), with: .radialGradient(Gradient(stops: [.init(color: .white, location: 0), .init(color: accent, location: 0.17), .init(color: accent.opacity(0.4), location: 0.44), .init(color: .clear, location: 0.7)]), center: center, startRadius: 0, endRadius: 38*pulse))
            }
        }.accessibilityHidden(true).allowsHitTesting(false)
    }
    /// The comet's tail: three overlapping arcs ending at the head, longest and faintest first (degrees, opacity).
    static let comet: [(Double, Double)] = [(64, 0.22), (36, 0.45), (14, 0.9)]
}
