#if os(macOS)
import Combine
import SwiftUI
import AppKit

@main
enum OrbitLauncher {
    @MainActor static func main() async {
        #if DEBUG
        if CommandLine.arguments.contains("--check-browser") {
            do { let count = try ChromeActions.checkConfiguration(); print("ORBIT_BROWSER_NATIVE_CHECK success: bundled tool, Chrome discovery, \(count) local profile(s), Guest/profile queue validation, and OS handoff registration passed; nothing opened, microphone off.") }
            catch { print("ORBIT_BROWSER_NATIVE_CHECK failure: \(error.localizedDescription)"); exit(1) }
            return
        }
        if CommandLine.arguments.contains("--check-settings") {
            // Renders the Settings panel offscreen to ORBIT_STAGE_PNG (default /tmp/orbit-settings.png); no account, no network.
            OrbitTypography.register(); OrbitRender.flat = true
            let view = ZStack { OrbitGlassBackdrop(); OrbitSettingsView(email: "you@example.com", voice: VoiceSession(), reminders: ReminderStore(), screen: ScreenAwareness.shared, browser: ChromeActions.shared, setUp: {}, hybrid: HybridSettingState(), allowChromeProfiles: {}, close: {}).frame(height: 1500).padding(30) }.frame(width: 560, height: 1560).environment(\.colorScheme, .dark)
            let renderer = ImageRenderer(content: view)
            let path = ProcessInfo.processInfo.environment["ORBIT_STAGE_PNG"] ?? "/tmp/orbit-settings.png"
            if let image = renderer.nsImage, let tiff = image.tiffRepresentation, let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) { try? png.write(to: URL(fileURLWithPath: path)); print("ORBIT_SETTINGS_RENDER success: \(path)") } else { print("ORBIT_SETTINGS_RENDER failure"); exit(1) }
            exit(0)
        }
        if CommandLine.arguments.contains("--check-stage") {
            // Renders the real card stage offscreen at 1440×800 with N notes (default 5) and reports each placed card.
            OrbitTypography.register()
            let cards = TaskCardStore(), count = Int(ProcessInfo.processInfo.environment["ORBIT_STAGE_CARDS"] ?? "") ?? 5
            cards.setStage(width: 1440, height: 800)
            let notion = NotionStore(), github = GitHubStore(), workspace = WorkspaceStore()
            if ProcessInfo.processInfo.environment["ORBIT_STAGE_SAMPLE"] == "accounts" {
                #if DEBUG
                // The account cards from the design review, with fixed sample state (no network).
                notion.previewStatus(["configured": true, "message": "Choose a Notion workspace for the task.", "connections": [["id": "n1", "label": "Test Space", "workspaceName": "Nihal Kumar’s Space", "userName": "Nihal Kumar", "status": "connected", "readOnly": false]]])
                notion.select("n1")
                github.previewStatus(["configured": false, "message": "GitHub isn’t set up on this Orbit server yet. Add the GitHub App settings to connect accounts.", "connections": []])
                workspace.previewStatus(["configured": false, "message": "Google services aren’t set up for this Orbit installation yet. Add the server configuration to connect accounts.", "connections": []])
                #endif
                cards.recordNotion(["connections": []]); cards.recordGitHub(["connections": []]); cards.recordWorkspace(["connections": []])
                _ = cards.present(["kind": "checklist", "title": "Launch prep", "body": "Before Friday's release.", "items": ["Freeze the API", "Record the demo", "Write release notes"]])
            } else if ProcessInfo.processInfo.environment["ORBIT_STAGE_SAMPLE"] == "richtext" {
                // Rich text cards built from the recorded cases in shared/fixtures/rich-text.json (spec: rich-text §6); no network, no account.
                OrbitRender.flat = true
                func fixture() -> [[String: Any]] {
                    var roots: [URL] = []
                    if let path = ProcessInfo.processInfo.environment["ORBIT_RICH_TEXT_FIXTURE"] { roots.append(URL(fileURLWithPath: path)) }
                    for start in [Bundle.main.executableURL, URL(fileURLWithPath: FileManager.default.currentDirectoryPath)].compactMap({ $0 }) {
                        var directory = start
                        for _ in 0..<10 { directory.deleteLastPathComponent(); roots.append(directory.appendingPathComponent("shared/fixtures/rich-text.json")) }
                    }
                    for url in roots { if let data = try? Data(contentsOf: url), let root = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any], let cases = root["cases"] as? [[String: Any]] { return cases } }
                    return []
                }
                let cases = fixture()
                func doc(_ name: String) -> [String: Any] { cases.first { $0["name"] as? String == name }?["doc"] as? [String: Any] ?? [:] }
                cards.recordNotion(["card": ["kind": "notion_page", "title": "Launch plan", "path": ["Engineering"], "lastEdited": "2 Dec", "url": "https://www.notion.so/launch", "doc": doc("Notion page envelope"), "comments": []]])
                cards.recordGoogle(kind: "mail_thread", title: "Q3 report", data: ["kind": "mail_thread", "messages": [["messageId": "m1", "subject": "Q3 report", "from": ["name": "Bob", "email": "bob@example.com"], "to": [["name": "Ada", "email": "ada@example.com"]], "date": "2026-12-01T09:30:00Z", "text": "Hi Ada, the report is ready.", "doc": doc("email HTML"), "attachments": []]]])
                cards.recordGitHub(["card": ["kind": "github_item", "itemKind": "issue", "repo": "ada/site", "state": "open", "author": "ada", "title": "Fix the build", "number": 12, "url": "https://github.com/ada/site/issues/12", "body": "Thanks @ada", "bodyDoc": doc("GitHub: mentions, issues, soft breaks"), "labels": ["bug"], "comments": [["author": "bob", "body": "Looks good", "doc": doc("quote, code, rule, table, image")]]]])
                _ = cards.present(["kind": "note", "title": "Standup", "body": "## Today\n- **Ship** the beta to `Ada`\n- [x] Write the spec\n- [ ] Record the demo\n\n> Remember: freeze the API first.\n\nSee [the plan](https://example.com/plan) or https://example.com/docs."])
            } else if ProcessInfo.processInfo.environment["ORBIT_STAGE_SAMPLE"] == "lists" {
                let repos = ["se-project-analysis", "ModelMesh", "ResearchHub", "Image-Classification", "SE-TAship-Materials", "organizer-v2"]
                cards.recordGitHub(["card": ["kind": "github_list", "intent": "search", "items": repos.map { ["title": "nk-droid/\($0)", "repo": "nk-droid/\($0)", "url": "https://github.com/nk-droid/\($0)"] }]])
                cards.recordNotion(["card": ["kind": "notion_list", "intent": "all_pages", "items": [["id": "a", "title": "Launch plan", "url": "https://www.notion.so/a", "section": "Private"], ["id": "b", "title": "Reading list", "url": "https://www.notion.so/b", "section": "Created by you", "path": ["Engineering"]]]]])
                _ = cards.present(["kind": "note", "title": "Browser actions", "body": "Allow clicks on this site · Let Orbit see this browser · Open this page in Chrome · Stop browsing"])
            } else {
                for i in 1...count { _ = cards.present(["kind": "note", "title": "Card \(i)", "body": "Body of card \(i)"]) }
            }
            let shown = cards.cards.count
            let view = ZStack { OrbitGlassBackdrop(); TaskCardsView(store: cards, reminders: ReminderStore(), workspace: workspace, stopVoice: {}, notion: notion, github: github, stage: true, scrolls: false) }.frame(width: 1440, height: 800).environment(\.colorScheme, .dark)
            let renderer = ImageRenderer(content: view)
            let path = ProcessInfo.processInfo.environment["ORBIT_STAGE_PNG"] ?? "/tmp/orbit-stage.png"
            if let image = renderer.nsImage, let tiff = image.tiffRepresentation, let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) { try? png.write(to: URL(fileURLWithPath: path)) }
            let placed = cards.layoutState.placements.filter { $0.rect != nil }
            print("ORBIT_STAGE_CHECK \(placed.count == shown ? "success" : "failure"): \(cards.cards.count) cards, \(placed.count) placed, class \(cards.layoutState.cls); " + placed.map { "\($0.id.prefix(8)) \($0.rect!.x),\($0.rect!.y) \($0.rect!.w)x\($0.rect!.h)" }.joined(separator: "; ") + "; image \(path)")
            exit(placed.count == shown ? 0 : 1)
        }
        if CommandLine.arguments.contains("--preview-design") { OrbitTypography.register(); OrbitDesignPreviewApp.main(); return }
        if CommandLine.arguments.contains("--check-chart") {
            do { let bytes = try await VoiceSession.checkTypedInput(showChart: true); print("ORBIT_CHART_CHECK success: real Gemini Live generated a validated chart with the requested numbers and \(bytes) PCM bytes; microphone off, playback muted, no external actions.") }
            catch { print("ORBIT_CHART_CHECK failure: \(error.localizedDescription)"); exit(1) }
            return
        }
        if CommandLine.arguments.contains("--check-cards") {
            do { let bytes = try await VoiceSession.checkTypedInput(showCard: true); print("ORBIT_CARDS_CHECK success: the native Live controller displayed a validated checklist and received \(bytes) PCM bytes with capture off and playback muted.") }
            catch { print("ORBIT_CARDS_CHECK failure: \(error.localizedDescription)"); exit(1) }
            return
        }
        if CommandLine.arguments.contains("--check-many-charts") {
            do { let bytes = try await VoiceSession.checkTypedInput(manyCharts: 10); print("ORBIT_MANY_CHARTS_CHECK success: real Gemini Live showed 10 chart cards from one typed request and \(bytes) PCM bytes; microphone off, playback muted.") }
            catch { print("ORBIT_MANY_CHARTS_CHECK failure: \(error.localizedDescription)"); exit(1) }
            return
        }
        if CommandLine.arguments.contains("--check-sustained") {
            do { let bytes = try await VoiceSession.checkTypedInput(sustained: true); print("ORBIT_SUSTAINED_CHECK success: sustained speech completed with its final word and \(bytes) PCM bytes through the native buffered player; microphone off, playback muted.") }
            catch { print("ORBIT_SUSTAINED_CHECK failure: \(error.localizedDescription)"); exit(1) }
            return
        }
        if CommandLine.arguments.contains("--check-prompt-voice") {
            do { let result = try await CloudPromptVoice.check(); print("ORBIT_PROMPT_VOICE_CHECK success: Firebase AI Logic TTS returned \(result.bytes) bytes (\(String(format: "%.1f", result.seconds)) s) of the account greeting in Orbit's voice; nothing played, microphone off.") }
            catch { print("ORBIT_PROMPT_VOICE_CHECK failure: \(error.localizedDescription)"); exit(1) }
            return
        }
        if CommandLine.arguments.contains("--check-typed") {
            do { let bytes = try await VoiceSession.checkTypedInput(); print("ORBIT_TYPED_CHECK success: typed input from idle received \(bytes) PCM bytes and a transcript, with microphone capture off; playback muted.") }
            catch { print("ORBIT_TYPED_CHECK failure: \(error.localizedDescription)"); exit(1) }
            return
        }
        if CommandLine.arguments.contains("--check-auth") {
            do { try await AccountStore.checkAuthentication(); print("ORBIT_AUTH_CHECK success: signup, signin, email verification, password reset, refresh, signout, and app-owned keychain storage passed.") }
            catch { print("ORBIT_AUTH_CHECK failure: \(error.localizedDescription)"); exit(1) }
            return
        }
        if CommandLine.arguments.contains("--check-audio") {
            do {
                let report = try await LiveAudioIO.checkHardware()
                print("ORBIT_AUDIO_CHECK success: captured \(report.frames) frames / \(report.bytes) PCM bytes, peak=\(report.peak); audio discarded locally.")
            } catch {
                print("ORBIT_AUDIO_CHECK failure: \(error.localizedDescription)")
                exit(1)
            }
            return
        }
        if CommandLine.arguments.contains("--check-voice") {
            do {
                let bytes = try await VoiceSession.checkConnection()
                print("ORBIT_VOICE_CHECK success: received \(bytes) bytes of PCM audio from the native Live SDK.")
            } catch {
                // The runner captures SDK logs privately and prints only this result.
                print("ORBIT_VOICE_CHECK failure: \(error.localizedDescription)")
                exit(1)
            }
            return
        }
        #endif
        OrbitTypography.register()
        OrbitApp.main()
    }
}

