import Foundation
@main enum ScreenPolicyCheck {
    static func main() throws {
        let fixtures = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: "shared/fixtures/screen-consent.json"))) as! [String: Any]
        for args in fixtures["valid"] as! [[String: Any]] { _ = try ScreenPolicy.request(args) }
        for args in fixtures["invalid"] as! [[String: Any]] {
            do { _ = try ScreenPolicy.request(args) } catch { continue }
            throw ScreenPolicy.failure("A model-controlled capture approval was accepted.")
        }
        // R1: replay the shared intent vectors.
        for row in fixtures["intents"] as! [[String: Any]] {
            let text = row["text"] as! String, expected = row["intent"] as? String
            guard ScreenPolicy.intent(text) == expected else { throw ScreenPolicy.failure("Screen intent for “\(text)”: got \(ScreenPolicy.intent(text) ?? "none"), expected \(expected ?? "none")") }
        }
        let consent = ScreenConsent(id: "current", owner: "user-a", mode: "snapshot", question: "Read.", expiresAt: Date(timeIntervalSince1970: 60))
        for row in fixtures["consents"] as! [[String: Any]] {
            let result = consent.valid(id: row["id"] as! String, owner: row["owner"] as? String, now: Date(timeIntervalSince1970: (row["now"] as! Double) / 1000))
            guard result == row["valid"] as! Bool else { throw ScreenPolicy.failure("Screen consent owner/expiry/ID check failed.") }
        }
        var session = ScreenSessionApproval()
        guard !session.valid(owner: "user-a"), !session.approve(consent, id: "wrong", owner: "user-a", now: Date(timeIntervalSince1970: 1)) else { throw ScreenPolicy.failure("Unapproved session accepted.") }
        guard session.approve(consent, id: "current", owner: "user-a", now: Date(timeIntervalSince1970: 1)), session.valid(owner: "user-a"), !session.valid(owner: "user-b") else { throw ScreenPolicy.failure("Session approval binding failed.") }
        // Once approved, the initial pending-card expiry is no longer a per-shot limit.
        guard session.valid(owner: "user-a"), !ScreenSessionApproval().valid(owner: "user-a") else { throw ScreenPolicy.failure("Approval survived a new initialization.") }
        session.reset(); guard !session.valid(owner: "user-a") else { throw ScreenPolicy.failure("Stop did not revoke session approval.") }
        print("ORBIT_SCREEN_POLICY_CHECK success: model approval rejection, bounded questions, account/ID binding, expired initial consent rejection, reusable account-bound session approval, and initialization/revoke resets passed; no capture used.")
    }
}
