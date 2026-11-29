// The orb morphs on Mac and iPhone: the same values as on the web and Android (shared/fixtures/orb-motion.json), and no frame jumps on any change of state. From the repo root:
// swiftc -module-cache-path .cache/kiro-checks/mod -parse-as-library frontends/macos/Orbit/Design/OrbitMotion.swift scripts/check-orb-motion.swift -o .cache/kiro-checks/check-orb-motion && .cache/kiro-checks/check-orb-motion
import Foundation
@main struct CheckOrbMotion {
    static func view(_ o: OrbitMotion) -> [String: Double] { ["outer": o.outer, "inner": o.inner, "comet": o.comet, "cometOpacity": o.cometOpacity, "ring": o.ring, "pulse": o.pulse, "warm": o.warm, "alert": o.alert, "core": o.core] }
    static func main() throws {
        let fixture = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: "shared/fixtures/orb-motion.json"))) as! [String: Any]
        let runs = fixture["runs"] as! [[String: Any]], limit = fixture["perFrame"] as! [String: Double]
        for run in runs {
            let orb = OrbitMotion(run["start"] as! String), expect = run["expect"] as! [[String: Any]]
            for (at, step) in (run["steps"] as! [[String: Any]]).enumerated() {
                for _ in 0..<(step["count"] as! Int) { orb.step(step["phase"] as! String, (step["dt"] as! NSNumber).doubleValue) }
                for (key, value) in view(orb) { precondition(abs(value - (expect[at][key] as! NSNumber).doubleValue) < 2e-6, "\(run["name"]!) \(at) \(key): \(value)") }
                for (bar, index) in zip(expect[at]["bars"] as! [[NSNumber]], [0, 11, 29, 47]) { let seen = orb.bar(index); precondition(abs(seen.length - bar[0].doubleValue) < 2e-6 && abs(seen.opacity - bar[1].doubleValue) < 2e-6, "\(run["name"]!) \(at) bar \(index)") }
            }
        }
        let phases = ["idle", "standby", "connecting", "listening", "working", "speaking", "approval", "error"]
        func turn(_ a: Double, _ b: Double) -> Double { let d = abs(a - b).truncatingRemainder(dividingBy: 360); return min(d, 360 - d) }
        for from in phases { for to in phases { for after in [0, 3, 40] {
            let orb = OrbitMotion(from); for _ in 0..<30 { orb.step(from, 1 / 60) }; for _ in 0..<after { orb.step(to, 1 / 60) }
            let next = after == 3 ? from : to; var last = view(orb), bars = (0..<48).map(orb.bar)
            for _ in 0..<120 {
                orb.step(next, 1 / 60); let now = view(orb), seen = (0..<48).map(orb.bar)
                for key in ["outer", "inner"] { precondition(turn(now[key]!, last[key]!) <= limit["degrees"]!, "\(from) to \(to) \(key)") }
                for key in ["cometOpacity", "ring", "warm", "alert", "core"] { precondition(abs(now[key]! - last[key]!) <= limit["opacity"]!, "\(from) to \(to) \(key)") }
                precondition(abs(now["pulse"]! - last["pulse"]!) <= limit["pulse"]!)
                for (a, b) in zip(seen, bars) { precondition(abs(a.length - b.length) <= limit["length"]! && abs(a.opacity - b.opacity) <= limit["opacity"]!, "\(from) to \(to) bar") }
                last = now; bars = seen
            }
        } } }
        // Frames: the first only starts the clock, a later one moves on by the time between them, and reduced motion shows the state at once.
        let orb = OrbitMotion("idle"), start = Date(timeIntervalSinceReferenceDate: 1000)
        orb.advance(to: start, phase: "working", reduced: false); precondition(orb.outer == 0 && orb.cometOpacity == 0)
        orb.advance(to: start.addingTimeInterval(1 / 60), phase: "working", reduced: false); precondition(orb.outer > 0 && orb.cometOpacity > 0 && orb.cometOpacity < 0.1)
        orb.advance(to: start.addingTimeInterval(1 / 60), phase: "working", reduced: false)
        let still = OrbitMotion("idle"); still.advance(to: start, phase: "working", reduced: true); precondition(still.cometOpacity == 1 && still.outer == 0)
        print("ORBIT_MACOS_ORB_MOTION_CHECK success: \(runs.count) shared runs match, no frame jumps across all \(phases.count * phases.count) state changes, and reduced motion shows each state at once.")
    }
}
