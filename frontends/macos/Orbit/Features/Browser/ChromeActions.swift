import Combine
import Foundation
import FirebaseAILogic

struct BrowserTool: Decodable {
    let name: String; let description: String; let instruction: String
    static func load() throws -> BrowserTool {
        guard let url = Bundle.main.url(forResource: "BrowserTool", withExtension: "json") else { throw ChromeRequest.failure("Browser tools are missing. Rebuild Orbit.") }
        return try JSONDecoder().decode(Self.self, from: Data(contentsOf: url))
    }
    var declaration: FunctionDeclaration {
        FunctionDeclaration(name: name, description: description, parameters: ["action": .enumeration(values: ChromeRequest.actions), "mode": .enumeration(values: ChromeRequest.modes), "profile": .string(), "url": .string(), "query": .string()], optionalParameters: ["mode", "profile", "url", "query"])
    }
}

/// The macOS implementation (process launch, profiles, Guest, windows). iOS has its own, smaller
/// ChromeActions of the same name in iOS/ChromeActionsIOS.swift.
#if os(macOS)
import AppKit
@MainActor final class ChromeActions: ObservableObject {
    static let shared = ChromeActions()
    @Published var message = ""
    @Published private(set) var needsProfileAccess = false
    private var queued: ChromeLaunchPlan?
    private var readyAt: Date?
    private var lastTarget: ChromeTarget?
    private var activation: Task<Void, Never>?
    private var processes: [UUID: Process] = [:]
    private var grantedProfileFile: URL?
    private let bookmarkKey = "orbit.chrome.profile-metadata-bookmark"
    private var chrome: URL? { NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.google.Chrome") }
    private var dataRoot: URL { FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Google/Chrome") }
    private struct ProfileAccessRequired: LocalizedError {
        var errorDescription: String? { "macOS has not allowed Orbit to read Chrome’s profile names. Click Allow Chrome profile access in Orbit and select Chrome’s Local State file, then retry. Normal and Guest browsing work without this access." }
    }
    private func profileFile() -> URL {
        if let grantedProfileFile { return grantedProfileFile }
        if let bookmark = UserDefaults.standard.data(forKey: bookmarkKey) {
            var stale = false
            let scoped = UserDefaults.standard.bool(forKey: bookmarkKey + ".scoped")
            if let file = try? URL(resolvingBookmarkData: bookmark, options: scoped ? [.withSecurityScope, .withoutUI] : [.withoutUI], relativeTo: nil, bookmarkDataIsStale: &stale), file.standardizedFileURL.path == dataRoot.appendingPathComponent("Local State").standardizedFileURL.path {
                grantedProfileFile = file; return file
            }
        }
        return dataRoot.appendingPathComponent("Local State")
    }
    private func profiles() throws -> [ChromeProfile] {
        let file = profileFile(), scoped = file.startAccessingSecurityScopedResource()
        defer { if scoped { file.stopAccessingSecurityScopedResource() } }
        let data: Data
        do { data = try Data(contentsOf: file) }
        catch let error as NSError {
            if error.domain == NSCocoaErrorDomain && error.code == NSFileReadNoSuchFileError { return [] }
            needsProfileAccess = true; throw ProfileAccessRequired()
        }
        return try ChromeProfile.read(data).filter {
            let folder = dataRoot.appendingPathComponent($0.id)
            var isDirectory: ObjCBool = false
            return FileManager.default.fileExists(atPath: folder.path, isDirectory: &isDirectory) && isDirectory.boolValue && folder.resolvingSymlinksInPath().deletingLastPathComponent() == dataRoot.resolvingSymlinksInPath()
        }
    }
    private func prepare(_ request: ChromeRequest) throws -> ChromeLaunchPlan {
        guard chrome != nil else { throw ChromeRequest.failure("Install or enable Google Chrome on this Mac first.") }
        let plan = try ChromeLaunchPlan.resolve(request, previous: lastTarget, profiles: profiles)
        if plan.target.mode == "guest", CFPreferencesCopyAppValue("BrowserGuestModeEnabled" as CFString, "com.google.Chrome" as CFString) as? Bool == false { throw ChromeRequest.failure("Chrome Guest mode is disabled by this Mac’s browser policy. Nothing was opened.") }
        if plan.target.mode != "guest", CFPreferencesCopyAppValue("BrowserGuestModeEnforced" as CFString, "com.google.Chrome" as CFString) as? Bool == true { throw ChromeRequest.failure("This Mac’s browser policy enforces Guest mode, so the requested normal profile cannot be opened.") }
        return plan
    }
    func tool(_ args: [String: Any]) -> [String: Any] {
        if !["profiles", "capabilities"].contains(args["action"] as? String ?? "") { cancelQueued() }
        do {
            let request = try ChromeRequest(args)
            if request.action == "capabilities" { return ["status": "ok", "platform": "macos", "installed": chrome != nil, "profiles": true, "profileAccess": "Named profiles may require selecting Chrome’s Local State file in Orbit. Normal and Guest launches do not read Chrome files.", "guest": true, "newTab": true, "newWindow": true, "windowTarget": "Most recent window for the selected profile/Guest; no specific window ID.", "pageAccess": false] }
            if request.action == "profiles" { return ["status": "ok", "profiles": try profiles().map { ["id": $0.id, "name": $0.name] }] }
            let plan = try prepare(request)
            queued = plan; readyAt = nil
            if plan.navigatesCurrentTab, let reason = navigationBlocked() {
                return ["status": "opening", "target": plan.label, "action": request.action, "fallback": true, "message": reason]
            }
            return ["status": "opening", "target": plan.label, "action": request.action, "message": "Chrome launch queued until this spoken acknowledgement finishes; page loading is not verified."]
        } catch is ProfileAccessRequired { return ["status": "requires_permission", "error": ProfileAccessRequired().localizedDescription] }
        catch { return ["status": "error", "error": error.orbitMessage] }
    }
    /// A stable drained audio state prevents the browser switch from cutting off speech.
    func finishReply(ready: Bool) {
        guard queued != nil else { return }
        guard ready else { readyAt = nil; return }
        if readyAt == nil { readyAt = Date(); return }
        guard Date().timeIntervalSince(readyAt!) >= 0.35, let plan = queued else { return }
        cancelQueued()
        do { try launch(plan) } catch { message = error.orbitMessage }
    }
    func launch(_ request: ChromeRequest) throws {
        try launch(prepare(request))
    }
    func describe(_ request: ChromeRequest) throws -> String {
        request.action == "profiles" ? "Show Chrome profile names and IDs on this Mac." : try prepare(request).label + "\n" + (request.destination ?? "Open Chrome")
    }
    private static let deniedMessage = "Chrome opened a new tab because Orbit can’t change the current one (allow Orbit to control Chrome in System Settings → Privacy & Security → Automation)."
    /// A reason navigate will fall back to a new tab, found without prompting: Chrome not running or automation already denied.
    private func navigationBlocked() -> String? {
        guard NSRunningApplication.runningApplications(withBundleIdentifier: "com.google.Chrome").contains(where: { !$0.isTerminated }) else {
            return "Chrome wasn’t open, so Orbit opens the page in a new tab."
        }
        let target = NSAppleEventDescriptor(bundleIdentifier: "com.google.Chrome")
        let status = AEDeterminePermissionToAutomateTarget(target.aeDesc, typeWildCard, typeWildCard, false)
        return status == OSStatus(errAEEventNotPermitted) ? Self.deniedMessage : nil
    }
    /// Loads the URL in Chrome's front window's active tab. Throws when Chrome has no window or automation is refused.
    private func navigateCurrentTab(_ url: String) throws {
        guard let source = ChromeNavigation.script(for: url), let script = NSAppleScript(source: source) else { throw ChromeRequest.failure("That address can’t be loaded in the current tab.") }
        var info: NSDictionary?
        script.executeAndReturnError(&info)
        if let info {
            let number = info[NSAppleScript.errorNumber] as? Int ?? 0
            throw ChromeRequest.failure(number == -1743 ? Self.deniedMessage : "Chrome could not change the current tab.")
        }
    }
    private func launch(_ plan: ChromeLaunchPlan) throws {
        if plan.navigatesCurrentTab, let destination = plan.arguments.last {
            do {
                try navigateCurrentTab(destination)
                lastTarget = plan.target
                message = "Loaded in Chrome’s current tab. Page loading is not verified."
                return
            } catch { message = error.orbitMessage }   // fall through to a new tab
        }
        if plan.target.mode == "profile", let id = plan.target.profile, plan.requiresExistingProfile { _ = try ChromeProfile.select(id, from: profiles()) }
        guard let app = chrome else { throw ChromeRequest.failure("Google Chrome is not installed.") }
        let executable = app.appendingPathComponent("Contents/MacOS/Google Chrome")
        let process = Process(), id = UUID()
        process.executableURL = executable; process.arguments = plan.arguments
        process.standardOutput = FileHandle.nullDevice; process.standardError = FileHandle.nullDevice
        process.terminationHandler = { [weak self] child in
            let failed = child.terminationStatus != 0
            Task { @MainActor in self?.processes.removeValue(forKey: id); if failed { self?.message = "Chrome rejected the launch request. Check Chrome and its managed browser policies." } }
        }
        // Forwarding command-line flags to an already running Chrome process does not
        // transfer macOS focus. Cooperatively yield activation, then activate Chrome.
        NSApplication.shared.yieldActivation(toApplicationWithBundleIdentifier: "com.google.Chrome")
        try process.run(); processes[id] = process
        lastTarget = plan.target
        message = "Sent to Chrome · " + plan.label + ". Chrome controls window selection and page loading."
        activation?.cancel()
        activation = Task { [weak self] in
            for _ in 0..<30 {
                do { try await Task.sleep(for: .milliseconds(150)) } catch { return }
                guard let self, !Task.isCancelled else { return }
                guard let target = NSRunningApplication.runningApplications(withBundleIdentifier: "com.google.Chrome").first(where: { !$0.isTerminated && $0.isFinishedLaunching }) else { continue }
                NSApplication.shared.yieldActivation(to: target)
                _ = target.activate(from: .current, options: [])
                do { try await Task.sleep(for: .milliseconds(100)) } catch { return }
                if target.isActive { self.message = "Chrome opened · " + plan.label + ". Page loading is not verified."; return }
            }
            self?.message = "Chrome received the request, but macOS did not bring it forward. Click Chrome in the Dock to view it."
        }
    }
    func openFromMenu(guest: Bool = false) { do { cancelQueued(); try launch(ChromeRequest(["action": "open", "mode": guest ? "guest" : "default"])) } catch { message = error.orbitMessage } }
    func showProfiles(_ cards: TaskCardStore) {
        do {
            let values = try profiles()
            _ = cards.present(["kind": "note", "title": "Chrome profiles on this Mac", "body": values.isEmpty ? "No local Chrome profiles found. Open Chrome and create a profile first." : values.map { $0.name + " — " + $0.id }.joined(separator: "\n").prefix(1200).description])
        } catch { message = error.orbitMessage }
    }
    /// The system picker grants access to just Local State, not the whole Chrome data folder.
    func allowProfileAccess(_ cards: TaskCardStore? = nil) {
        let panel = NSOpenPanel()
        panel.title = "Allow Chrome profile names"
        panel.message = "Select Chrome’s Local State file. Orbit reads its profile names and IDs to select a browser profile."
        panel.prompt = "Allow"
        panel.canChooseFiles = true; panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false; panel.canCreateDirectories = false
        panel.directoryURL = dataRoot; panel.nameFieldStringValue = "Local State"
        panel.begin { [weak self] response in
            guard response == .OK, let selected = panel.url else { return }
            Task { @MainActor in
                guard let self else { return }
                guard selected.standardizedFileURL.path == self.dataRoot.appendingPathComponent("Local State").standardizedFileURL.path else {
                    self.message = "Select the Local State file inside Library/Application Support/Google/Chrome."; return
                }
                self.grantedProfileFile = selected
                do {
                    let scoped = selected.startAccessingSecurityScopedResource()
                    defer { if scoped { selected.stopAccessingSecurityScopedResource() } }
                    do {
                        let bookmark = try selected.bookmarkData(options: [.withSecurityScope, .securityScopeAllowOnlyReadAccess], includingResourceValuesForKeys: nil, relativeTo: nil)
                        UserDefaults.standard.set(bookmark, forKey: self.bookmarkKey); UserDefaults.standard.set(true, forKey: self.bookmarkKey + ".scoped")
                    } catch {
                        // A nonsandboxed local build may supply only implicit file access.
                        if let bookmark = try? selected.bookmarkData(options: [.minimalBookmark], includingResourceValuesForKeys: nil, relativeTo: nil) {
                            UserDefaults.standard.set(bookmark, forKey: self.bookmarkKey); UserDefaults.standard.set(false, forKey: self.bookmarkKey + ".scoped")
                        }
                    }
                    _ = try self.profiles()
                    self.needsProfileAccess = false; self.message = "Chrome profile names are available. Ask Orbit to list or open a profile."
                    if let cards { self.showProfiles(cards) }
                } catch { self.message = error.orbitMessage }
            }
        }
    }
    func cancelQueued() { queued = nil; readyAt = nil }
    func reset() { cancelQueued(); activation?.cancel(); activation = nil; lastTarget = nil; message = "" }
    #if DEBUG
    /// Checks actual local metadata and bundled SDK declaration without opening Chrome or using AI/mic.
    static func checkConfiguration() throws -> Int {
        _ = try BrowserTool.load()
        let browser = ChromeActions()
        guard browser.chrome != nil else { throw ChromeRequest.failure("Google Chrome is not installed on this Mac.") }
        let values = try browser.profiles()
        if let first = values.first {
            let result = browser.tool(["action": "new_tab", "mode": "profile", "profile": first.id, "url": "https://example.com"])
            guard result["status"] as? String == "opening" else { throw ChromeRequest.failure("Local profile could not be queued.") }
            browser.cancelQueued()
        }
        let guest = browser.tool(["action": "new_tab", "mode": "guest"])
        guard guest["status"] as? String == "opening" else { throw ChromeRequest.failure("Guest could not be queued.") }
        browser.cancelQueued()
        guard NSWorkspace.shared.urlForApplication(toOpen: URL(string: "orbit-browser://chrome")!)?.standardizedFileURL == Bundle.main.bundleURL.standardizedFileURL else { throw ChromeRequest.failure("The Orbit browser handoff is not registered to this app bundle.") }
        return values.count
    }
    #endif
}
#endif
