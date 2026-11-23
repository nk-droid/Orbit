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
            let view = ZStack { OrbitGlassBackdrop(); OrbitSettingsView(email: "you@example.com", voice: VoiceSession(), reminders: ReminderStore(), screen: ScreenAwareness.shared, browser: ChromeActions.shared, setUp: {}, allowChromeProfiles: {}, close: {}).frame(height: 1500).padding(30) }.frame(width: 560, height: 1560).environment(\.colorScheme, .dark)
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
                    } catch { browserAlerts.error = error.localizedDescription }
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
                                } catch { browserAlerts.error = error.localizedDescription }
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

@MainActor private final class GooglePanels: ObservableObject {
    @Published var record = SessionRecord()
    @Published var panel: String?
}

@MainActor private final class WorkspaceModel: ObservableObject {
    let windowID = UUID()
    @Published var input = ""
    @Published var notice = ""
    @Published var setupLoaded = false
}

@MainActor private struct OrbitWorkspace: View {
    @ObservedObject var account: AccountStore
    @ObservedObject var reminders: ReminderStore
    @ObservedObject var browser: ChromeActions
    @ObservedObject var screen: ScreenAwareness
    @StateObject private var model = WorkspaceModel()
    @StateObject private var voice = VoiceSession()
    @StateObject private var cards = TaskCardStore()
    @StateObject private var workspace = WorkspaceStore()
    @StateObject private var notion = NotionStore()
    @StateObject private var github = GitHubStore()
    /// One approval group across integrations (spec: parallel-tools §4.5): reviews prepared in one turn, decided together.
    @StateObject private var group = ApprovalGroup()
    @StateObject private var browse = BrowserSessionStore()
    @StateObject private var workflows = WorkflowStore()
    @StateObject private var tasks = TaskStore()
    @StateObject private var setup = SetupStore()
    @StateObject private var maps = MapsStore()
    @StateObject private var devices = DeviceCommandStore()
    @StateObject private var memory = MemoryStore()
    @StateObject private var google = GooglePanels()
    @Environment(\.scenePhase) private var scenePhase
    private var running: Bool { voice.micOn || ["connecting", "working", "speaking"].contains(voice.phase) }
    private var awaiting: Bool { cards.visible.contains { ["pending", "confirmation_required"].contains($0.workspace?["status"] as? String ?? "") || (["notion_review", "github_review", "pending_changes"].contains($0.kind) && $0.status == "pending") } }
    private var displayPhase: String { screen.privateMode ? screen.phase == "analyzing" ? "working" : "approval" : awaiting && ["idle", "standby", "listening"].contains(voice.phase) ? "approval" : voice.phase }
    private var stateLabel: String { screen.privateMode ? "Local screen mode" : displayPhase == "approval" ? "Awaiting review" : voice.phase == "error" ? "Needs attention" : voice.phase.capitalized }
    var body: some View {
        Group {
        if !model.setupLoaded { ProgressView("Preparing Orbit…").frame(maxWidth: .infinity, maxHeight: .infinity) }
        else if setup.progress.active {
            OnboardingView(name: account.user?.name ?? "", store: setup, workspace: workspace, reminders: reminders, voice: voice, screen: screen, cards: cards, input: $model.input, notice: model.notice, onVoice: talkThroughSetup, onSend: sendTyped,
                onSignOut: { if reminders.maySignOut(), tasks.maySignOut() { screen.stop(); voice.reset(); account.perform { await browse.closeForSignOut(); await tasks.signOut(); try account.signOut() } } },
                onLater: { screen.stop(); voice.stop(); setup.choose("dismiss") },
                onLocate: { Task { let result = await maps.locate(); if case .unavailable(let message) = result { model.notice = message } else { model.notice = "Approximate location is on for this session." } } })
        } else {
        GeometryReader { geometry in
            VStack(spacing: 0) {
                toolbar(wide: geometry.size.width >= 720)
                Group {
                    if screen.privateMode { ScrollView { ScreenAwarenessView(screen: screen, stopCloud: voice.stop).padding(28) }.frame(maxWidth: .infinity, maxHeight: .infinity) }
                    else { stageView }
                }.frame(maxWidth: .infinity, maxHeight: .infinity)
                CardUndoView(store: cards)
                TaskCardShelfView(store: cards)
                commandDock(wide: geometry.size.width >= 700)
            }
        }
        }
        }
        .background { OrbitGlassBackdrop() }
        .tint(OrbitGlassDesign.color("accent"))
        .frame(minWidth: 400, minHeight: 520)
        .task {
            workspace.activate(account, cards: cards)
            notion.activate(account, cards: cards)
            github.activate(account, cards: cards)
            voice.notionTool = { [weak notion = notion] args in await notion?.tool(args) ?? ["status": "error", "error": "Notion is unavailable."] }
            group.actions = [.notion: notion.groupActions, .github: github.groupActions, .google: workspace.groupActions]
            notion.group = group; github.group = group; workspace.group = group; voice.group = group
            group.onChange = { [weak cards = cards] view in cards?.recordGroup(view) }
            // The user's own words decide the group's members that accept a spoken answer (Notion); everything else needs a tap.
            voice.userAnswer = { [weak group = group] text, via in await group?.hear(text, via: via) }
            voice.githubTool = { [weak github = github] args in await github?.tool(args) ?? ["status": "error", "error": "GitHub is unavailable."] }
            browse.activate(account, cards: cards)
            voice.browseTool = { [weak browse = browse] args in await browse?.tool(args) ?? ["status": "error", "error": "The Orbit browser is unavailable."] }
            workflows.activate(account, cards: cards)
            tasks.activate(account, cards: cards, reminders: reminders)
            maps.activate(account, cards: cards)
            devices.activate(tasks: tasks, cards: cards)
            memory.activate(tasks: tasks, cards: cards)
            voice.memoryOn = { [weak memory = memory] in memory?.on == true }
            voice.memoryPrepare = { [weak memory = memory] in await memory?.prepare() ?? MemoryPlan() }
            voice.memoryTool = { [weak memory = memory] args in await memory?.tool(args) ?? ["status": "error", "error": "Sign in to use memory."] }
            voice.onResumptionHandle = { [weak memory = memory] handle in memory?.rememberHandle(handle) }
            voice.onDropHandle = { [weak memory = memory] in memory?.dropHandle() }
            voice.onTypedText = { text in google.record.typed(text) }
            voice.onReplay = { plan in google.record.replay(plan.turns.map { (role: $0["role"] as? String ?? "user", text: $0["text"] as? String ?? "", device: ($0["device"] as? [String: Any])?["displayName"] as? String) }, line: plan.from ?? "Continued on this device") }
            voice.deviceTool = { [weak devices = devices] args in await devices?.tool(args) ?? ["status": "error", "error": "Your other devices are unavailable."] }
            voice.mapsTool = { [weak maps = maps] args in await maps?.tool(args) ?? ["status": "error", "error": "Google Maps is unavailable."] }
            voice.onInputText = { text in google.record.input(text) }
            voice.onOutputText = { text in google.record.output(text) }
            voice.onTurnEnd = { [weak memory = memory] in google.record.endTurn(); memory?.record(google.record.entries) }
            voice.onCardShown = { title in google.record.card(title) }
            // Memory: upload what's left and pause before the transcript is cleared, so another device can continue.
            voice.onSessionEnd = { [weak memory = memory] in memory?.end(google.record.entries); google.record.clear(); maps.endSession() }
            voice.taskTool = { [weak tasks = tasks] args in await tasks?.tool(args) ?? ["status": "error", "error": "Tasks are unavailable."] }
            voice.workflowTool = { [weak workflows = workflows] args in await workflows?.tool(args) ?? ["status": "error", "error": "Saved workflows are unavailable."] }
            voice.onToolResult = { [weak workflows = workflows] name, args, result in workflows?.report(name, args, result) }
            setup.activate(account.user?.id)
            setup.readiness = { [weak workspace = workspace, weak reminders = reminders, weak voice = voice, weak screen = screen] in
                ["googleConfigured": workspace?.status["configured"] as? Bool as Any? ?? NSNull(), "googleConnections": workspace?.connections.count ?? 0,
                 "googleServices": Array(Set(workspace?.connections.flatMap { $0["services"] as? [String] ?? [] } ?? [])),
                 "notificationsEnabled": reminders?.alertsEnabled == true, "voiceEnabled": voice?.micOn == true, "screenReady": screen?.ready == true && screen?.approved == true]
            }
            voice.setupTool = { [weak setup = setup, weak workspace = workspace] args in
                guard let setup else { return ["status": "error", "error": "This setup workspace has closed."] }
                let result = setup.tool(args)
                if result["status"] as? String == "connect_requested" {
                    return await workspace?.connectForSetup(setup.progress.services) ?? ["status": "error", "error": "Google account connections are unavailable."]
                }
                return result
            }
            voice.setupContext = { [weak setup = setup] in setup?.context() ?? "" }
            model.setupLoaded = true
        }
        .onAppear { screen.attachWindow(model.windowID) }
        .onDisappear { voice.stop(); screen.detachWindow(model.windowID); workspace.stop(); notion.stop(); github.stop(); browse.stop(); workflows.stop(); tasks.stop(); devices.stop() }
        .onReceive(NotificationCenter.default.publisher(for: .init("OrbitShowChromeProfiles"))) { _ in browser.showProfiles(cards) }
        .onReceive(NotificationCenter.default.publisher(for: .init("OrbitPanel"))) { note in if note.object as? String == "settings" { memory.filter = "" }; google.panel = note.object as? String }
        .sheet(isPresented: Binding(get: { google.panel != nil }, set: { if !$0 { google.panel = nil } })) {
            Group {
            if google.panel == "conversation" { ConversationPanelView(record: google.record, memory: memory) { google.panel = nil } }
            else if google.panel == "settings" {
                OrbitSettingsView(email: account.user?.email ?? "", voice: voice, reminders: reminders, screen: screen, browser: browser,
                    setUp: { google.panel = nil; setup.restart() }, allowChromeProfiles: { voice.stop(); browser.allowProfileAccess(cards) }, close: { google.panel = nil }, memory: memory)
            } else { AboutGoogleView { google.panel = nil } }
            }.orbitButtons()
        }
        .onReceive(NotificationCenter.default.publisher(for: .init("OrbitCardCommand"))) { note in
            // Cards menu: single-card commands act on the maximized card, otherwise the newest visible card.
            guard let command = note.object as? String else { return }
            let target = cards.maximizedId ?? cards.visible.last?.id
            switch command {
            case "minimize": if let target { cards.minimize(target) }
            case "maximize": if let target { cards.maximize(target) }
            case "restoreSize": cards.unmaximize()
            case "close": if let target { cards.dismiss(target) }
            case "minimizeAll": cards.minimizeAll()
            case "restoreAll": cards.restoreAll()
            case "closeAll": cards.closeAll()
            default: break
            }
        }
        .onChange(of: account.user?.id) { voice.reset(); cards.clear(); model.input = ""; model.notice = "" ; google.record.clear(); maps.endSession() }
        .onChange(of: account.user?.emailVerified) { voice.reset() }
        .onChange(of: scenePhase) { tasks.setVisible(scenePhase == .active); devices.setVisible(scenePhase == .active); if scenePhase == .background { voice.stop() } }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didHideNotification)) { _ in voice.stop() }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.willSleepNotification)) { _ in voice.stop(); screen.sourceLost() }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.sessionDidResignActiveNotification)) { _ in voice.stop(); screen.sourceLost() }
        .onReceive(NotificationCenter.default.publisher(for: .init("OrbitOpenReminders"))) { notification in
            if let id = notification.object as? String, let item = reminders.items.first(where: { $0.id == id }) { model.notice = "Reminder: \(item.title) — \(item.dueLabel)" }
            else { model.notice = "Ask Orbit about your reminders." }
        }
    }
    /// The orb and the cards share one stage: cards pop out of the logo into their slots (spec: card-layout).
    private var stageView: some View {
        GeometryReader { geometry in
            let layout = cards.layoutState, orb = layout.orb, size = CGFloat(orb.size)
            let tall = CGFloat(layout.contentHeight) > geometry.size.height
            ScrollView(tall ? .vertical : []) {
                ZStack(alignment: .topLeading) {
                    Color.clear.frame(width: geometry.size.width, height: max(geometry.size.height, CGFloat(layout.contentHeight)))
                    stageText(layout, stageWidth: geometry.size.width).zIndex(0)
                    Button(action: toggleVoice) { OrbitPresence(phase: displayPhase).frame(width: size, height: size) }
                        .buttonStyle(.plain).accessibilityLabel(running ? "Stop Orbit and turn off microphone" : "Talk to Orbit").help(running ? "Stop conversation" : "Talk to Orbit")
                        .position(x: CGFloat(orb.x), y: CGFloat(orb.y)).zIndex(0.5)
                    TaskCardsView(store: cards, reminders: reminders, workspace: workspace, stopVoice: voice.stop, notion: notion, github: github, group: group, browse: browse, workflows: workflows, tasks: tasks, onSources: { google.panel = "about" }, devices: devices, memory: memory, onMemoryContinue: { yes in Task { voice.applyReplay(await memory.choose(yes)) } }, onMemoryReview: { memory.filter = "learned"; google.panel = "settings"; Task { try? await memory.refresh() } }, stage: true).zIndex(1)
                }.frame(width: geometry.size.width)
            }
            .animation(.easeInOut(duration: 0.3), value: orb)
            .onChange(of: geometry.size, initial: true) { cards.setStage(width: Int(geometry.size.width.rounded()), height: Int(geometry.size.height.rounded())) }
        }
    }
    /// State, reply and notices under the orb; one line beside it while the orb is docked.
    @ViewBuilder private func stageText(_ layout: LayoutState, stageWidth: CGFloat) -> some View {
        let orb = layout.orb, label = Text(stateLabel.uppercased()).font(OrbitTypography.title(orb.mode == "center" ? 13 : 11)).tracking(3).foregroundStyle(OrbitGlassDesign.color(displayPhase == "approval" ? "warm" : displayPhase == "error" ? "alert" : "accent"))
        if orb.mode == "docked" {
            let left = CGFloat(orb.x) + CGFloat(orb.size) / 2 + 14, room = max(40, min(360, stageWidth - left - 12))
            HStack(spacing: 10) {
                label
                Text(voice.error ?? account.error ?? voice.reply).font(OrbitTypography.body(12)).foregroundStyle(.secondary).lineLimit(1)
            }.frame(width: room, alignment: .leading).position(x: left + room / 2, y: CGFloat(orb.y))
        } else {
            let width = CGFloat(layout.zone.w), top = CGFloat(orb.y) + CGFloat(orb.size) / 2 + 8
            ScrollView {
                VStack(spacing: 10) {
                    label
                    if let error = voice.error ?? account.error { Text(error).foregroundStyle(OrbitGlassDesign.color("alert")).font(OrbitTypography.body()).textSelection(.enabled) }
                    else if !voice.reply.isEmpty { LightTextView(text: voice.reply).frame(maxWidth: 560) }
                    else if cards.cards.isEmpty { Text("Type a thought. Or tap Orbit to talk.").font(OrbitTypography.body(13)).foregroundStyle(.secondary) }
                    if browser.needsProfileAccess { Button("Allow Chrome profile access…") { voice.stop(); browser.allowProfileAccess(cards) }.controlSize(.small) }
                    if !browser.message.isEmpty { Text(browser.message).font(OrbitTypography.body(11)).foregroundStyle(.secondary).textSelection(.enabled) }
                    if !model.notice.isEmpty || !reminders.message.isEmpty { Text(model.notice.isEmpty ? reminders.message : model.notice).font(OrbitTypography.body(11)).foregroundStyle(.secondary).multilineTextAlignment(.center).textSelection(.enabled) }
                    if let conflict = reminders.queue.first(where: { $0.error != nil }) {
                        Text(conflict.error ?? "A saved change needs review.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert"))
                        Button("Use latest saved version") { do { try reminders.discard(conflict.id) } catch { model.notice = error.localizedDescription } }.controlSize(.small)
                    }
                }.frame(maxWidth: .infinity)
            }.frame(width: width, height: max(60, CGFloat(layout.zone.h) - CGFloat(orb.size))).position(x: CGFloat(orb.x), y: top + max(60, CGFloat(layout.zone.h) - CGFloat(orb.size)) / 2)
        }
    }
    private func toolbar(wide: Bool) -> some View {
        HStack(spacing: 18) {
            HStack(spacing: 12) { OrbitLogo().frame(width: 26, height: 26); Text("ORBIT").font(OrbitTypography.title(12)).tracking(2.4) }
            Spacer()
            if wide {
            HStack(spacing: 7) {
                Circle().fill(OrbitGlassDesign.color(displayPhase == "approval" ? "warm" : "accent")).frame(width: 5, height: 5)
                Text("VOICE").foregroundStyle(.secondary)
                Text(stateLabel.uppercased())
            }.font(OrbitTypography.mono(9))
            }
            TimelineView(.periodic(from: .now, by: 30)) { context in
                Text((wide ? context.date.formatted(.dateTime.day().month(.abbreviated)) + "   " : "") + context.date.formatted(date: .omitted, time: .shortened)).font(OrbitTypography.mono(10)).foregroundStyle(.secondary)
            }
            Button { Task { await workspace.refresh(show: true) } } label: { Image(systemName: "slider.horizontal.3").frame(width: 26, height: 30) }.buttonStyle(.plain).foregroundStyle(.secondary).accessibilityLabel("Google accounts and tasks")
            Menu {
                Text(account.user?.email ?? "Orbit account")
                Button("Settings…") { memory.filter = ""; google.panel = "settings" }.keyboardShortcut(",", modifiers: .command)
                Section("Open") {
                    Button("Google accounts and tasks") { Task { await workspace.refresh(show: true) } }
                    Button("Notion workspaces") { Task { await notion.refresh(show: true) } }
                    Button("GitHub accounts") { Task { await github.refresh(show: true) } }
                    Button("Saved workflows") { workflows.show() }
                    Button("Orbit browser") { Task { await browse.refresh(show: true) } }
                    Button("Conversation") { google.panel = "conversation" }
                }
                Section("Screen") {
                    Button("See my screen") { _ = screen.tool(["action": "snapshot"]) }
                    Button("Watch my screen") { _ = screen.tool(["action": "stream"]) }
                    if screen.approved { Button("Stop screen access", action: screen.stop) }
                }
                Section("Chrome") {
                    Button("Open Chrome") { browser.openFromMenu() }
                    Button("Open Chrome as Guest") { browser.openFromMenu(guest: true) }
                    Button("Chrome profiles") { browser.showProfiles(cards) }
                }
                if voice.active { Divider(); Button("End conversation") { voice.stop() } }
                Divider()
                Button("Sign out") { if reminders.maySignOut(), tasks.maySignOut() { screen.stop(); voice.reset(); account.perform { await browse.closeForSignOut(); await tasks.signOut(); try account.signOut() } } }
            } label: {
                Text(String((account.user?.email ?? "O").prefix(1)).uppercased()).font(OrbitTypography.mono(10)).frame(width: 28, height: 28).overlay(Circle().stroke(OrbitGlassDesign.color("accent").opacity(0.5), lineWidth: 1))
            }.menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize().accessibilityLabel("Account and controls")
        }.padding(.horizontal, 22).frame(height: 54).overlay(alignment: .bottom) { Rectangle().fill(OrbitGlassDesign.color("muted").opacity(0.16)).frame(height: 1) }
    }
    private func commandDock(wide: Bool) -> some View {
        HStack(spacing: 17) {
            if wide {
                OrbitPresence(phase: displayPhase, small: true).frame(width: 46, height: 46)
                VStack(alignment: .leading, spacing: 5) { Text(stateLabel.uppercased()).font(OrbitTypography.title(11)).tracking(1.5).foregroundStyle(OrbitGlassDesign.color(displayPhase == "approval" ? "warm" : "accent")); Text(voice.microphoneLabel).font(OrbitTypography.body(11)).foregroundStyle(.secondary) }.frame(width: 144, alignment: .leading)
            }
            HStack(spacing: 8) {
                TextField("Type to Orbit, or just say it…", text: $model.input).disabled(screen.privateMode).font(OrbitTypography.body()).textFieldStyle(.plain).onSubmit(sendTyped).accessibilityLabel("Message Orbit")
                Button(action: toggleVoice) { Image(systemName: voice.micOn ? "mic.slash" : "mic").frame(width: 34, height: 34) }.buttonStyle(.plain).foregroundStyle(OrbitGlassDesign.color(voice.micOn ? "warm" : "accent")).accessibilityLabel(running ? "End conversation" : "Use microphone")
                Button(action: sendTyped) { Image(systemName: "arrow.right").frame(width: 34, height: 34).background(OrbitGlassDesign.color("accent"), in: RoundedRectangle(cornerRadius: 4)).foregroundStyle(OrbitGlassDesign.color("canvas")) }.buttonStyle(.plain).disabled(screen.privateMode || model.input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || voice.busy).accessibilityLabel("Send message")
            }.padding(.leading, 16).padding(.trailing, 6).frame(height: 48).background(OrbitGlassDesign.color("canvas").opacity(0.7), in: RoundedRectangle(cornerRadius: 6)).overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(OrbitGlassDesign.color("accent").opacity(0.28), lineWidth: 1))
        }.padding(.horizontal, 22).padding(.vertical, 13).background(OrbitGlassDesign.color("surface").opacity(0.38)).overlay(alignment: .top) { Rectangle().fill(OrbitGlassDesign.color("muted").opacity(0.16)).frame(height: 1) }
    }
    private func toggleVoice() { guard !screen.privateMode else { return }; if running { voice.stop() } else { voice.start(reminders: reminders, cards: cards, workspace: workspace) { try await account.prepareVoice() } } }
    private func talkThroughSetup() {
        guard !screen.privateMode else { return }
        if voice.micOn { voice.stop() }
        else { voice.start(reminders: reminders, cards: cards, workspace: workspace, greeting: setup.definition?.voiceWelcome) { try await account.prepareVoice() } }
        model.notice = ""
    }
    private func sendTyped() {
        if let mode = ScreenPolicy.intent(model.input) { _ = screen.tool(["action": mode, "question": model.input]); model.input = ""; return }
        guard !screen.privateMode, !voice.busy, !model.input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        let value = model.input
        voice.sendText(value, reminders: reminders, cards: cards, workspace: workspace, accepted: { if model.input == value { model.input = "" }; model.notice = "" },
                       failed: { captureOffline(value) }) { try await account.prepareVoice() }
    }
    /// Offline reminder capture: only after Orbit couldn't connect, and only with Apple's on-device model (hybrid-inference slice 3).
    private func captureOffline(_ value: String) {
        guard let hybrid = try? HybridTaskModel.bundled(), hybrid.isReminderRequest(value) else { return }
        Task {
            do {
                guard let draft = try await OfflineCapture.draft(value) else { model.notice = "Orbit can’t connect right now. Only reminders can be captured offline."; return }
                cards.recordReminderDraft(draft); if model.input == value { model.input = "" }; model.notice = ""
            } catch { model.notice = "Orbit can’t connect right now. \(error.localizedDescription)" }
        }
    }
}
