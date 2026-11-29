# Opening Chrome from Android Orbit

1. [Documentation index](../../README.md)

For the cross-platform profile, Guest, tab, and window behavior, see [Browser actions](../../integrations/browser-actions.md). Android supports normal new tabs; desktop profiles/Guest require Mac Chrome.

Say or type:

- “Open Chrome.”
- “Open github.com in Chrome.”
- “Search Chrome for nearby cafés.”

Android's Live session advertises a local `open_chrome` function, alongside reminders, cards, and Google Workspace. No Google OAuth configuration or backend endpoint is needed. The Chrome step of **Set up Orbit again** in Settings also has **Open Chrome**, which launches it directly without a model connection.

While Orbit is visible, the voice/text command queues the launch until its short spoken acknowledgement finishes. This avoids cutting off the reply by switching apps. With background conversations enabled, the current voice session can continue in Chrome. With that option off, leaving Orbit ends the conversation as usual.

While Orbit is in the background, the tool posts an **Open Chrome** notification. Tap it to open Chrome. The model is told to explain the required tap and must not claim Chrome is already open. This uses a direct activity `PendingIntent`, as recommended for notification actions. A microphone foreground service keeps conversation alive but does not grant unrestricted permission to bring apps to the front. No overlay, Accessibility permission, or default-assistant role is requested. See [Android background activity rules](https://developer.android.com/guide/components/activities/secure-bal).

Only Chrome's stable Android package (`com.android.chrome`) is targeted. An absent or disabled Chrome installation produces an error. Website actions accept HTTP/HTTPS addresses, defaulting bare domains to HTTPS, and reject script/file/intent schemes and embedded credentials. Search queries are encoded into a Google search URL. The locked-screen notification does not reveal the URL or query.

This action opens an app, site, search, or new tab. Website/search/new-tab intents set `Browser.EXTRA_CREATE_NEW_TAB`; a new tab without a URL opens Google. Chrome chooses its current phone window. This does not grant Orbit read access to existing tabs, page contents, browser history, saved passwords, clicks, or forms. The new web handoff activity validates and confirms external browser requests, without starting listening. Existing Google MCP operations remain separate.

Stopping/interruption cancels a queued foreground launch; account changes and Stop all listening also clear outstanding browser notifications. A new explicit browser request replaces the previous one. The existing Live function-call cache deduplicates repeated tool calls within the same session.

The JVM tests in `ChromeDestinationTest` cover app/website targets, query encoding, and rejection of non-web schemes, credentials, malformed URLs, and conflicting arguments. The APK and release Kotlin sources are built with the real Firebase SDK. The combined APK is installed on the S23 FE. Android launch records show successful Chrome app and website/search launches from Orbit, including a direct notification-tap launch. The user confirmed the full background Hey Orbit → ready tone → Open Chrome flow on the phone. Automated launch inspection uses activity metadata rather than browser page contents.
