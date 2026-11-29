import Foundation

/// How the orb moves. Nothing jumps: what a phase asks for is approached on a critically damped spring, and every angle is accumulated
/// from its current speed, so a change of state or speed morphs from wherever the orb is. The same model runs in orb-motion.ts and
/// OrbMotion.kt; all three replay shared/fixtures/orb-motion.json (scripts/generate-orb-motion-fixture.py).
final class OrbitMotion {
    private enum Key: Int, CaseIterable { case work, speak, listen, approval, error, calm, outer, inner, wave, breath }
    static let head = 52.0, bars = 48
    private static let morph = 8.0, spin = 5.0, maxStep = 0.1, cometRate = 225.0, turn = 2 * Double.pi
    private var x: [Double]
    private var v = [Double](repeating: 0, count: Key.allCases.count)
    private(set) var outer = 0.0, inner = 0.0, comet = 0.0
    private var wave = 0.0, breath = 0.0
    init(_ phase: String) { x = Self.target(phase) }
    private static func target(_ phase: String) -> [Double] {
        let busy = phase == "connecting" || phase == "working"
        func on(_ names: String...) -> Double { names.contains(phase) ? 1 : 0 }
        return [on("working"), on("speaking"), on("listening"), on("approval"), on("error"), on("idle", "standby"),
                busy ? 150 : 360.0 / 26, busy ? -100 : -360.0 / 38, phase == "speaking" ? 8 : 3,
                phase == "speaking" ? 5.7 : phase == "approval" ? 2.85 : phase == "working" ? turn / 1.6 : 1.35]
    }
    private static func wrap(_ value: Double, _ turn: Double) -> Double { let rest = value.truncatingRemainder(dividingBy: turn); return rest < 0 ? rest + turn : rest }
    private static func clamp(_ value: Double, _ low: Double = 0) -> Double { min(1, max(low, value)) }
    private static func smooth(_ x: Double) -> Double { x * x * (3 - 2 * x) }
    /// Reduced motion: the phase's look at once, nothing turning.
    func settle(_ phase: String) { x = Self.target(phase); v = v.map { _ in 0 } }
    func step(_ phase: String, _ seconds: Double) {
        let dt = min(Self.maxStep, max(0, seconds)), want = Self.target(phase)
        for i in x.indices {
            let omega = i <= Key.calm.rawValue ? Self.morph : Self.spin
            let away = x[i] - want[i], pull = v[i] + omega * away, fade = exp(-omega * dt)
            x[i] = want[i] + (away + pull * dt) * fade
            v[i] = (v[i] - pull * omega * dt) * fade
        }
        outer = Self.wrap(outer + self[.outer] * dt, 360); inner = Self.wrap(inner + self[.inner] * dt, 360)
        comet = Self.wrap(comet + Self.cometRate * dt, 360)
        wave = Self.wrap(wave + self[.wave] * dt, Self.turn); breath = Self.wrap(breath + self[.breath] * dt, Self.turn)
    }
    private subscript(_ key: Key) -> Double { x[key.rawValue] }
    /// 1 as the comet's head passes a bar, fading over the next 108°, with a rise in the 48° before it.
    private func sweep(_ index: Int) -> Double {
        let behind = Self.wrap(Self.head + comet - (Double(index) * 360 / Double(Self.bars) - 90), 360)
        return behind <= 108 ? Self.smooth(1 - behind / 108) : behind >= 312 ? Self.smooth(1 - (360 - behind) / 48) : 0
    }
    /// A bar's length (0 to 1) and opacity.
    func bar(_ index: Int) -> (length: Double, opacity: Double) {
        let wave = (sin(self.wave + Double(index) * 1.7) + 1) / 2, sweep = sweep(index)
        let length = 0.14 + self[.speak] * 0.86 * wave + self[.listen] * (0.36 * wave - 0.04) + self[.work] * 0.48 * sweep
        return (Self.clamp(length, 0.05), Self.clamp(0.3 + self[.speak] * 0.65 + self[.listen] * 0.4 + self[.work] * 0.65 * sweep))
    }
    var cometOpacity: Double { Self.clamp(self[.work]) }
    var ring: Double { Self.clamp(0.22 + 0.48 * self[.approval] + 0.12 * self[.work]) }
    var pulse: Double { 0.98 + sin(breath) * 0.08 }
    var warm: Double { Self.clamp(self[.approval]) }
    var alert: Double { Self.clamp(self[.error]) }
    var core: Double { 1 - 0.3 * Self.clamp(self[.calm]) }
    // MARK: the clock
    private var last: Date?
    /// Moves on to `date` (a frame), or straight to the phase's look when motion is reduced.
    func advance(to date: Date, phase: String, reduced: Bool) {
        if reduced { settle(phase); last = nil; return }
        if let last { step(phase, date.timeIntervalSince(last)) }
        last = date
    }
}
