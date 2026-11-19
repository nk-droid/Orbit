// Compile with frontends/macos/Orbit/Features/Account/AccountJourney.swift and run from the repo root:
// swiftc -parse-as-library frontends/macos/Orbit/Features/Account/AccountJourney.swift scripts/check-account-prompts.swift -o .cache/check-account-prompts
import Foundation

@main struct CheckAccountPrompts {
    static func main() throws {
        let journey = try JSONDecoder().decode(AccountJourney.self, from: Data(contentsOf: URL(fileURLWithPath: "shared/config/account-journey.json")))
        let allowed = journey.prompts
        precondition(allowed.contains("Hello. I’m Orbit. What should I call you?") && allowed.contains(journey.signinPassword))
        for text in ["Asha", "asha@example.invalid", "Synthetic-password-1!", journey.email + " asha"] { precondition(!allowed.contains(text), "only fixed prompts reach the cloud voice: \(text)") }
        let pcm = Data([1, 0, 2, 0])
        let wav = PromptAudio.wav(pcm, mime: "audio/L16;codec=pcm;rate=24000")
        precondition(wav.prefix(4) == Data("RIFF".utf8) && wav.count == 48)
        precondition(wav.subdata(in: 24..<28).withUnsafeBytes { $0.loadUnaligned(as: UInt32.self).littleEndian } == 24_000)
        precondition(PromptAudio.wav(wav, mime: "audio/wav") == wav)
        print("ORBIT_ACCOUNT_PROMPTS_CHECK success: only fixed account prompts may use the cloud voice, and raw PCM is wrapped as WAV.")
    }
}
