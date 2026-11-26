# Chrome on Mac, Android, and Orbit web

[Documentation index](../README.md)

Use voice or the input box. The assistant calls `open_chrome` locally to open **your own** Chrome; FastAPI and Google Workspace MCP never launch or control your browser. Chrome profiles are local browser identities, separate from Orbit sign-in and connected Google accounts.

Orbit can also **browse for you** in a separate, signed-out browser that runs next to the backend. That is a different tool, `browse_web`; see [browser automation](browser-automation.md). It never touches your Chrome, profiles, cookies or tabs.

Try one request at a time:

- “Which Chrome profiles are available?” (Mac; web hands off to the Mac app to display them.)
- “Open example.com using my Work Chrome profile.”
- “Open Chrome as Guest.” (Mac.)
- “Open example.org in another tab.”
- “Open a new Chrome window using Profile 1.” (Mac.)
- “Open example.com in my normal Chrome profile.”
- “Search Chrome for cafés near me.”

If several profiles share a name, select the exact ID shown in the profile list, such as `Default` or `Profile 1`. Orbit never creates a named profile to satisfy a missing name. Guest is separate from Incognito.

## Browser request flow

`open_chrome` is handled on the user's device. It does not use FastAPI or a Google OAuth connection to launch a browser.

```mermaid
flowchart TD
    Request["Explicit Chrome, website, search, tab, or window request"] --> Validate["Validate action, URL, mode, and device capabilities"]
    Validate -->|"Unsupported or invalid"| Error["Explain limitation; do not substitute another target"]
    Validate -->|"Supported"| Client{"Orbit web or native app?"}
    Client -->|"Web"| Card["Show browser handoff card"]
    Card --> Tap["User taps Open Chrome"]
    Tap --> NativeReview["Same-device native Orbit validates and asks for confirmation"]
    NativeReview -->|"User continues"| Platform{"Native platform"}
    Client -->|"Native model tool"| Queue["Queue launch until spoken acknowledgement drains"]
    Queue --> Platform
    Platform -->|"macOS"| Target["Resolve normal, exact profile, retained target, or Guest"]
    Target --> MacLaunch["Launch Chrome with tab or window arguments; request focus"]
    Platform -->|"Android"| Foreground{"Orbit is visible?"}
    Foreground -->|"Yes"| Intent["Send explicit Chrome intent requesting a new tab"]
    Foreground -->|"No"| Notification["Show Open Chrome notification"]
    Notification -->|"User taps"| Intent
```

Android rejects desktop profiles, Guest, and explicit desktop-window selection. Web also offers **Open in this browser** only for eligible normal-browsing requests; that alternative uses the browser/profile already hosting Orbit. A web handoff is not a verified launch receipt, and native launch success does not prove a page loaded or signed in.

## Behavior by device

