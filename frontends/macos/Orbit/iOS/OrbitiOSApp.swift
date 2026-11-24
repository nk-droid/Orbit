#if os(iOS)
import Combine
import SwiftUI

/// The iPhone and iPad app. Same account gate and the same `OrbitWorkspace` as the Mac app; only the launch code differs
/// (no window sizing, menu commands, Dock icon or `orbit-browser://` handoff).
@main
struct OrbitiOSApp: App {
    @StateObject private var account = AccountStore()
    @StateObject private var reminders = ReminderStore()
    @StateObject private var browser = ChromeActions.shared
    @StateObject private var screen = ScreenAwareness.shared

    init() { OrbitTypography.register() }

    var body: some Scene {
        WindowGroup {
            AccountGate(account: account) { OrbitWorkspace(account: account, reminders: reminders, browser: browser, screen: screen).id(account.user?.id) }
                .onChange(of: account.user?.id) { browser.reset() }
                .preferredColorScheme(.dark)
                .font(OrbitTypography.body())
                .foregroundStyle(OrbitGlassDesign.color("ink"))
                .tint(OrbitGlassDesign.color("accent"))
                .orbitButtons()
                .task(id: "\(account.restoring)-\(account.user?.id ?? "")-\(account.user?.emailVerified ?? false)") { screen.activate(account.user?.emailVerified == true ? account.user?.id : nil); await reminders.activate(account) }
                .onReceive(NotificationCenter.default.publisher(for: .NSSystemTimeZoneDidChange)) { _ in reminders.refreshDeviceTime() }
                .onReceive(NotificationCenter.default.publisher(for: Platform.didBecomeActive)) { _ in reminders.refreshDeviceTime() }
        }
    }
}
#endif
