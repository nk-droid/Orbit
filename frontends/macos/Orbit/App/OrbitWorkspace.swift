import Combine
import SwiftUI

@MainActor final class GooglePanels: ObservableObject {
    @Published var record = SessionRecord()
    @Published var panel: String?
}

@MainActor final class WorkspaceModel: ObservableObject {
    let windowID = UUID()
    @Published var input = ""
    @Published var notice = ""
    @Published var setupLoaded = false
}

/// The signed-in workspace shared by the macOS and iOS apps: every store, the voice wiring, the stage and the panels.
/// The macOS and iOS App types only differ in window, menu and launch code.
@MainActor struct OrbitWorkspace: View {
    @ObservedObject var account: AccountStore
    @ObservedObject var reminders: ReminderStore
    @ObservedObject var browser: ChromeActions
    @ObservedObject var screen: ScreenAwareness
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @StateObject var model = WorkspaceModel()
    @StateObject var voice = VoiceSession()
    @StateObject var cards = TaskCardStore()
    @StateObject var workspace = WorkspaceStore()
    @StateObject var notion = NotionStore()
    @StateObject var github = GitHubStore()
    /// One approval group across integrations (spec: parallel-tools §4.5): reviews prepared in one turn, decided together.
    @StateObject var group = ApprovalGroup()
    @StateObject var browse = BrowserSessionStore()
    @StateObject var workflows = WorkflowStore()
    @StateObject var tasks = TaskStore()
    @StateObject var setup = SetupStore()
    @StateObject var maps = MapsStore()
    @StateObject var devices = DeviceCommandStore()
    @StateObject var memory = MemoryStore()
    @StateObject var google = GooglePanels()
    /// The window's settings for orbit_settings and for spoken or typed controls (docs/features/confirmations.md).
    @StateObject var settingsHost = OrbitSettingsHost()
    @StateObject var hybridSetting = HybridSettingState()
    /// The full reply opened from the docked stage line.
    @State var replyOpen = false
    @Environment(\.scenePhase) var scenePhase
    var running: Bool { voice.micOn || ["connecting", "working", "speaking"].contains(voice.phase) }
    var awaiting: Bool { cards.visible.contains { ["pending", "confirmation_required"].contains($0.workspace?["status"] as? String ?? "") || (["notion_review", "github_review", "pending_changes"].contains($0.kind) && $0.status == "pending") } }
    var displayPhase: String { screen.privateMode ? screen.phase == "analyzing" ? "working" : "approval" : awaiting && ["idle", "standby", "listening"].contains(voice.phase) ? "approval" : voice.phase }
    var stateLabel: String { screen.privateMode ? "Local screen mode" : displayPhase == "approval" ? "Awaiting review" : voice.phase == "error" ? "Needs attention" : voice.phase.capitalized }
    var body: some View {
        Group {
        if !model.setupLoaded { ProgressView("Preparing Orbit…").frame(maxWidth: .infinity, maxHeight: .infinity) }
        else if setup.progress.active {
            OnboardingView(name: account.user?.name ?? "", store: setup, workspace: workspace, reminders: reminders, voice: voice, screen: screen, cards: cards, input: $model.input, notice: model.notice, onVoice: talkThroughSetup, onSend: sendTyped,
                onSignOut: signOut,
                onLater: { screen.stop(); voice.stop(); setup.choose("dismiss") },
                onLocate: { Task { let result = await maps.locate(); if case .unavailable(let message) = result { model.notice = message } else { model.notice = "Approximate location is on for this session." } } })
        } else {
        GeometryReader { geometry in layout(geometry) }
        }
        }
        .background { OrbitGlassBackdrop() }
        .tint(OrbitGlassDesign.color("accent"))
        #if os(macOS)
        .frame(minWidth: 400, minHeight: 520)
        #endif
        .task {
            workspace.activate(account, cards: cards)
            notion.activate(account, cards: cards)
            github.activate(account, cards: cards)
            voice.notionTool = { [weak notion = notion] args in await notion?.tool(args) ?? ["status": "error", "error": "Notion is unavailable."] }
            // Screen access: a spoken or typed yes does what the panel's Allow button does; the OS picker still needs a tap. iOS has no screen awareness and refuses.
            let screenActions = MemberActions(approve: { [weak screen = screen, weak voice = voice] _, _ in try screen?.answerConsent(true, stopCloud: { voice?.stop() }) },
                                              reject: { [weak screen = screen] _, _ in try screen?.answerConsent(false, stopCloud: {}) })
            group.actions = [.notion: notion.groupActions, .github: github.groupActions, .google: workspace.groupActions, .browser: browse.groupActions, .tasks: tasks.groupActions,
                             .workflow: workflows.groupActions, .memory: memory.groupActions, .screen: screenActions]
            notion.group = group; github.group = group; workspace.group = group; voice.group = group
            browse.group = group; workflows.group = group; workflows.browser = browse; tasks.group = group; memory.group = group
            group.onChange = { [weak cards = cards] view in cards?.recordGroup(view) }
            settingsHost.memory = memory; settingsHost.voice = voice; settingsHost.reminders = reminders; settingsHost.browser = browser; settingsHost.screen = screen
            settingsHost.cards = cards; settingsHost.setup = setup; settingsHost.workspace = workspace; settingsHost.notion = notion; settingsHost.github = github
            settingsHost.workflows = workflows; settingsHost.browse = browse; settingsHost.hybrid = hybridSetting
            settingsHost.showPanel = { google.panel = $0 }; settingsHost.signOut = { signOut() }
            settingsHost.activate(group: group) { [weak voice = voice] line in voice?.setNote(line) }
            VoiceControlRegistry.shared.provide(owner: "settings:\(model.windowID.uuidString)") { [weak settingsHost = settingsHost, weak voice = voice] in
                settingsHost?.controls { line in voice?.setNote(line) } ?? []
            }
            voice.settingsTool = { [weak settingsHost = settingsHost] args in await settingsHost?.tool?.tool(args) ?? ["status": "error", "error": "Settings are unavailable."] }
            // The user's own words (speech transcript or typed message, never the model's) answer the assistant's question for every kind of review,
            // and run card commands ("approve all", "undo", "shorter", "continue"). A status line says when an answer decided nothing.
            let router = ConfirmationRouter(group: group, cards: cards, voice: voice)
            voice.userAnswer = { text, via in await router.heard(text, via: via) }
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
        .onDisappear { VoiceControlRegistry.shared.withdraw(owner: "settings:\(model.windowID.uuidString)"); voice.stop(); screen.detachWindow(model.windowID); workspace.stop(); notion.stop(); github.stop(); browse.stop(); workflows.stop(); tasks.stop(); devices.stop() }
        .onReceive(NotificationCenter.default.publisher(for: .init("OrbitShowChromeProfiles"))) { _ in browser.showProfiles(cards) }
        .onReceive(NotificationCenter.default.publisher(for: .init("OrbitPanel"))) { note in if note.object as? String == "settings" { memory.filter = "" }; google.panel = note.object as? String }
        .sheet(isPresented: Binding(get: { google.panel != nil }, set: { if !$0 { google.panel = nil } })) {
            Group {
            if google.panel == "conversation" { ConversationPanelView(record: google.record, memory: memory) { google.panel = nil } }
            else if google.panel == "settings" {
                OrbitSettingsView(email: account.user?.email ?? "", voice: voice, reminders: reminders, screen: screen, browser: browser,
                    setUp: { google.panel = nil; setup.restart() }, hybrid: hybridSetting, connections: connections, allowChromeProfiles: { voice.stop(); browser.allowProfileAccess(cards) }, close: { google.panel = nil }, memory: memory)
            } else { AboutGoogleView { google.panel = nil } }
            }.orbitButtons()
            #if os(iOS)
            // The short About panel opens half height; Settings and Conversation use the full sheet.
            .presentationDetents(google.panel == "about" || google.panel == nil ? [.medium] : [.large])
            #endif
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
        .onChange(of: screen.phase) { if screen.phase != "confirmation" { for member in group.pendingMembers(.screen) { group.settle(.screen, member.id, status: "done") } } }
        .onChange(of: account.user?.id) { voice.reset(); cards.clear(); model.input = ""; model.notice = "" ; google.record.clear(); maps.endSession() }
        .onChange(of: account.user?.emailVerified) { voice.reset() }
        .onChange(of: scenePhase) { tasks.setVisible(scenePhase == .active); devices.setVisible(scenePhase == .active); if scenePhase == .background { voice.stop() }; if scenePhase == .active { refreshOnForeground() } }
        #if os(macOS)
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didHideNotification)) { _ in voice.stop() }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.willSleepNotification)) { _ in voice.stop(); screen.sourceLost() }
        .onReceive(NSWorkspace.shared.notificationCenter.publisher(for: NSWorkspace.sessionDidResignActiveNotification)) { _ in voice.stop(); screen.sourceLost() }
        #endif
        .onReceive(NotificationCenter.default.publisher(for: .init("OrbitOpenReminders"))) { notification in
            if let id = notification.object as? String, let item = reminders.items.first(where: { $0.id == id }) { model.notice = "Reminder: \(item.title) — \(item.dueLabel)" }
            else { model.notice = "Ask Orbit about your reminders." }
        }
    }
    /// Cards refresh when the app returns to the foreground (no Refresh buttons).
    func refreshOnForeground() {
        Task { await reminders.sync() }
        let kinds = Set(cards.cards.map(\.kind))
        if kinds.contains("google_accounts") { Task { await workspace.refresh(show: false) } }
        if kinds.contains("notion_accounts") { Task { await notion.refresh(show: false) } }
        if kinds.contains("github_accounts") { Task { await github.refresh(show: false) } }
    }
    /// The cards, on the stage (`stage: true`, edge slots) or as one column (`stage: false`, phone).
    func cardsView(stage: Bool) -> TaskCardsView {
        TaskCardsView(store: cards, reminders: reminders, workspace: workspace, stopVoice: voice.stop, notion: notion, github: github, group: group, browse: browse, workflows: workflows, tasks: tasks, onSources: { google.panel = "about" }, devices: devices, memory: memory, onMemoryContinue: { yes in Task { voice.applyReplay(await memory.choose(yes)) } }, onMemoryReview: { memory.filter = "learned"; google.panel = "settings"; Task { try? await memory.refresh() } }, stage: stage)
    }
    /// One layout on every screen size, like Android: toolbar, the stage (orb centered, or docked at the top on phones once cards
    /// need the room, from the shared card-layout engine), the dock.
    @ViewBuilder func layout(_ geometry: GeometryProxy) -> some View { regularLayout(geometry) }
    func regularLayout(_ geometry: GeometryProxy) -> some View {
        VStack(spacing: 0) {
            toolbar(wide: geometry.size.width >= 720, showDate: geometry.size.width > 360)
            Group {
                #if os(macOS)
                if screen.privateMode { ScrollView { ScreenAwarenessView(screen: screen, stopCloud: voice.stop).padding(28) }.frame(maxWidth: .infinity, maxHeight: .infinity) }
                else { stageView }
                #else
                stageView
                #endif
            }.frame(maxWidth: .infinity, maxHeight: .infinity)
            CardUndoView(store: cards)
            TaskCardShelfView(store: cards)
            commandDock(wide: geometry.size.width >= 700)
        }
    }
    /// One curve for the orb's place and size, so it morphs between centre and dock (card-layout.json; the same on every client).
    private var orbMove: Animation {
        let settings = LayoutSettings.shared, point = { (name: String) in settings.num("animation", "orbMoveCurve", name) }
        return .timingCurve(point("x1"), point("y1"), point("x2"), point("y2"), duration: settings.num("animation", "orbMoveMs") / 1000)
    }
    /// The orb and the cards share one stage: cards pop out of the logo into their slots (spec: card-layout).
    var stageView: some View {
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
                    cardsView(stage: true).zIndex(1)
                }.frame(width: geometry.size.width)
            }
            .animation(reduceMotion ? nil : orbMove, value: orb)
            .onChange(of: geometry.size, initial: true) { cards.setStage(width: Int(geometry.size.width.rounded()), height: Int(geometry.size.height.rounded())) }
        }
    }
    /// State, reply and notices under the orb; up to three lines beside it while the orb is docked (tap for the whole reply).
    @ViewBuilder func stageText(_ layout: LayoutState, stageWidth: CGFloat) -> some View {
        let orb = layout.orb, label = Text(stateLabel.uppercased()).font(OrbitTypography.title(orb.mode == "center" ? 13 : 11)).tracking(3).foregroundStyle(OrbitGlassDesign.color(displayPhase == "approval" ? "warm" : displayPhase == "error" ? "alert" : "accent"))
        if orb.mode == "docked" {
            let left = CGFloat(orb.x) + CGFloat(orb.size) / 2 + 14, room = max(40, min(360, stageWidth - left - 12))
            HStack(spacing: 10) {
                if stageWidth >= 700 { label.fixedSize() }
                let line = voice.error ?? account.error ?? voice.note ?? voice.ended ?? voice.reply
                // Up to three lines beside the docked orb; a longer reply opens in full on tap.
                Text(line).font(OrbitTypography.body(12)).foregroundStyle(.secondary).lineLimit(3).truncationMode(.tail)
                    .contentShape(Rectangle())
                    .onTapGesture { if !voice.reply.isEmpty && voice.error == nil && account.error == nil { replyOpen = true } }
                    .accessibilityAddTraits(voice.reply.isEmpty ? [] : .isButton).accessibilityHint(voice.reply.isEmpty ? "" : "Shows the whole reply")
                    .popover(isPresented: $replyOpen) {
                        VStack(alignment: .leading, spacing: 0) {
                            HStack { Text("Reply").font(OrbitTypography.body(13).weight(.medium)); Spacer(); Button("Done") { replyOpen = false }.controlSize(.small) }.padding(.horizontal, 16).padding(.vertical, 12)
                            Divider()
                            ScrollView { LightTextView(text: voice.reply).padding(16).frame(maxWidth: .infinity, alignment: .leading) }
                        }
                        .frame(minWidth: 280, idealWidth: 420, maxWidth: 560, minHeight: 160, idealHeight: 320, maxHeight: .infinity, alignment: .top)
                        .presentationDetents([.medium, .large])
                    }
            }.frame(width: room, alignment: .leading).position(x: left + room / 2, y: CGFloat(orb.y))
            .onChange(of: voice.reply) { replyOpen = false }
        } else {
            let width = CGFloat(layout.zone.w), top = CGFloat(orb.y) + CGFloat(orb.size) / 2 + 8
            ScrollView {
                VStack(spacing: 10) {
                    label
                    statusLines()
                }.frame(maxWidth: .infinity)
            }.frame(width: width, height: max(60, CGFloat(layout.zone.h) - CGFloat(orb.size))).position(x: CGFloat(orb.x), y: top + max(60, CGFloat(layout.zone.h) - CGFloat(orb.size)) / 2)
        }
    }
    /// The error, reply, hint and notices under the orb. Shared by the stage (orb centered) and the phone header.
    @ViewBuilder func statusLines() -> some View {
                    if let error = voice.error ?? account.error { Text(error).foregroundStyle(OrbitGlassDesign.color("alert")).font(OrbitTypography.body()).textSelection(.enabled) }
                    else if let note = voice.note { Text(note).font(OrbitTypography.body(13)).foregroundStyle(OrbitGlassDesign.color("warm")).multilineTextAlignment(.center).accessibilityLabel(note) }
                    else if let ended = voice.ended, voice.reply.isEmpty { Text(ended).font(OrbitTypography.body(13)).foregroundStyle(.secondary).multilineTextAlignment(.center) }
                    else if !voice.reply.isEmpty { LightTextView(text: voice.reply).frame(maxWidth: 560) }
                    else if cards.cards.isEmpty { Text("Type a thought. Or tap Orbit to talk.").font(OrbitTypography.body(13)).foregroundStyle(.secondary) }
                    if browser.needsProfileAccess { OrbitButton("Allow Chrome profile access…") { voice.stop(); browser.allowProfileAccess(cards) }.controlSize(.small) }
                    if !browser.message.isEmpty { Text(browser.message).font(OrbitTypography.body(11)).foregroundStyle(.secondary).textSelection(.enabled) }
                    if !model.notice.isEmpty || !reminders.message.isEmpty { Text(model.notice.isEmpty ? reminders.message : model.notice).font(OrbitTypography.body(11)).foregroundStyle(.secondary).multilineTextAlignment(.center).textSelection(.enabled) }
                    if let conflict = reminders.queue.first(where: { $0.error != nil }) {
                        Text(conflict.error ?? "A saved change needs review.").font(OrbitTypography.body(12)).foregroundStyle(OrbitGlassDesign.color("alert"))
                        OrbitButton("Use latest saved version") { do { try reminders.discard(conflict.id) } catch { model.notice = error.orbitMessage } }.controlSize(.small)
                    }
    }
    func toolbar(wide: Bool, showDate: Bool) -> some View {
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
                Text((showDate ? context.date.formatted(.dateTime.day().month(.abbreviated)) + "   " : "") + context.date.formatted(date: .omitted, time: .shortened)).font(OrbitTypography.mono(10)).foregroundStyle(.secondary)
            }
            accountMenu
        }.padding(.horizontal, wide ? 22 : 16).frame(height: wide ? 54 : 52).overlay(alignment: .bottom) { Rectangle().fill(OrbitGlassDesign.color("muted").opacity(0.16)).frame(height: 1) }
    }
    /// Settings → Connections: each closes Settings and opens the card the old account-menu item opened.
    var connections: [(title: String, open: () -> Void)] {
        [("Google accounts", { google.panel = nil; Task { await workspace.refresh(show: true) } }),
         ("Notion workspaces", { google.panel = nil; Task { await notion.refresh(show: true) } }),
         ("GitHub accounts", { google.panel = nil; Task { await github.refresh(show: true) } }),
         ("Saved workflows", { google.panel = nil; workflows.show() }),
         ("Orbit browser", { google.panel = nil; Task { await browse.refresh(show: true) } })]
    }
    var accountMenu: some View {
            Menu {
                Text(account.user?.email ?? "Orbit account")
                #if os(macOS)
                Button("Settings…") { memory.filter = ""; google.panel = "settings" }.keyboardShortcut(",", modifiers: .command)
                #else
                Button("Settings…") { memory.filter = ""; google.panel = "settings" }
                #endif
                Button("Conversation") { google.panel = "conversation" }
                if voice.active { Button("End conversation") { voice.stop() } }
                #if os(macOS)
                if screen.approved { Button("Stop screen access", action: screen.stop) }
                #endif
                Divider()
                Button("Sign out", action: signOut)
            } label: {
                Text(String((account.user?.email ?? "O").prefix(1)).uppercased()).font(OrbitTypography.mono(10)).frame(width: 28, height: 28).overlay(Circle().stroke(OrbitGlassDesign.color("accent").opacity(0.5), lineWidth: 1))
                    .frame(width: max(28, Platform.headerControlSize), height: max(28, Platform.headerControlSize)).contentShape(Rectangle())
            }
            #if os(macOS)
            .menuStyle(.borderlessButton)
            #else
            .buttonStyle(.plain)
            #endif
            .menuIndicator(.hidden).fixedSize().accessibilityLabel("Account and controls")
            // Menu items exist only while the menu is open, so its commands register here ("Sign out" and "Stop screen access" are settings).
            .voiceControl("Settings…") { memory.filter = ""; google.panel = "settings" }
            .voiceControl("Conversation") { google.panel = "conversation" }
            .voiceControl("End conversation", enabled: voice.active) { voice.stop() }
    }
    func commandDock(wide: Bool) -> some View {
        VStack(spacing: 8) {
        HStack(spacing: 17) {
            if wide {
                OrbitPresence(phase: displayPhase, small: true).frame(width: 46, height: 46)
                VStack(alignment: .leading, spacing: 5) { Text(stateLabel.uppercased()).font(OrbitTypography.title(11)).tracking(1.5).foregroundStyle(OrbitGlassDesign.color(displayPhase == "approval" ? "warm" : "accent")); Text(voice.microphoneLabel).font(OrbitTypography.body(11)).foregroundStyle(.secondary) }.frame(width: 144, alignment: .leading)
            }
            HStack(spacing: 8) {
                TextField("Type to Orbit, or just say it…", text: $model.input).disabled(screen.privateMode).font(OrbitTypography.body()).textFieldStyle(.plain).onSubmit(sendTyped).accessibilityLabel("Message Orbit")
                Button(action: toggleVoice) { Image(systemName: voice.micOn ? "mic.slash" : "mic").frame(width: max(34, Platform.headerControlSize), height: max(34, Platform.headerControlSize)).contentShape(Rectangle()) }.buttonStyle(.plain).foregroundStyle(OrbitGlassDesign.color(voice.micOn ? "warm" : "accent")).accessibilityLabel(running ? "End conversation" : "Use microphone")
                Button(action: sendTyped) { Image(systemName: "arrow.right").frame(width: max(34, Platform.headerControlSize), height: max(34, Platform.headerControlSize)).background(OrbitGlassDesign.color("accent"), in: RoundedRectangle(cornerRadius: 4)).foregroundStyle(OrbitGlassDesign.color("canvas")) }.buttonStyle(.plain).disabled(screen.privateMode || OrbitText.isBlank(model.input) || voice.connecting).accessibilityLabel("Send message")
            }.padding(.leading, 16).padding(.trailing, 6).frame(height: 48).background(OrbitGlassDesign.color("canvas").opacity(0.7), in: RoundedRectangle(cornerRadius: 6)).overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(OrbitGlassDesign.color("accent").opacity(0.28), lineWidth: 1))
        }
        if let counter = OrbitComposer.counter(model.input) { Text(counter).font(OrbitTypography.mono(10)).foregroundStyle(OrbitComposer.isOver(model.input) ? OrbitGlassDesign.color("alert") : .secondary).frame(maxWidth: .infinity, alignment: .trailing).accessibilityLabel("\(counter) characters") }
        // Narrow screens show the microphone state under the field, as on Android (wide ones show it beside the small orb).
        if !wide { Text(voice.microphoneLabel).font(OrbitTypography.mono(9)).foregroundStyle(.secondary) }
        }.padding(.horizontal, wide ? 22 : 14).padding(.vertical, wide ? 13 : 10).background(OrbitGlassDesign.color("surface").opacity(0.38)).overlay(alignment: .top) { Rectangle().fill(OrbitGlassDesign.color("muted").opacity(0.16)).frame(height: 1) }
    }
    /// Asks before discarding unsynced reminder or task changes (a modal alert on the Mac, a UIAlertController on iOS), then signs out.
    func signOut() {
        Task {
            guard await reminders.maySignOut(), await tasks.maySignOut() else { return }
            screen.stop(); voice.reset()
            account.perform { await browse.closeForSignOut(); await tasks.signOut(); try account.signOut() }
        }
    }
    func toggleVoice() { guard !screen.privateMode else { return }; if running { voice.stop() } else { voice.start(reminders: reminders, cards: cards, workspace: workspace) { try await account.prepareVoice() } } }
    func talkThroughSetup() {
        guard !screen.privateMode else { return }
        if voice.micOn { voice.stop() }
        else { voice.start(reminders: reminders, cards: cards, workspace: workspace, greeting: setup.definition?.voiceWelcome) { try await account.prepareVoice() } }
        model.notice = ""
    }
    func sendTyped() {
        if let mode = ScreenPolicy.intent(model.input) {
            let result = screen.tool(["action": mode, "question": model.input]); model.input = ""
            // iOS refuses screen awareness; say why instead of dropping the request silently.
            if (result["status"] as? String) == "unavailable", let reason = result["error"] as? String { model.notice = reason }
            return
        }
        guard !screen.privateMode, !voice.connecting, !OrbitText.isBlank(model.input) else { return }
        let value = model.input
        // Over the limit: keep the text, say why, send nothing (the model never gets a cut message).
        guard !OrbitComposer.isOver(value) else { model.notice = OrbitComposer.tooLong; return }
        // The box clears at once. If sending fails the text comes back only when nothing new was typed, with the reason shown.
        model.input = ""; model.notice = ""; Platform.dismissKeyboard()
        voice.sendText(value, reminders: reminders, cards: cards, workspace: workspace,
                       failed: { if model.input.isEmpty { model.input = value }; model.notice = voice.error ?? "Orbit couldn’t send that. Try again."; captureOffline(value) }) { try await account.prepareVoice() }
    }
    /// Offline reminder capture: only after Orbit couldn't connect, and only with Apple's on-device model (hybrid-inference slice 3).
    func captureOffline(_ value: String) {
        guard let hybrid = try? HybridTaskModel.bundled(), hybrid.isReminderRequest(value) else { return }
        Task {
            do {
                guard let draft = try await OfflineCapture.draft(value) else { model.notice = "Orbit can’t connect right now. Only reminders can be captured offline."; return }
                cards.recordReminderDraft(draft); if model.input == value { model.input = "" }; model.notice = ""
            } catch { model.notice = error.orbitMessage }
        }
    }
}