| Request | Earlier behavior | Native macOS | Native Android / S23 FE | Web on this Mac or phone |
| --- | --- | --- | --- | --- |
| Open Chrome/site/search | Android only | Local Chrome launch, after the acknowledgement drains | Existing foreground launch / background notification | Same computer as the backend: opens at once through the backend (below). Elsewhere: contextual card; tap to hand off to the installed native Orbit app |
| Choose a Chrome profile | Unavailable | Resolves an exact local ID or unique display name | Unsupported: Chrome has one profile in the current Android user | Mac: handoff carries the requested name/ID; phone: explains the limitation |
| Guest mode | Unavailable | Launches Chrome with its Guest flag | Unsupported by mobile Chrome; no normal-tab fallback | Mac: native handoff; phone: explains the limitation |
| New tab / website / search | Generic external launch on Android | Adds a tab to the most recently active Chrome window for the selected target; Chrome creates a window when none exists | Explicit `Browser.EXTRA_CREATE_NEW_TAB`; Chrome chooses its current phone window | Native handoff; optional “Open in this browser” only for requests that permit normal browsing |
| New tab without a website | Unavailable | Chrome New Tab page | Google start page | Same native behavior; generic browser fallback opens Google |
| Load a page in the current tab (`navigate`: "open Amazon", then "search iPhone 18 there" uses Amazon's own search address) | Unavailable | Apple Events set the URL of Chrome's active tab (normal profile; asks once for Automation permission). Profile or Guest targets, a denied permission or no Chrome window: a new tab instead, and the result says so | Reuses the tab Chrome opened for Orbit (`EXTRA_APPLICATION_ID`, no new tab); opens one if it's gone | Same computer: the tab Orbit opened or loaded last, through the backend. iPhone/iPad and the card fallback: a new tab |
| New window | Unavailable | Explicit `--new-window` | Not exposed: a phone window cannot be selected through this integration | Same computer: a new Chrome window through the backend. Elsewhere: Mac handoff; unsupported on phone |
| Follow-up “another tab” | No stored target | Retains the target last launched by Orbit in this Mac process, including Guest | Normal Chrome profile only | Uses the native app’s target when handed off on Mac |
| Return to normal profile | No target control | `mode=default` asks Chrome to choose its current normal profile, without reading browser files or creating a Default profile | Normal profile | Explicit default can also use the visible current-browser link |
| Choose a particular existing window by ID | Unavailable | Unavailable; Chrome chooses the target’s most recent window | Unavailable | Unavailable |
| Read pages/history, close/reorder tabs, click forms | Unavailable | Unavailable | Unavailable | Unavailable |

Chrome’s own startup behavior, managed policies, and installed version control the final window and page. A successful launch means the command was submitted; it does not verify page loading or sign-in. Existing tabs are not overwritten or closed by Orbit. Target selection is in memory, cleared on Mac account change/app restart, and is not synced between devices.

## Orbit web on the same computer
When the web app runs on the same computer as the backend (the usual `127.0.0.1:5173` setup), `open_chrome` opens Chrome right away instead of showing a card. The backend drives the installed Google Chrome with Playwright (`backend/src/orbit/local_chrome.py`, `channel="chrome"`, no extra browser download).
- **Tab or window:** "open", "search" and "new tab" add a tab to Chrome's most recently used window. "New window" opens a separate window. The first request starts Chrome with a window of its own.
- **Same tab:** `navigate` loads its address in the tab Orbit opened or loaded last for that profile, so "search iPhone 18 price there" after "open Amazon" goes to `amazon.in/s?k=…` in the same tab. If that tab was closed, it opens a tab and says so. `search` stays a Google search.
- **Profiles:** Chrome doesn't allow automating your everyday profiles, so these are Orbit's own Chrome profiles in `backend/.data/chrome-profiles` (`ORBIT_CHROME_DATA_DIR`). The default is **Orbit**. "Use my Work profile" opens or creates **Work**, and Orbit says when it created one. Sign in to a site once in a profile and it stays signed in there. **Guest** opens a window that keeps nothing.
- **Who can use it:** only requests from this computer: a loopback client address and, when the browser sends one, a loopback `Origin`. Another computer or a page on another site gets `403 not_local`, and Orbit web falls back to the card. `ORBIT_LOCAL_CHROME=off` turns it off.
- **What it does:** it opens pages only. It doesn't read them, and it isn't the Orbit browser (`browse_web`), which stays separate and signed out.
- **Retries:** the request carries an `operationId`; a retry returns the original result for 10 minutes, and the same ID with a different request gets `409 operation_reused`.
- **API:** `GET /api/chrome/status` (available, profiles) and `POST /api/chrome/open` (`action` open/search/new_tab/new_window, `mode` current/default/profile/guest, `profile`, `url`, `query`). The contract fixture is `shared/fixtures/local-chrome-contract.json`, written by `backend/tests/test_local_chrome.py` and replayed by `npm run test:browser`. Android and macOS open Chrome natively and don't use it. `ORBIT_TEST_PLAYWRIGHT=1` also runs a real-Chrome check (a tab in the same window, then a new window).

## Setup

### Mac

1. Install normal Google Chrome and create any desired profiles **in Chrome**.
2. Run `./scripts/run-macos.sh`. It builds/signs Orbit and registers its `orbit-browser` URL handler. Relaunch an older running Orbit build to load the new code.
3. Sign in to Orbit. Normal/Guest browsing needs no Chrome file access. To list or choose a named profile, use **Allow Chrome profile access…** if prompted, and select `~/Library/Application Support/Google/Chrome/Local State` in the system file picker. Only this metadata file is requested.
4. No Google OAuth configuration, Chrome extension, browser debugging port, Accessibility access, or extra backend configuration is required.
5. Use the account menu’s **Open Chrome**, **Open Chrome as Guest**, or **Chrome profiles**, or make a voice/typed request.

The Mac launcher reuses an existing Orbit process rather than creating duplicate instances. A running process keeps its previous executable and Live tool definitions after a build; quit and reopen it to load a changed build. Browser launches explicitly yield macOS activation to Chrome and request focus after the spoken acknowledgement, including when Chrome was already running.

The Mac app reads profile directory IDs/display names from Chrome’s local `Local State` metadata only for named-profile discovery/selection. Normal and Guest launches do not read it. A user-selected metadata file is retained with a bookmark where macOS permits; if access expires, select it again. Orbit checks profile-directory existence but does not read their contents. It validates profile directories against that metadata and the Chrome data directory. Profile names are exposed to the Live session only when requested. It does not read cookies, passwords, browsing history, or page contents. Process arguments are passed directly to the Chrome executable, without a shell or model-provided executable/flags.

### Android

Install the rebuilt app with `./scripts/run-android.sh`. A website or search now requests a fresh tab rather than allowing reuse of an earlier external-intent tab. The foreground acknowledgement still finishes first. Background requests retain the **Open Chrome** notification and require its tap. The request does not enable background listening or change the force-stop/reboot boundaries.

The phone cannot select desktop Chrome profiles or Guest. Connecting multiple Google accounts to Orbit does not add those Chrome capabilities. Orbit reports the limitation and opens nothing for such a request. It does not substitute Incognito.

### Web

Refresh the Orbit web tab after updating. On Mac/Android, install and sign in to the native Orbit app on the **same device**. Ask Orbit to open a site, profile, Guest, tab, or window. A browser card appears:

1. Tap **Open Chrome** (or **View Chrome profiles in Orbit**).
2. Accept the browser’s prompt to open Orbit, if shown.
3. Confirm the target in the native Orbit dialog. Cancel if it was not your request.

Profile discovery from web displays the list in the native Mac app; the web model cannot inspect the local list. Copy a profile name/ID into your next request if needed. macOS profile/Guest/window handoffs are implemented for the user's Mac; Windows/Linux native companions are not supplied. Web on those systems can open a normal link in its current browser.

The browser card never claims an automatic launch. It cannot detect whether the native app is installed or receive a verified launch result. If nothing opens, launch/update the native app and retry; the card remains a handoff, not a success receipt. **Open in this browser**, when offered, opens a new tab in the browser/profile currently hosting Orbit; it does not guarantee Chrome or a particular native window. This alternative is never offered for Guest or an explicit named profile, or for a separate-window request.

Browser handoffs use a bounded, validated `orbit-browser://chrome?request=…` link containing only the requested action/mode/profile/website/query. They contain no Firebase tokens, account credentials, or server commands. Both native apps validate it again and show a local confirmation before launch; signed-out users must sign in and retry. External links never start the microphone or arm Hey Orbit. No listener is exposed on a local network port. New requests replace an unsubmitted web card; interruptions, cancellation, ending a conversation, and account teardown remove unsubmitted browser cards. Submit requests one at a time.

## Validation

- Shared safety vectors: `shared/fixtures/browser-requests.json` (safe requests, desktop-only requests, invalid schemes/credentials/fields/URLs).
- Web: `npm run test:browser` and `npm run test:assistant`, plus the production build. Covers the actual Live dispatch, function-call deduplication/cancellation, contextual handoff cards, mode preservation, platform limits, and absence of a Guest-to-normal fallback.
- Android: `ChromeRequestTest` and `ChromeDestinationTest`, alongside the existing wake/time tests; debug APK and release Kotlin compilation.
- Device checks: the S23 FE resolved and confirmed an external handoff, opened Chrome, and passed a real typed request → Firebase Live tool → acknowledgement → Chrome launch with capture off. The native Mac configuration check discovered installed profiles and verified the registered URL handler without exposing profile names or opening the microphone.
- Mac: compile `ChromeRequest.swift` with `scripts/check-browser.swift`, run the resulting executable from the repo root, then build the full native app. Covers exact and duplicate profile names, retained Guest/profile tabs, explicit normal reset, new-window flags, deleted/unsafe profile selection, and malformed handoffs.

## Platform references

- [Google: Android has one Chrome profile](https://support.google.com/chrome/answer/2364824?co=GENIE.Platform%3DAndroid&hl=en).
- [Google: Guest is unavailable on mobile](https://support.google.com/chrome/answer/6130773?co=GENIE.Platform%3DAndroid&hl=en).
- [Android: explicit new-tab intent flag](https://developer.android.com/reference/android/provider/Browser#EXTRA_CREATE_NEW_TAB).
- [Chromium: profile-directory, guest, and new-window switches](https://github.com/chromium/chromium/blob/main/chrome/common/chrome_switches.h).
- [Android background activity launch rules](https://developer.android.com/guide/components/activities/secure-bal).

Mac focus uses [Apple’s cooperative application activation](https://developer.apple.com/documentation/appkit/nsapplication/yieldactivation(to:)); process launch alone does not establish that Chrome became the foreground app.

## If the Mac says it cannot open Chrome or nothing comes forward

1. Rebuilding the app does not update a process or Live connection that is already running. Quit and reopen Orbit after building. The development launcher now reuses an existing process rather than spawning duplicate Orbit instances, and prints a reminder to restart.
2. The native launcher explicitly yields macOS activation to Chrome and requests focus after the acknowledgement drains. A submitted process command alone is not a foreground-window success. If macOS declines activation, Orbit explains that Chrome must be brought forward from the Dock.
3. If a named-profile request reports a file-access error, click **Allow Chrome profile access…** and select Chrome’s **Local State** file in the native system picker. Granting this file access is separate from Keychain approval.
4. An ad hoc rebuild can cause macOS to request permission to access the existing **Orbit sign-in session** Keychain item. Approve that system prompt on the Mac (using the Mac login password there), or sign in again if access is denied. This permission belongs to macOS; Orbit does not receive the Mac password. Until access is granted, the current synchronous Keychain restore can prevent the startup window from responding. No Keychain ACL or security setting is bypassed by the browser feature.

The original Mac process observed during this change predated the browser implementation. A real GUI check then exposed a separate macOS file-access denial: normal launches unnecessarily read protected Chrome profile metadata. The corrected planner does not access that file for normal or Guest launches. A regression check injects a failing metadata reader and verifies those requests still succeed; named-profile requests keep their validation and fail without switching targets when metadata access is denied. After Keychain approval, actual typed requests through the signed-in Mac app and Firebase Live tool successfully opened normal Chrome and Guest. Orbit’s own activation receipt confirmed Chrome became active for both. A final end-to-end check verified the foreground transition while switching back from Guest to normal; Orbit was left in normal browsing mode. These checks did not start the microphone or inspect browser page contents.

A command-line diagnostic may inherit its terminal’s broader file permissions. A passing CLI profile-read check does not establish that the GUI app can read Chrome metadata; use the native file-picker grant for that access.