struct OrbitApp: App {
    @NSApplicationDelegateAdaptor(OrbitAppDelegate.self) private var delegate
    @StateObject private var account = AccountStore()
    @StateObject private var reminders = ReminderStore()
    @StateObject private var browser = ChromeActions.shared
    @StateObject private var screen = ScreenAwareness.shared
    @StateObject private var browserAlerts = BrowserAlerts()
    var body: some Scene {
        WindowGroup("Orbit") {
            AccountGate(account: account) { OrbitWorkspace(account: account, reminders: reminders, browser: browser, screen: screen).id(account.user?.id) }
                .onOpenURL { url in
                    Task { @MainActor in
                    do {
                        for _ in 0..<100 { if !account.restoring { break }; try await Task.sleep(for: .milliseconds(100)) }
                        guard account.user?.emailVerified == true else { throw ChromeRequest.failure("Sign in to the Mac Orbit app, then tap the browser request in Orbit web again.") }
                        let request = try ChromeRequest.fromHandoff(url)
                        browser.cancelQueued()
                        // External links are reviewed locally before executing, including the resolved profile.
                        browserAlerts.request = request
                    } catch { browserAlerts.error = error.orbitMessage }
                    }
                }
                .sheet(isPresented: Binding(get: { browserAlerts.request != nil }, set: { if !$0 { browserAlerts.request = nil } })) {
                    VStack(alignment: .leading, spacing: 18) {
                        Text("Open Chrome from Orbit web?").font(.headline)
                        if let request = browserAlerts.request {
                            Text((try? browser.describe(request)) ?? "Chrome target unavailable. Cancel and ask Orbit to list Chrome profiles.").textSelection(.enabled)
                            Text("Only continue if you requested this browser action.").foregroundStyle(.secondary)
                            HStack { Button("Cancel") { browserAlerts.request = nil }; Button("Continue") {
                                do {
                                    guard account.user?.emailVerified == true else { throw ChromeRequest.failure("Sign in to Orbit first.") }
                                    if request.action == "profiles" { browserAlerts.profileListRequested = UUID() }
                                    else { try browser.launch(request) }
                                } catch { browserAlerts.error = error.orbitMessage }
                                browserAlerts.request = nil
                            }.keyboardShortcut(.defaultAction).orbitPrimary() }
                        }
                    }.padding(28).frame(width: 470).orbitButtons()
                }
                .alert("Chrome request", isPresented: Binding(get: { !browserAlerts.error.isEmpty }, set: { if !$0 { browserAlerts.error = "" } })) { Button("OK") { browserAlerts.error = "" } } message: { Text(browserAlerts.error) }
                .onChange(of: browserAlerts.profileListRequested) { NotificationCenter.default.post(name: .init("OrbitShowChromeProfiles"), object: nil) }
                .onChange(of: account.user?.id) { browser.reset(); browserAlerts.request = nil }
                .preferredColorScheme(.dark)
                .font(OrbitTypography.body())
                .foregroundStyle(OrbitGlassDesign.color("ink"))
                .tint(OrbitGlassDesign.color("accent"))
                .orbitButtons()
                .task(id: "\(account.restoring)-\(account.user?.id ?? "")-\(account.user?.emailVerified ?? false)") { screen.activate(account.user?.emailVerified == true ? account.user?.id : nil); await reminders.activate(account) }
                .onReceive(NotificationCenter.default.publisher(for: .NSSystemTimeZoneDidChange)) { _ in reminders.refreshDeviceTime() }
                .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in reminders.refreshDeviceTime() }
        }
        .defaultSize(width: 1100, height: 760)
        .commands {
            // Single-card commands act on the maximized card, otherwise the newest visible card.
            CommandGroup(replacing: .appSettings) {
                Button("Settings…") { NotificationCenter.default.post(name: .init("OrbitPanel"), object: "settings") }.keyboardShortcut(",", modifiers: .command)
            }
            CommandGroup(after: .toolbar) {
                Button("Conversation") { NotificationCenter.default.post(name: .init("OrbitPanel"), object: "conversation") }
            }
            CommandMenu("Cards") {
                ForEach([("Minimize Card", "minimize"), ("Maximize Card", "maximize"), ("Restore Card Size", "restoreSize"), ("Close Card", "close")], id: \.1) { item in
                    Button(item.0) { NotificationCenter.default.post(name: .init("OrbitCardCommand"), object: item.1) }
                }
                Divider()
                ForEach([("Minimize All", "minimizeAll"), ("Restore All", "restoreAll"), ("Close All", "closeAll")], id: \.1) { item in
                    Button(item.0) { NotificationCenter.default.post(name: .init("OrbitCardCommand"), object: item.1) }
                }
            }
        }
    }
}

@MainActor private final class OrbitAppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) { installDockIcon() }
    func applicationDidBecomeActive(_ notification: Notification) { installDockIcon() }
    private func installDockIcon() {
        // Icon Services can retain the generic development-app icon across ad-hoc
        // rebuilds and appearance changes. Give the Dock tile our full-color asset.
        guard let url = Bundle.main.url(forResource: "Orbit", withExtension: "icns"),
              let icon = NSImage(contentsOf: url), icon.isValid else { return }
        icon.isTemplate = false
        NSApplication.shared.applicationIconImage = icon
    }
}

@MainActor private final class BrowserAlerts: ObservableObject {
    @Published var request: ChromeRequest?
    @Published var error = ""
    @Published var profileListRequested = UUID()
}
#endif
