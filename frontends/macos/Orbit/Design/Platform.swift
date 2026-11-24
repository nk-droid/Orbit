import Foundation
import AVFoundation
import SwiftUI
#if os(macOS)
import AppKit
#else
import UIKit
#endif

/// The few AppKit/UIKit differences between the macOS and iOS clients. Shared code calls this instead of either framework.
enum Platform {
    enum Haptic { case light, selection, success, warning }

    /// "macos" or "ios": the device registration platform, the hybrid-task platform and the Chrome capabilities platform.
    static var name: String { serviceKey }
    /// The key of this client in Service.json (shared/config/service.json).
    #if os(macOS)
    static let serviceKey = "macos"
    #else
    static let serviceKey = "ios"
    #endif
    /// True on iPhone (compact layout, near-opaque cards). False on iPad and the Mac.
    @MainActor static var isPhone: Bool {
        #if os(macOS)
        false
        #else
        UIDevice.current.userInterfaceIdiom == .phone
        #endif
    }
    /// Minimum touch target for header controls: 44 pt on iOS, the compact 26 pt on the Mac.
    static var headerControlSize: CGFloat {
        #if os(macOS)
        26
        #else
        44
        #endif
    }

    /// "Mac", "iPhone" or "iPad": the word for this device in user-facing text.
    @MainActor static var deviceNoun: String {
        #if os(macOS)
        "Mac"
        #else
        UIDevice.current.userInterfaceIdiom == .pad ? "iPad" : "iPhone"
        #endif
    }

    /// Hides the on-screen keyboard (iOS) so the cards the reply opens aren't squeezed under it. No-op on the Mac.
    @MainActor static func dismissKeyboard() {
        #if os(iOS)
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        #endif
    }

    /// What to tell the user after they declined notifications.
    static var notificationSettingsHint: String {
        #if os(macOS)
        "Allow Orbit in System Settings → Notifications to receive alerts."
        #else
        "Allow Orbit in Settings → Notifications to receive alerts."
        #endif
    }

    /// Where the user fixes the audio devices.
    static var audioSettingsName: String {
        #if os(macOS)
        "System Settings → Sound"
        #else
        "Settings and Control Center"
        #endif
    }

    /// Where the user allows the microphone.
    static var microphoneSettingsPath: String {
        #if os(macOS)
        "System Settings → Privacy & Security → Microphone"
        #else
        "Settings → Orbit → Microphone"
        #endif
    }

    /// Posted when the app becomes active or resigns active (NSApplication / UIApplication).
    static var didBecomeActive: Notification.Name {
        #if os(macOS)
        NSApplication.didBecomeActiveNotification
        #else
        UIApplication.didBecomeActiveNotification
        #endif
    }
    static var didResignActive: Notification.Name {
        #if os(macOS)
        NSApplication.didResignActiveNotification
        #else
        UIApplication.willResignActiveNotification
        #endif
    }
    @MainActor static var appIsActive: Bool {
        #if os(macOS)
        NSApp.isActive
        #else
        UIApplication.shared.applicationState == .active
        #endif
    }

    /// iOS: puts the audio session in play-and-record mode before prompts are spoken or dictation listens. Nothing on the Mac.
    static func prepareSpokenAudio() {
        #if os(iOS)
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playAndRecord, mode: .default, options: [.allowBluetoothHFP, .defaultToSpeaker])
        try? session.setActive(true)
        #endif
    }

    /// Hands a URL to the system (default browser or the app that owns the scheme).
    static func open(_ url: URL) {
        Task { @MainActor in
            #if os(macOS)
            NSWorkspace.shared.open(url)
            #else
            UIApplication.shared.open(url)
            #endif
        }
    }

    static func copy(_ text: String) {
        Task { @MainActor in
            #if os(macOS)
            NSPasteboard.general.clearContents(); NSPasteboard.general.setString(text, forType: .string)
            #else
            UIPasteboard.general.string = text
            #endif
        }
    }

    @MainActor static var deviceName: String {
        #if os(macOS)
        Host.current().localizedName ?? "Orbit"
        #else
        UIDevice.current.name
        #endif
    }

    /// Decodes PNG or JPEG data into a SwiftUI image.
    static func image(fromPNG data: Data) -> Image? {
        #if os(macOS)
        NSImage(data: data).map { Image(nsImage: $0) }
        #else
        UIImage(data: data).map { Image(uiImage: $0) }
        #endif
    }

    /// A short tactile tap on iPhone and iPad. Does nothing on the Mac.
    @MainActor static func haptic(_ kind: Haptic) {
        #if os(iOS)
        switch kind {
        case .light: UIImpactFeedbackGenerator(style: .light).impactOccurred()
        case .selection: UISelectionFeedbackGenerator().selectionChanged()
        case .success: UINotificationFeedbackGenerator().notificationOccurred(.success)
        case .warning: UINotificationFeedbackGenerator().notificationOccurred(.warning)
        }
        #endif
    }

    /// A two-button confirmation. Returns true when the user chose the destructive (second) button. A modal NSAlert on the
    /// Mac; a UIAlertController from the key window scene on iOS.
    @MainActor static func confirm(title: String, message: String, keep: String, discard: String) async -> Bool {
        #if os(macOS)
        let alert = NSAlert(); alert.messageText = title; alert.informativeText = message
        alert.addButton(withTitle: keep); alert.addButton(withTitle: discard)
        return alert.runModal() == .alertSecondButtonReturn
        #else
        guard let top = topViewController() else { return false }
        return await withCheckedContinuation { continuation in
            let alert = UIAlertController(title: title, message: message, preferredStyle: .alert)
            alert.addAction(UIAlertAction(title: keep, style: .cancel) { _ in continuation.resume(returning: false) })
            alert.addAction(UIAlertAction(title: discard, style: .destructive) { _ in continuation.resume(returning: true) })
            top.present(alert, animated: true)
        }
        #endif
    }

    #if os(iOS)
    @MainActor private static func topViewController() -> UIViewController? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let scene = scenes.first { $0.activationState == .foregroundActive } ?? scenes.first
        var top = scene?.windows.first(where: \.isKeyWindow)?.rootViewController ?? scene?.windows.first?.rootViewController
        while let next = top?.presentedViewController { top = next }
        return top
    }
    #endif
}
