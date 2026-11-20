# Orbit interface across three clients

[Documentation index](../README.md)

The visual reference is the existing app in `Personal/orbit/frontend`: `components/Orb.tsx`, `home/Home.tsx`, `home/Dock.tsx`, `stage/CardFrame.tsx`, and `styles/orbit.css` / `stage.css`. The new implementation carries that design into React web, Kotlin/Compose Android, and SwiftUI macOS.

## Shared visual language

- Midnight background (`#04070C`), a quiet grid, cyan (`#5FDCFF`) orb and focus accents, and subtle translucent panels.
- The original orb geometry: 120 outer ticks, two rotating arcs, dotted inner ring, 48 state-driven bars, and a luminous core. Working/connecting spin faster; listening/speaking animate the bars. A pending visible Google review turns the resting orb amber. Errors use red, and successful card results use green.
- Chakra Petch for display labels, IBM Plex Sans for text, and IBM Plex Mono for small readouts. Fonts are bundled locally with their OFL licenses. The clients do not request web fonts or require fonts installed on the user's machine.
- A compact logo/status/time header, assistant presence, a persistent bottom input dock, and framed task cards with a source badge, header separator, and corner rules.
- Every card can be minimized into **In background**, restored, or dismissed. Minimize/restore/dismiss are presentation actions and do not approve, cancel, complete, or delete the underlying task. Provider refreshes preserve minimized state. An explicit request to show the same card brings it forward. Checklist progress stays in its card store.

`shared/design/glass.json` supplies the common palette, dimensions, and orb geometry for web and the matching native implementation. Fonts live in `shared/design/fonts`; the Mac run script copies them into the app bundle, Android's build copies them into generated font resources/assets, and web serves the matching WOFF2 files from `public/fonts`. Builds have no dependency on the old Orbit checkout.

The previous green/pastel surface now uses the original Orbit's dark visual identity, with translucent panel treatment. This applies to sign-up/sign-in and the assistant. Native system controls retain their platform behavior. Mac and web respect reduced-motion settings; Android animation follows the platform animator setting. Web/Mac have reduced-transparency behavior, and the small orb in a wide dock omits details that are unreadable at that size.

## Layout by platform

| Area | Web | Kotlin Android / S23 FE | SwiftUI macOS |
| --- | --- | --- | --- |
| Empty stage | Centered orb and latest response | Centered orb within system insets | Centered orb in native window |
| Cards | Pop out of the logo into slots around a centered orb; overlap as strips when full | Same; in portrait phones the orb docks at the top and one card shows at a time | Same as web |
| Input | Bottom dock; typing can start from idle | Native input/IME Send, dock above keyboard | Native text field, Return sends |
| Small screen | Orb docks at the top while cards show (class S); header drops extra readouts | Orb docks at the top; keyboard resizes available stage | Compact toolbar; orb docks at the top while cards show |
| Background cards | Click a shelf item to restore | Tap shelf item to restore | Click native shelf item to restore |
| Account controls | Header account menu and a Settings panel; Google control opens a card | Native dropdown and a full-screen Settings dialog; Google control opens a card | Native menu with sections and a Settings sheet (⌘,); Google control opens a card |
| Fonts | Locally served WOFF2 | Bundled native TTF resources | App-scoped Core Text font registration |

Cards sit in slots around the orb, which stays centered on big screens (see [layout and pop-open](../features/task-cards.md#layout-and-pop-open)). Card order and shelf state remain local to each account workspace. This keeps all controls reachable on phones and narrow windows. There is still one assistant screen; feature navigation and a permanent dashboard are not introduced.

The account menu holds things you do now, grouped the same way on every client:

- **Settings** (⌘, on the Mac).
- **Open**: Google accounts and tasks, Saved workflows, Orbit browser, Conversation.
- **Screen**: See my screen, Watch my screen, and Stop screen access while it is on.
- **Chrome**: Open Chrome. The Mac also has Open Chrome as Guest and Chrome profiles; web on a Mac has Chrome profiles.
- **Cards**: Minimize, restore or close all. Web and Android only, shown when there are cards; the Mac keeps these in the **Cards** menu bar menu.
- End conversation and, on Android, Stop all listening, while they apply. Then Sign out.

**Settings** holds what you change once:

- **Account**: Set up Orbit again.
- **Memory**: remember conversations and facts across devices, Learn from conversations, the list of memories, and deletion ([memory](../features/memory.md)).
- **Voice**: Allow voice interruptions; on Android also **Background conversation** and **Hey Orbit · local wake phrase** (see [background voice](../platforms/android/android-background-voice.md)).
- **Notifications and sync**: Enable notifications, Sync saved changes; on Android also Notification settings and Allow precise alert timing.
- **Chrome** (Mac): Allow Chrome profile access.
- **Screen**: whether access is on, and Stop screen access.
- **Google content**: the note on how Google content is used.

On the Mac, Settings opens as a sheet in the Orbit window, because these settings belong to the signed-in account in that window. Reply protection defaults on, with **Listening after reply** shown while speaker feedback is suppressed. The current Firebase AI Logic runtime, microphone permission/lifecycle, reminder sync/outbox, Google account ownership, and write approval remain the source of behavior. The toolbar's account action opens real connection status; no calendar/mail/history content is fabricated for the design. Google integrations still require the deferred backend configuration in [Google Workspace](../integrations/google-workspace.md).

## Build and run

From `orbit/`, use the existing scripts:

```sh
./scripts/run-web.sh
./scripts/run-macos.sh
./scripts/run-android.sh
```

Use `--build-only` on a native script to compile without installing/opening. Android continues to work with the command-line SDK and VS Code. The same backend is used by all clients; start `./scripts/run-backend.sh` for reminders and Google account/task state. See [running](../getting-started/running.md) and [Android in VS Code](../platforms/android/android-vscode.md).

A debug-only native Mac design preview can be opened after building:

```sh
open -n frontends/macos/dist/Orbit.app --args --preview-design
```

It uses the actual orb, typography, task-card renderer, and shelf with clearly labeled sample notes/checklists. It does not restore an account, activate backend stores, open audio, or use Firebase models. `--approval` also previews the amber orb. This preview is separate from the normal signed-in application and is excluded from release builds.

Validation includes all three platform builds, existing web assistant/reminder/workspace checks, and card checks for minimizing, restoring, update preservation, and dismissal. Native visual QA uses the isolated Mac preview and the installed Android app, including keyboard resizing and dark text-contrast correction; browser visual preview depends on browser availability in the environment.

## Account and onboarding conversation

Before the main assistant, account creation and integrations share a split layout: Orbit on the left, a minimal current question and input on the right. The welcome asks name, then email, then a manual secure password; each question replaces the previous one. Optional name/email dictation stops before the password step. Email verification is preserved. Integration setup continues with one current question and a small progress indicator, with no catalogue or integration tabs. Narrow screens use the available width. See [onboarding](../getting-started/onboarding.md) for speech availability, privacy, consent, and step behavior.
