import SwiftUI

/** Concentric geometry ported from Personal/orbit's SVG, with native state animation. */
struct OrbitPresence: View {
    let phase: String
    var small = false
    @Environment(\.accessibilityReduceMotion) private var reduced
    private var accent: Color { OrbitGlassDesign.color(phase == "approval" ? "warm" : phase == "error" ? "alert" : "accent") }
    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 24, paused: reduced)) { timeline in
            let accent = accent
            let time = reduced ? 0 : timeline.date.timeIntervalSinceReferenceDate
            let busy = ["connecting", "working"].contains(phase)
            let speaking = phase == "speaking", listening = phase == "listening", working = phase == "working"
            // Working: a comet circles the ring every 1.6 s with a bright sweep through the bars behind it (same as web and Android).
            let head = OrbitPresence.headStart + (reduced ? 0 : time.truncatingRemainder(dividingBy: OrbitPresence.workPeriod) / OrbitPresence.workPeriod * 360)
            Canvas { context, size in
                let unit = min(size.width, size.height) / 200
                context.translateBy(x: (size.width - unit * 200) / 2, y: (size.height - unit * 200) / 2); context.scaleBy(x: unit, y: unit)
                let center = CGPoint(x: 100, y: 100)
                let halo = Path(ellipseIn: CGRect(x: -10, y: -10, width: 220, height: 220))
                context.fill(halo, with: .radialGradient(Gradient(colors: [accent.opacity(0.14), .clear]), center: center, startRadius: 0, endRadius: 110))
                func ring(_ radius: Double, _ opacity: Double, _ width: Double = 0.8) {
                    context.stroke(Path(ellipseIn: CGRect(x: 100-radius, y: 100-radius, width: radius*2, height: radius*2)), with: .color(accent.opacity(opacity)), lineWidth: width)
                }
                if !small {
                    for index in 0..<120 {
                        let angle = Double(index) * .pi / 60
                        let point = CGPoint(x: 100 + cos(angle) * 96, y: 100 + sin(angle) * 96)
                        context.fill(Path(ellipseIn: CGRect(x: point.x-0.32, y: point.y-0.32, width: 0.64, height: 0.64)), with: .color(accent.opacity(0.5)))
                    }
                    for index in 0..<60 {
                        let angle = Double(index) * .pi / 30
                        context.fill(Path(ellipseIn: CGRect(x: 100 + cos(angle)*63-0.3, y: 100 + sin(angle)*63-0.3, width: 0.6, height: 0.6)), with: .color(accent.opacity(0.45)))
                    }
                }
                ring(88, phase == "approval" ? 0.7 : working ? 0.34 : 0.22, small ? 2.6 : 0.8)
                if working {
                    for (length, opacity) in OrbitPresence.comet {
                        var tail = Path(); tail.addArc(center: center, radius: 88, startAngle: .degrees(head - length), endAngle: .degrees(head), clockwise: false)
                        context.stroke(tail, with: .color(accent.opacity(opacity)), style: StrokeStyle(lineWidth: small ? 3 : 2, lineCap: .round))
                    }
                    let tip = CGPoint(x: 100 + cos(head * .pi / 180) * 88, y: 100 + sin(head * .pi / 180) * 88), radius = small ? 4.0 : 2.2
                    context.fill(Path(ellipseIn: CGRect(x: tip.x - radius * 2.2, y: tip.y - radius * 2.2, width: radius * 4.4, height: radius * 4.4)), with: .radialGradient(Gradient(colors: [accent.opacity(0.45), .clear]), center: tip, startRadius: 0, endRadius: radius * 2.2))
                    context.fill(Path(ellipseIn: CGRect(x: tip.x - radius, y: tip.y - radius, width: radius * 2, height: radius * 2)), with: .color(accent))
                }
                let outer = time * (busy ? 150 : 360/26), inner = -time * (busy ? 100 : 360/38)
                for (radius, rotation, segments, opacity) in [(80.0,outer,[(0.0,64.0),(104.0,122.0)],1.0),(71.0,inner,[(0.0,26.0),(120.0,250.0)],0.55)] {
                    for segment in segments {
                        var arc = Path(); arc.addArc(center: center, radius: radius, startAngle: .degrees(rotation+segment.0), endAngle: .degrees(rotation+segment.1), clockwise: false)
                        context.stroke(arc, with: .color(accent.opacity(opacity)), style: StrokeStyle(lineWidth: small ? 2.6 : 0.8, lineCap: .round))
                    }
                }
                if !small {
                    for index in 0..<48 {
                        let angle = Double(index) * .pi / 24 - .pi/2
                        let wave = reduced ? 0.3 : (sin(time * (speaking ? 8 : 3) + Double(index) * 1.7) + 1) / 2
                        let sweep = working ? OrbitPresence.sweep(barDegrees: angle * 180 / .pi, head: head) : 0
                        let length = 13 * (speaking ? 0.14+wave*0.86 : listening ? 0.1+wave*0.36 : working ? 0.14+sweep*0.48 : 0.14)
                        var bar = Path(); bar.move(to: CGPoint(x: 100+cos(angle)*45, y: 100+sin(angle)*45)); bar.addLine(to: CGPoint(x: 100+cos(angle)*(45+length), y: 100+sin(angle)*(45+length)))
                        context.stroke(bar, with: .color(accent.opacity(speaking ? 0.95 : listening ? 0.7 : working ? 0.3+sweep*0.65 : 0.3)), style: StrokeStyle(lineWidth: 1.6, lineCap: .round))
                    }
                }
                let pulse = reduced ? 1 : 0.98 + sin(time * (speaking ? 5.7 : phase == "approval" ? 2.85 : working ? 2 * .pi / OrbitPresence.workPeriod : 1.35)) * 0.08
                context.fill(Path(ellipseIn: CGRect(x: 62, y: 62, width: 76, height: 76)), with: .radialGradient(Gradient(stops: [.init(color: .white, location: 0), .init(color: accent, location: 0.17), .init(color: accent.opacity(0.4), location: 0.44), .init(color: .clear, location: 0.7)]), center: center, startRadius: 0, endRadius: 38*pulse))
            }
        }.accessibilityHidden(true).allowsHitTesting(false)
    }
    static let workPeriod = 1.6, headStart = 52.0
    /** The comet's tail: three overlapping arcs ending at the head, longest and faintest first (degrees, opacity). */
    static let comet: [(Double, Double)] = [(64, 0.22), (36, 0.45), (14, 0.9)]
    /** How bright a bar is in the sweep: 1 as the head passes it, fading to 0 over the next 108° (30 % of a turn). */
    static func sweep(barDegrees: Double, head: Double) -> Double {
        let behind = ((head - barDegrees).truncatingRemainder(dividingBy: 360) + 360).truncatingRemainder(dividingBy: 360)
        return max(0, 1 - behind / 108)
    }
}
