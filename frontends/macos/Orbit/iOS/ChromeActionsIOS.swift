#if os(iOS)
import Combine
import UIKit

/// Chrome on iPhone and iPad, like Android: a URL (or Chrome itself) opens in Chrome through its URL scheme when Chrome is
/// installed. There are no profiles, no Guest mode and no window management, so those requests are refused with the reason
/// and nothing is opened. The macOS class of the same name (Features/Browser/ChromeActions.swift) does the full job.
@MainActor final class ChromeActions: ObservableObject {
    static let shared = ChromeActions()
    @Published var message = ""
    /// Never true on iOS: there are no Chrome profiles to read.
    let needsProfileAccess = false
    private var queued: URL?
    private var queuedLabel = ""
    private var readyAt: Date?
    private static let secure = URL(string: "googlechromes://")!, plain = URL(string: "googlechrome://")!
    private static let noProfiles = "Chrome on iPhone and iPad has one profile, no Guest mode and no window control. Orbit can open a page in Chrome, not choose a profile or a window."

    private var installed: Bool { UIApplication.shared.canOpenURL(Self.secure) || UIApplication.shared.canOpenURL(Self.plain) }

    /// The Chrome URL for a request: https pages use googlechromes://, http pages googlechrome://. Throws for what iOS can't do.
    private func chromeURL(_ request: ChromeRequest) throws -> (url: URL, label: String) {
        guard ["open", "search", "new_tab", "navigate"].contains(request.action) else { throw ChromeRequest.failure(request.action == "new_window" ? "Chrome on iPhone and iPad can’t open a chosen window. Ask for a new tab instead." : "This action does not open a browser.") }
        guard request.mode == "current" || request.mode == "default" else { throw ChromeRequest.failure(Self.noProfiles) }
        guard installed else { throw ChromeRequest.failure("Chrome isn’t installed on this \(Platform.deviceNoun), or Orbit can’t see it. Install Google Chrome from the App Store first.") }
        var destination = request.destination
        if destination == nil || destination == "chrome://newtab/" { destination = "https://www.google.com" }
        guard let destination else { throw ChromeRequest.failure("Chrome needs an address to open.") }
        let rewritten: String
        if destination.lowercased().hasPrefix("https://") { rewritten = "googlechromes://" + destination.dropFirst("https://".count) }
        else if destination.lowercased().hasPrefix("http://") { rewritten = "googlechrome://" + destination.dropFirst("http://".count) }
        else { throw ChromeRequest.failure("Use an HTTP/HTTPS address.") }
        guard let url = URL(string: rewritten) else { throw ChromeRequest.failure("Chrome can’t open that address.") }
        return (url, request.action == "search" ? "a Google search in Chrome" : "Chrome")
    }

    func tool(_ args: [String: Any]) -> [String: Any] {
        if !["profiles", "capabilities"].contains(args["action"] as? String ?? "") { cancelQueued() }
        do {
            let request = try ChromeRequest(args)
            if request.action == "capabilities" {
                return ["status": "ok", "platform": Platform.name, "installed": installed, "profiles": false, "guest": false, "newTab": true, "newWindow": false, "pageAccess": false,
                        "message": "Chrome on iPhone and iPad has one profile and no Guest mode. Orbit can open a page in Chrome when Chrome is installed; the page opens in Chrome’s current window."]
            }
            if request.action == "profiles" { return ["status": "unsupported", "error": Self.noProfiles] }
            let target = try chromeURL(request)
            queued = target.url; queuedLabel = target.label; readyAt = nil
            return ["status": "opening", "target": target.label, "action": request.action, "message": request.action == "navigate" ? "Chrome on iPhone and iPad opens a new tab; it can’t change the current one. It opens after this spoken acknowledgement finishes; page loading is not verified." : "Chrome will open after this spoken acknowledgement finishes; page loading is not verified."] .merging(request.action == "navigate" ? ["fallback": true] : [:]) { $1 }
        } catch { return ["status": "error", "error": error.orbitMessage] }
    }
    /// A stable drained audio state prevents the app switch from cutting off speech.
    func finishReply(ready: Bool) {
        guard queued != nil else { return }
        guard ready else { readyAt = nil; return }
        if readyAt == nil { readyAt = Date(); return }
        guard Date().timeIntervalSince(readyAt!) >= 0.35, let url = queued else { return }
        let label = queuedLabel
        cancelQueued(); open(url, label: label)
    }
    func launch(_ request: ChromeRequest) throws {
        let target = try chromeURL(request)
        open(target.url, label: target.label)
    }
    func describe(_ request: ChromeRequest) throws -> String {
        request.action == "profiles" ? Self.noProfiles : try chromeURL(request).label + "\n" + (request.destination ?? "Open Chrome")
    }
    private func open(_ url: URL, label: String) {
        UIApplication.shared.open(url) { [weak self] opened in
            Task { @MainActor in self?.message = opened ? "Sent to \(label). Page loading is not verified." : "Chrome didn’t open. Check that Chrome is installed, and that Orbit is in the foreground." }
        }
    }
    func openFromMenu(guest: Bool = false) {
        do {
            cancelQueued()
            guard !guest else { throw ChromeRequest.failure(Self.noProfiles) }
            try launch(ChromeRequest(["action": "open", "mode": "default"]))
        } catch { message = error.orbitMessage }
    }
    /// iOS has no Chrome profiles; explain it instead of listing anything.
    func showProfiles(_ cards: TaskCardStore) { message = Self.noProfiles; _ = cards.present(["kind": "note", "title": "Chrome profiles", "body": Self.noProfiles]) }
    func allowProfileAccess(_ cards: TaskCardStore? = nil) { message = Self.noProfiles }
    func cancelQueued() { queued = nil; readyAt = nil }
    func reset() { cancelQueued(); message = "" }
}
#endif
