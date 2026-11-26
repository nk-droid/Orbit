import Combine
import FirebaseAILogic
import SwiftUI
/// The signed-in window's settings for the `orbit_settings` tool and for spoken or typed commands: values, availability, and the same
/// functions the settings sheet, the cards and the account menu call. Windows own one; the macOS and iOS apps share it.
@MainActor final class OrbitSettingsHost: ObservableObject, SettingsHost {
    weak var memory: MemoryStore?
    weak var voice: VoiceSession?
    weak var reminders: ReminderStore?
    weak var browser: ChromeActions?
    weak var screen: ScreenAwareness?
    weak var cards: TaskCardStore?
    weak var setup: SetupStore?
    weak var workspace: WorkspaceStore?
    weak var notion: NotionStore?
    weak var github: GitHubStore?
    weak var workflows: WorkflowStore?
    weak var browse: BrowserSessionStore?
    var hybrid: HybridSettingState?
    /// Settings, Conversation and the other sheets of the window (`google.panel`).
    var showPanel: (String?) -> Void = { _ in }
    var signOut: () -> Void = {}
    private(set) var tool: SettingsTool?

    /// Call once the window's stores exist. `group` is the window's approval group.
    func activate(group: ApprovalGroup, notify: @escaping (String) -> Void) {
        let tool = SettingsTool(host: self, group: group)
        tool.notify = notify
        self.tool = tool
        group.actions[.settings] = tool.groupActions
    }

    // ----- SettingsHost ------------------------------------------------------------------------------------------
    func settingValue(_ id: String) -> String? {
        func state(_ on: Bool?) -> String? { on.map { $0 ? "on" : "off" } }
        switch id {
        case "memory_enabled": return state(memory?.enabled)
        case "memory_learn": return state(memory?.learn)
        case "hybrid_cloud_fallback": return state(hybrid?.allowed)
        case "voice_interruptions": return state(voice?.allowVoiceInterruptions)
        default: return nil
        }
    }
    func settingAvailable(_ id: String) -> Bool {
        switch id {
        case "memory_enabled": return memory?.loaded == true && memory?.available == true
        case "memory_learn": return memory?.loaded == true && memory?.available == true && memory?.enabled == true
        case "delete_all_memories", "delete_conversation_history": return memory?.available == true
        case "forget_this_conversation": return memory?.on == true
        case "hybrid_cloud_fallback": return hybrid != nil
        case "voice_interruptions": return voice != nil
        case "stop_screen_access": return screen?.approved == true
        default: return true
        }
    }
    func applySetting(_ id: String, value: String?) async throws -> SettingApply {
        let on = value == "on"
        switch id {
        case "memory_enabled":
            guard let memory else { break }
            try await memory.configure(enabled: on, offered: true); if on { try await memory.refresh() }
            return .applied(state: on ? "on" : "off")
        case "memory_learn":
            guard let memory else { break }
            try await memory.configure(learn: on)
            return .applied(state: on ? "on" : "off")
        case "hybrid_cloud_fallback":
            guard let hybrid else { break }
            hybrid.allowed = on
            return .applied(state: on ? "on" : "off")
        case "voice_interruptions":
            guard let voice else { break }
            voice.allowVoiceInterruptions = on
            return .applied(state: on ? "on" : "off")
        case "notifications":
            guard let reminders else { break }
            if reminders.alertsEnabled { return .ran }
            await reminders.enableAlerts()
            return reminders.alertsEnabled ? .ran : .requiresTap(reason: reminders.message.isEmpty ? Platform.notificationSettingsHint : reminders.message)
        case "chrome_profile_access":
            #if os(macOS)
            guard let browser else { break }
            voice?.stop(); browser.allowProfileAccess(cards)
            return .requiresTap(reason: "choose your Chrome folder in the macOS dialog.")
            #else
            break
            #endif
        case "connect_google":
            await workspace?.refresh(show: true)
            return .requiresTap(reason: "pick the Google services on the card, then tap Continue with Google.")
        case "connect_notion":
            guard let notion else { break }
            await notion.refresh(show: true); notion.connect()
            return .requiresTap(reason: "tap Continue with Notion on the card.")
        case "connect_github":
            guard let github else { break }
            await github.refresh(show: true); github.connect()
            return .requiresTap(reason: "tap Continue with GitHub on the card.")
        case "delete_all_memories": guard let memory else { break }; try await memory.removeAll(); return .ran
        case "delete_conversation_history": guard let memory else { break }; try await memory.forgetAllConversations(); return .ran
        case "forget_this_conversation": guard let memory else { break }; try await memory.forgetConversation(); return .ran
        case "setup_again": showPanel(nil); setup?.restart(); return .ran
        case "stop_screen_access": guard let screen else { break }; screen.stop(); return .ran
        case "sign_out": signOut(); return .ran
        default: break
        }
        throw SettingsTool.failure("That setting isn't available right now.")
    }
    func openPanel(_ panel: String) -> Bool {
        switch panel {
        case "settings", "memory": memory?.filter = ""; showPanel("settings")
        case "conversation": showPanel("conversation")
        case "connections": showPanel(nil); Task { await workspace?.refresh(show: true); await notion?.refresh(show: true); await github?.refresh(show: true) }
        case "google": showPanel(nil); Task { await workspace?.refresh(show: true) }
        case "notion": showPanel(nil); Task { await notion?.refresh(show: true) }
        case "github": showPanel(nil); Task { await github?.refresh(show: true) }
        case "workflows": showPanel(nil); workflows?.show()
        case "orbit_browser": showPanel(nil); Task { await browse?.refresh(show: true) }
        default: return false
        }
        return true
    }

    // ----- spoken and typed commands -----------------------------------------------------------------------------
    /// The window's settings as voice controls, registered even when their rows aren't on screen. Running one applies it like its button and says what happened.
    func controls(note: @escaping (String?) -> Void) -> [VoiceControlRegistry.Entry] {
        tool?.controls { [weak self] setting, action in
            guard let self else { return }
            var value: String?
            if case .toggle(let on) = action { value = on ? "on" : "off" }
            Task { @MainActor in
                do {
                    let result = try await self.applySetting(setting.id, value: value)
                    note(SettingsTool.reply(result, setting, replies: SettingsConfig.shared.replies))
                } catch { note(error.orbitMessage) }
            }
        } ?? []
    }
}
