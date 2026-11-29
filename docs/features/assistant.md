# One Orbit screen

1. [Documentation index](../README.md)

After onboarding is finished or deferred, all client apps open one assistant surface: the Orbit mark, its state, the latest response, and a compact input bar. There are no feature tabs, reminder page, settings page, transcript wall, or permanent dashboard. Contextual task cards can appear below the mark when useful; see [task cards](task-cards.md). Type directly or tap Orbit/the microphone to talk. Tap again to stop the conversation. The compact header contains an account menu and a Google connection control. The bottom dock keeps input available; the dark cyan orb and framed cards share one design across all clients. See [the interface guide](../architecture/interface.md).

## Voice and text flow

Orbit's shared system instruction in `shared/config/voice.json` gives normal voice/text replies a composed, dry sense of humor with occasional playful sarcasm. Wit stays brief and aimed at the situation. Setup questions, permission requests, errors, confirmations, and serious topics stay clear and warm. Successful tool results remain the basis for every claim about actions and access. All clients load this same instruction when creating a new Live session; native clients need a rebuild to bundle changes.

New verified users first see a separate [guided onboarding conversation](../getting-started/onboarding.md#guided-setup-flow). Orbit welcomes them, offers supported integrations, asks for missing details, and starts Google connection preparation on command. Selection, text, and voice share the same setup state. Start using Orbit or Set up later opens this main surface.

Both inputs share the current cloud Live session. The local screen panel has a separate path described in [screen awareness](screen-awareness.md#screen-access-flow).

```mermaid
sequenceDiagram
    actor User
    participant Client as Orbit client
    participant Audio as Device audio
    participant Live as Firebase AI Logic / Gemini Live
    User->>Client: Type a message or tap the microphone
    Client->>Live: Connect or reuse the current Live session
    alt Typed input
        Client->>Live: Send text and complete the input turn
        Note over Client,Audio: Typing does not start microphone capture
    else Voice input
        Client->>Audio: Request permission and start capture
        alt Permission granted
            Audio->>Live: Stream 16 kHz PCM through the client SDK
        else Permission denied
            Client-->>User: Explain the error, typing remains available
        end
    end
    opt A typed message or microphone input was actually sent
        opt Model requests a tool
            Live->>Client: Function name, arguments, and call ID
            Client->>Client: Validate and dispatch to the tool handler
            Note over Client: Reminder, Google, browser, card, and screen handlers have different boundaries
            Client-->>Live: Return tool result or screen-session metadata
        end
        Live-->>Client: Spoken PCM, output transcript, and turn events
        Client->>Audio: Buffer and play response audio
        Note over Audio: Reply protection discards captured samples during playback and the echo tail
        Client-->>User: Spoken response and latest caption
    end
```

A model turn ending does not mean playback has drained. Explicit Stop releases the microphone, queued playback, and Live connection. A speaker-only connection also closes after 60 idle seconds; its latest caption can remain visible.

## Input and microphone behavior

Typing from idle connects directly to the same Firebase AI Logic Live model used for voice. It starts **speaker playback only**; it never asks for microphone permission or creates a capture graph. The response is spoken and its transcription appears below Orbit. Type another message to continue that conversation. Start the microphone to speak in the same connection, or type while voice is enabled. A typed message can interrupt a spoken response.

A typed message can be at most 2000 characters, counted in code points. A counter such as "1950/2000" appears from 1800 characters, and longer text is refused with a message instead of being cut. The box clears as soon as a message is sent. If the send fails, the text comes back only when the box is still empty, so it is never merged with a newer message. An end phrase such as "Goodbye!" or "bye." (trailing punctuation and quotes are ignored) closes the session, clears the last reply and shows "Conversation ended. Type or tap the mic to start again."

While cards are open the orb docks at the top and the reply sits beside it in up to three lines; tapping it opens the whole reply (a sheet on iPhone, a popover on the Mac).

Messages shown to the user or returned to the model never contain internal field names or raw library errors. Each client maps them to fixed plain texts (`text.ts` `plainMessage`, `TextRules.kt` `Plain.of`, `OrbitSafety.swift` `orbitMessage`). Empty checks ignore invisible characters, length limits count code points as the backend does, and truncation keeps whole characters.

The input box remains available if microphone permission is denied. A denied microphone request displays a short explanation. It does not force the user to grant access to keep typing. Microphone status is displayed beside the input area. Stop/end releases capture, queued playback, and the Live session. Android stops when backgrounded unless **Background conversation** is enabled. Optional **Hey Orbit** arms a local wake listener and starts Live only after activation; the ongoing notification can stop both modes. See [Android background voice](../platforms/android/android-background-voice.md). Hiding the web tab ends voice. macOS keeps voice while switching windows and stops on hide/close, lock or sleep. iOS stops when backgrounded. Resuming an app never silently restarts recording.

A speaker-only connection closes after 60 seconds without a pending response or playback. The last reply stays visible in standby; the next explicit input reconnects. With Memory off (the default), the model context lives only in the current Live connection: stopping, reconnecting after the idle timeout, or restarting an app starts a fresh model session. With Memory on, Orbit continues the conversation: on the same device it resumes the Live session with its resumption handle for about two hours, and on another device it replays the recent turns as context. See [memory](memory.md). Saved reminders persist independently.

## States

| State | Trigger | Appearance |
| --- | --- | --- |
| Idle | No active conversation and no response yet | Concentric cyan orb with a slow core pulse |
| Connecting | Starting the Live connection or preparing voice | Faster rotating concentric arcs |
| Listening | Capture is enabled and the model is awaiting input | Softly moving radial bars; microphone on |
| Working | A typed/recognized request is pending or a reminder tool is executing | Faster rotating concentric arcs |
| Speaking | Received PCM is queued/playing through the device output | Stronger radial bars and a faster core pulse |
| Standby | No work/audio pending; microphone off, or Android local wake detection armed | Softer resting mark; Say Hey Orbit labels local wake standby |
| Needs attention | Connection, audio, or request error | Warm error color and a short actionable message |

These states follow runtime events. Speaking persists until the audio playback queue drains, even if the server has already finished generating. Working can appear between audio chunks if the model is still responding. Listening indicates enabled capture, rather than a claim that every sample contains recognized speech. The visible microphone status is independent of the animation. A visible pending Google review turns the resting orb amber and displays Awaiting review; it does not itself authorize a write. Web/Mac honor reduced-motion settings; Android animations follow the platform animation scale. Static labels keep the state readable when motion is reduced.

The latest response is ephemeral and scrolls when longer than the compact caption area. Current reminder sync feedback or a conflict can appear inline when relevant. **Use latest saved version** explicitly discards the conflicting local edit and fetches the server version. These are contextual messages on the same screen, not separate navigation destinations. Notes/checklists are session-only cards; reminder cards bind to saved reminder state and expose authenticated actions. Dismiss a card without changing its underlying reminder, or use Clear task cards in the overflow menu. Sign-out still warns about unsynced changes and clears account-private local data.

## Runtime state flow

These are UI states rather than a promise that a network connection exists in every state. In particular, **Standby** can retain a caption after the connection has closed.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Connecting: Explicit text or microphone input
    Standby --> Connecting: Explicit input needs a new connection
    Connecting --> Listening: Microphone is ready
    Connecting --> Working: Typed request is sent
    Connecting --> NeedsAttention: Connection or audio failure
    Listening --> Working: Input or a tool is pending
    Working --> Speaking: Response audio is queued
    Speaking --> Listening: Playback and echo tail finish; microphone on
    Speaking --> Standby: Playback finishes; microphone off
    Speaking --> Working: Typed input interrupts the reply
    Working --> Listening: Turn ends without queued audio; microphone on
    Working --> Standby: Turn ends without queued audio; microphone off
    Standby --> Working: Text reuses the open session
    Listening --> Idle: Stop; no caption to retain
    Speaking --> Standby: Stop; retain latest caption
    Standby --> Standby: Speaker-only idle timeout closes connection
    NeedsAttention --> Connecting: User retries explicitly
    note right of Speaking
        Speaking follows the playback queue,
        not just server generation events.
    end note
```

Stopping with an existing caption can leave Standby instead of Idle. Android's armed local wake listener can also show Standby; [its service lifecycle](../platforms/android/android-background-voice.md#wake-and-recovery-flow) is separate from the Live connection. A pending Google write review temporarily shows **Awaiting review** without authorizing execution.

## Reminder actions

Ask or type “Remind me to stretch in ten minutes,” “List my reminders,” “Complete the parcel reminder,” or “Snooze it by ten minutes.” Use **Settings** to enable notifications. Google Calendar/Gmail use the separate Workspace tool after configuration; Slack remains planned. [Reminders](reminders.md) documents persistence, account ownership, and notification limits.

## Verification

- `frontends/web`: `npm run build`, `npm run test:assistant`, `npm run test:cards`, and `npm run test:reminders`.
- Native Mac: `./scripts/run-macos.sh --build-only`; `./scripts/run-macos.sh --check-typed` exercises the actual controller from idle against Firebase, waits for PCM playback completion and a transcript, and verifies capture stayed off. Its diagnostic playback is muted and no reminder is created.
- Android: `./scripts/run-android.sh --build-only`; typed arithmetic → spoken PCM/transcript was checked on the connected S23 FE, and the user confirmed voice input receives a spoken response. Broader speaker routing and notification cases still need device acceptance. Android Studio is not required.
- iOS: `./scripts/run-ios.sh --build-only` and `python3 scripts/regression.py --suite ios` check compilation. Simulator evidence and physical-device limits are in [the iOS guide](../platforms/ios/README.md).

Firebase reference: [Live input capabilities](https://firebase.google.com/docs/ai-logic/live-api/capabilities), [audio transcriptions](https://firebase.google.com/docs/ai-logic/live-api/configuration).

## Google tasks

Typed and spoken requests use the same `google_workspace` tool for Gmail, Chat, Calendar, Docs, Sheets and Drive. OAuth credentials and encryption keys are backend configuration. **··· → Google accounts and tasks** opens account and pending-task cards on this screen. Every Google write needs a prepared review. Supported changes accept the user's own spoken/typed answer or card action under the [confirmation rules](confirmations.md). Reads and final outcomes are sourced to the selected account. Stopping voice leaves already approved backend work running. See [Google Workspace](../integrations/google-workspace.md) for setup, account ownership, and cross-device behavior.

## Android app actions

Android can also [open Chrome, a website, or a search](../platforms/android/android-app-actions.md) from voice or typed input. Foreground requests open after the spoken acknowledgement; background requests provide an Open Chrome notification to tap.

## Android Live receive scheduling

The current Firebase Android preview SDK implements `LiveSession.receive()` with a nonblocking poll loop and `delay(0)`. Orbit runs that upstream flow on `Dispatchers.IO` and collects events on Main. Collecting the polling loop directly on Main can starve drawing, typed input, and microphone startup, leaving Connecting or Working visible. Android connections time out after 30 seconds; sending has a ten-second limit, and a pending turn with no progress for 75 seconds ends with an actionable error. No Google write is automatically retried by these recovery paths.

## Voice playback stability

All clients use `shared/config/voice.json` for a 4,096-token response ceiling and a 160ms playback buffering target. Browser playback schedules consecutive PCM packets on one continuous timeline, adding pre-roll only after a drained/interrupted stream. Mac playback schedules its initial buffer against the audio host clock and pauses after the queue drains. These small buffers absorb short packet-arrival gaps; they do not guarantee uninterrupted playback across a prolonged network stall.

Android uses a bounded PCM queue with backpressure instead of throwing when a long answer fills a chunk queue. Separate playback/capture workers avoid competing with the SDK response loop. Pre-roll is flushed for short answers at turn completion. Writes and interruption flushes share an epoch-protected, nonblocking path, so old audio cannot race into a new turn. Audio is still processed in memory and is not recorded to disk.

Reply protection is enabled by default on all clients. While Orbit has queued/playing speech and for a 200ms echo tail, microphone callbacks send silence instead of captured samples. The microphone hardware remains active, but those captured samples are discarded locally rather than forwarded. This prevents speaker feedback from being interpreted as a new user turn. The state stays Speaking through the short tail and the dock says **Listening after reply**; listening then resumes automatically.

**Settings** offers **Allow voice interruptions** to restore talk-over behavior, especially with headphones. This is a local workspace setting. With protection on, stop or type to interrupt a reply explicitly. A real server interruption still flushes queued audio. Debug diagnostics identify server interruptions separately from playback underrun counters, without logging speech contents or credentials. Configuration is read when Live connects; restart the conversation to load changed settings.

`npm run test:audio` checks jittery packet scheduling, PCM conversion, drain/rebuffer, interruption cleanup, and output without microphone capture. `./scripts/run-macos.sh --check-sustained` asks the real Live model to count through twenty and finish with an expected word, then waits for the native buffered player to drain. This diagnostic mutes playback and leaves microphone capture off. The sustained check completed with approximately 27 seconds of PCM and its expected final word. Android acceptance records describe complete replies with reply protection. Other speaker/room setups, Bluetooth and physical iOS audio require device checks.

## Local screen awareness

iPhone/iPad returns an unavailable message for screen requests. The following flow applies to web, Android and macOS.

The account menu offers **See my screen** and **Watch my screen**. Orbit requests user approval and OS source selection once per app initialization/account. Later requests reuse that approval/source. **Done · keep screen access** pauses analysis and clears local text; **Stop screen access** revokes access. OS-revoked sources require a new system picker, with app approval still remembered until initialization ends or the user explicitly stops access. The separate local panel owns its question/answer and stops cloud voice before analysis; Android also disarms Hey Orbit. Images and local answers remain on-device, and local analysis has no tools. See [local models, setup, and platform limits](screen-awareness.md).

## Buttons, settings and reviews

The user's speech or typed text can name an unambiguous visible control, answer a prepared review, or request a setting through `orbit_settings`. That tool lists settings, opens panels and prepares changes; the user's answer applies a change. Destructive controls ask for confirmation. OS permissions, passwords and private values require direct interaction. See [confirmations and settings](confirmations.md).

## Managing cards by voice
Orbit can arrange the cards on screen: "minimize the checklist", "make the chart bigger", "bring back the reminders", "close that card", "minimize everything", "clear all cards", "undo". It can't close a card that is waiting for you (a Google review, an approval, a workflow draft or a waiting run); it tells you to handle that on the card. See [task cards](task-cards.md#card-controls).
