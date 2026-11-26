import SwiftUI

struct BrowserSessionCardView: View {
    @ObservedObject var store: BrowserSessionStore
    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            VStack(alignment: .leading, spacing: 10) {
                if let session = store.session { content(session, now: context.date) }
                else { Text("The Orbit browser is closed.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("muted")) }
                if !store.error.isEmpty { Text(store.error).font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert")) }
            }.frame(maxWidth: .infinity, alignment: .leading)
        }
    }
    private func remaining(_ until: Double, _ now: Date) -> String {
        let seconds = max(0, Int(until - now.timeIntervalSince1970))
        return seconds >= 60 ? "\(seconds / 60) min" : "\(seconds) s"
    }
    private func label(_ status: String?) -> String { store.model?.label(status) ?? status ?? "" }
    @ViewBuilder private func content(_ session: [String: Any], now: Date) -> some View {
        let origin = session["origin"] as? String
        Text("\(label(session["status"] as? String)) · \(origin ?? "No page yet")").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        if let url = session["url"] as? String, !url.isEmpty {
            Text(((session["title"] as? String).flatMap { $0.isEmpty ? nil : $0 + " — " } ?? "") + url).font(OrbitTypography.mono(10)).foregroundStyle(OrbitGlassDesign.color("muted")).lineLimit(2).truncationMode(.middle).frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled)
        }
        if let shot = session["screenshot"] as? String, let range = shot.range(of: "base64,"), let data = Data(base64Encoded: String(shot[range.upperBound...])), let image = Platform.image(fromPNG: data) {
            image.resizable().scaledToFit().frame(maxWidth: .infinity, maxHeight: 300).overlay(RoundedRectangle(cornerRadius: 4).stroke(OrbitGlassDesign.color("muted").opacity(0.3), lineWidth: 1))
                .accessibilityLabel("Latest view of \(session["url"] as? String ?? "the Orbit browser")")
        }
        Text(store.state["notice"] as? String ?? store.model?.notice ?? "").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        ForEach(BrowserSessionModel.pending(store.state).indices, id: \.self) { index in
            let action = BrowserSessionModel.pending(store.state)[index]
            let isDialog = action["tool"] as? String == "dialog"
            VStack(alignment: .leading, spacing: 6) {
                Text(BrowserSessionModel.describe(action)).font(OrbitTypography.title(13)).textSelection(.enabled)
                Text("On \(action["origin"] as? String ?? action["url"] as? String ?? "") · expires in \(remaining(action["expiresAt"] as? Double ?? 0, now))").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
                VoiceHint()
                OrbitFlow {
                    OrbitButton(isDialog ? "Accept" : "Approve") { store.approve(action) }.orbitPrimary().tint(OrbitGlassDesign.color("warm"))
                    OrbitButton(isDialog ? "Dismiss" : "Reject") { store.reject(action) }
                }.disabled(store.busy).controlSize(.small)
            }.padding(10).overlay(RoundedRectangle(cornerRadius: 4).stroke(OrbitGlassDesign.color("warm").opacity(0.55), lineWidth: 1)).accessibilityElement(children: .contain)
                .accessibilityLabel(isDialog ? "The page is asking you to confirm" : "Browser action awaiting approval")
        }
        let sharing = session["modelScreenshots"] as? Bool == true
        let requested = session["screenshotRequested"] as? Bool == true
        if requested && !sharing {
            VStack(alignment: .leading, spacing: 6) {
                Text("Orbit wants to see this page").font(OrbitTypography.title(13))
                Text("Screenshots of this signed-out browser would be sent to Gemini through Firebase AI Logic, only until you stop or the session ends. Your own screen and browser are never included.").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
                VoiceHint()
                OrbitFlow {
                    OrbitButton("Let Orbit see this browser") { store.allowScreenshots(true) }.orbitPrimary().tint(OrbitGlassDesign.color("warm"))
                    OrbitButton("Not now") { store.allowScreenshots(false) }
                }.disabled(store.busy).controlSize(.small)
            }.padding(10).overlay(RoundedRectangle(cornerRadius: 4).stroke(OrbitGlassDesign.color("warm").opacity(0.55), lineWidth: 1)).accessibilityElement(children: .contain).accessibilityLabel("Orbit wants to see this page")
        }
        ForEach(Array(BrowserSessionModel.actions(store.state).filter { $0["status"] as? String != "pending_approval" }.prefix(4).enumerated()), id: \.offset) { _, action in
            Text(BrowserSessionModel.describe(action) + " · " + label(action["status"] as? String) + ((action["message"] as? String).map { " · " + $0 } ?? "")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        }
        if let log = session["log"] as? [[String: Any]], !log.isEmpty {
            Text("Steps: " + log.suffix(5).compactMap { $0["summary"] as? String }.joined(separator: " · ")).font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
        }
        // A wrapping row: on a phone the buttons go to the next line instead of widening the card past its slot.
        OrbitFlow {
            if let origin {
                if let grant = (session["grants"] as? [[String: Any]])?.first(where: { $0["origin"] as? String == origin }) {
                    Text("Clicks allowed on \(origin) for \(remaining(grant["expiresAt"] as? Double ?? 0, now))").font(OrbitTypography.body(11)).foregroundStyle(OrbitGlassDesign.color("muted"))
                // The 10-minute grant is card-only: a plain Button, never registered as a voice control.
                } else { Button("Allow clicks on this site for 10 min") { store.grant(origin) }.disabled(store.busy) }
            }
            if sharing { OrbitButton("Stop sharing screenshots") { store.allowScreenshots(false) }.disabled(store.busy) }
            else if !requested { OrbitButton("Let Orbit see this browser") { store.allowScreenshots(true) }.disabled(store.busy) }
            if let url = BrowserSessionModel.safeWebURL(session["url"] as? String) {
                OrbitButton("Open this page in Chrome") { try? ChromeActions.shared.launch(ChromeRequest(["action": "open", "url": url.absoluteString])) }
            }
            OrbitButton("Stop browsing") { store.close() }.disabled(store.busy)
        }.controlSize(.small)
    }
}
