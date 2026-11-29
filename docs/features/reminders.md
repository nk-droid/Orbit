# Reminders

1. [Documentation index](../README.md)

Times are resolved in the current device timezone, saved as UTC timestamps with millisecond precision, and converted to the viewing device's local time. See [device time and UTC storage](../architecture/timekeeping.md) for examples, assistant input, migration, and daylight-saving handling.

Orbit supports one-time reminders on web, Kotlin Android, macOS and iOS. Use the same verified Orbit account on each client and run the shared FastAPI backend for sync. No Google Calendar connection or additional Firebase database setup is needed.

## Use it

From `orbit/`, keep `./scripts/run-backend.sh` running, then launch a client with `./scripts/run-web.sh`, `./scripts/run-macos.sh`, or `./scripts/run-android.sh`. Type “Remind me to stretch in 10 minutes” into the input bar, or tap Orbit/the microphone and say it. There is one assistant screen, with no separate reminder page. Real tool results appear as reminder cards; listing reminders shows a scrollable card with pagination. Use the card’s Done, Snooze, Cancel, or Reopen controls, or continue with voice/text requests. Dismissing a card leaves the reminder saved. The overflow menu enables notifications, exposes sync, and handles sign-out.

Ask “List my reminders,” “Move my parcel reminder to tomorrow at five,” “Complete the parcel reminder,” or “Snooze it by ten minutes.” A missing or ambiguous due time should prompt a clarification. Relative durations are calculated when the tool executes; calendar dates use a fresh tool clock. Orbit reads back the resolved title/time and reports whether it synced or is only queued on this device. Review the latest response if speech was misheard. Typed requests work from idle with microphone capture off. Both input methods currently use the cloud Live model; an internet connection is needed to interpret a new natural-language request.

The reminder tool refuses a create, edit or snooze whose due time is more than 60 seconds in the past ("That time has already passed. Ask the user for a time in the future.") or after 9999-12-31T23:59:59Z ("That date is too far in the future."). Dates that don't exist, such as 30 February, and offsets outside Z, ±HH:MM or ±HHMM up to 14:00 are refused with plain messages. Queued outbox changes replay unchanged. The "Upcoming reminders" card lists only pending reminders; completed and cancelled ones appear in reminder history.

An explicitly requested reminder saves directly. Completed/cancelled records remain stored and can be listed by asking for reminder history, or reopened through the assistant. This is reminder status history, not saved conversations. Reopening an already overdue reminder leaves it overdue: reschedule or snooze it for a future alert. New local changes are queued durably once a tool has resolved the request; web and Apple clients can also parse a typed reminder into a local-only draft when their model is ready; Android cannot parse a new request offline. Previously queued edits still survive app restarts and sync later.

## Platform behavior

| Behavior | Web | Android / S23 FE | Native macOS / M5 Air |
| --- | --- | --- | --- |
| Create, view, edit, complete, cancel, snooze, reopen | Typed/spoken commands on the same assistant screen | Same | Same |
| Persistence on device | Account-bound browser storage | App-private preferences | Private Application Support file |
| Shared persistence | FastAPI SQLite on the backend | Same backend | Same backend |
| Sync while open | Every 20 seconds, focus/online events, manual sync, and after changes | Every 20 seconds, resume, manual sync, and after changes | Every 20 seconds, manual sync, and after changes |
| Offline edits | Durable pending outbox | Durable pending outbox | Durable pending outbox |
| Notifications | Browser permission; page must remain open, and browser throttling can delay delivery | Notification permission; OS alarms can run after the app leaves the foreground | OS notifications for the earliest 60 future reminders saved on this Mac |
| Timing control | Browser scheduling and system notification settings | Optional Alarms & reminders access enables exact scheduling; fallback alarms may be delayed | macOS scheduling, Focus, sleep, and notification settings apply |
| Restart/reboot | Reopen the page to reload/sync; overdue reminders can alert once | Restores future cached alarms on boot, package update, time/timezone changes | OS retains scheduled notification requests; reopen to refresh the snapshot |
| Another device edits while this client is fully closed | Fetched when reopened | Existing alarm can remain until next foreground sync | Existing notification can remain until next sync |
| Voice reminder request | Active Firebase Live session and microphone permission | Same; background voice requires the enabled conversation service | Same; hiding/closing, lock, or sleep stops voice |
| Sign out or switch account | Clears the old private cache/outbox and closes current page-created notifications | Clears old cache/outbox and scheduled/delivered alerts | Clears old cache/outbox and scheduled/delivered alerts |

Each device with notifications enabled can alert independently. There is no “notify only one device” routing. Native OS scheduling does not keep an AI conversation or microphone running. Reminders newly received after their due time appear as overdue; native clients schedule future dates, rather than flooding the user with old notifications. Android preserves an already queued inexact alarm after its due time while the OS is waiting to deliver it. Force-stop, device shutdown, permission revocation, and OS battery restrictions can prevent or defer delivery. Notification acceptance and precise timing still need an interactive check on the physical phone/Mac.

There is no background cloud push sync yet. A cancellation on the web cannot retract an already scheduled phone notification while the phone app remains closed. Open Orbit on that device to sync the change. Browser alerts are not a closed-tab service worker or push implementation.

iOS shares the Apple reminder store, durable outbox and `UNUserNotificationCenter` scheduler. The app syncs while active; notification actions include Done and Snooze. Physical-device cold-launch notification acceptance remains pending. See [iOS](../platforms/ios/README.md).

## Save, retry, and sync flow

Normal natural-language interpretation uses cloud Live. Offline capture on web/macOS/iOS uses the local model and an explicit Save draft. Once the client has resolved a valid reminder operation, local persistence and later retries do not need that model session to stay connected.

```mermaid
sequenceDiagram
    actor User
    participant Client as Orbit client
    participant Local as Account cache / durable outbox
    participant API as FastAPI
    participant DB as Private SQLite
    participant OS as Device notifications
    User->>Client: Request a reminder change
    Client->>Client: Resolve time using the current device timezone
    Client->>Local: Persist local view and stable operation UUID
    Local-->>Client: Saved locally, pending sync
    opt Future alert and notification permission available
        Client->>OS: Schedule from the locally saved view
    end
    Client->>API: Send ID token, operation UUID, and expected revision
    API->>DB: Check owner, receipt, and current revision in a transaction
    alt Applied, or identical operation already has a receipt
        DB-->>API: Canonical reminder and saved receipt
        API-->>Client: Acknowledge this operation
        Client->>Local: Remove acknowledged operation and update saved state
        Client-->>User: Synced
    else Connection unavailable or response lost
        Client->>Local: Keep the operation queued
        Note over Client,API: A later sync retries with the same UUID
    else Revision conflict
        API-->>Client: 409 and the current server version
        Client->>Local: Mark conflict, block further edits to this reminder
        Client-->>User: Needs review
        User->>Client: Choose Use latest saved version
        Client->>Local: Discard conflicting queued edits and use saved version
    end
```

Other devices fetch the account's reminder snapshot during their own sync and schedule their own alerts. There is no background push that instantly retracts another device's notification. Reminder retries are safe through Orbit's stored operation receipts; this is different from an uncertain Google write, which must not be replayed automatically.

## Offline changes and conflicts

Every change is persisted locally before the UI calls it saved on this device. The tool result and inline feedback report pending sync until FastAPI acknowledges it. A storage failure leaves the change unsaved and displays an error. Scheduled native alerts follow the locally saved view, including pending offline changes; sync status and notification permission are separate facts.

Operations have stable UUIDs, so retrying after a lost response does not duplicate a reminder. Changes use the current reminder revision. If another device has already changed that revision, the pending edit stops with **Needs review**. Choose **Use latest saved version** in the card or inline message, ask Orbit to list the current reminder, and edit again. Conflict resolution does not silently overwrite the other device. Further changes to that reminder are blocked until the conflict is resolved; other reminders can still sync.

Closing the app preserves the outbox. Signing out warns if any pending changes would be discarded. Synced records stay in the account. Local caches are private files/app storage, not an encrypted offline vault; do not use a shared OS/browser profile for private reminders. Use one active browser tab for reminder editing in this version; simultaneous tab edits share browser storage and are not yet coordinated by a cross-tab transactional store.

## Offline capture

While Orbit can't connect, typing a reminder request ("remind me to call Mum at 6") on web or macOS is read by the device's own model only, checked with the usual time rules, and shown as a **Reminder draft** card. **Save** queues it in the outbox; the card says it will sync when Orbit reconnects. Without an on-device model nothing is sent. Android doesn't offer this yet. See [prefer-on-device features](hybrid-inference.md).

## Backend and configuration

The backend verifies Firebase ID-token signatures, project, identity, time claims, and verified email. Every SQL query and operation is scoped to that verified UID. No reminder request can supply an owner. Titles are plain data, never executable instructions. Live tools get structured results and must not claim a successful server write or enabled alerts without that result.

`backend/.data/orbit.sqlite3` stores reminders and successful idempotency records transactionally. `ORBIT_DB_PATH` can point to another private persistent location. The directory is ignored by source control. Keep backups if the reminders matter. One backend with persistent storage is required; ephemeral hosting or independent SQLite replicas are unsuitable for shared durable state. Firestore remains an architectural option for a later persistence migration.

`shared/config/service.json` defines each client’s API base. Web `/api` proxies to localhost:8000 through Vite. Android and macOS default to `http://127.0.0.1:8000/api`; `run-android.sh` uses `adb reverse tcp:8000 tcp:8000` over USB. For independent phone use, deploy the same backend over HTTPS, update the URL, and rebuild. The phone’s `127.0.0.1` is otherwise the phone itself. Production web hosting must route `/api` to FastAPI. Live audio still goes directly to Firebase, independently of this backend.

The public API and request examples are in [API](../architecture/api.md). Tool instructions are shared in `shared/config/reminder-tool.json`; declarations use each Firebase SDK’s native schema API. Only reminder tools are connected. Calendar, Gmail, and other provider integrations remain separate work.

## Verification and remaining scope

Backend tests cover ownership, persistent writes, all actions, canonical timezone conversion, bad inputs, lost-response retries, operation-ID reuse, revision conflicts, concurrent edits, delayed offline dates, and pagination. Run `.venv/bin/python -m pytest -q` from `backend/` (or `uv run --extra dev pytest -q`). From `frontends/web/`, `npm run test:reminders` exercises the actual outbox with isolated identity/storage/transport and no real user data. All three client builds are checked. A cloud Live diagnostic also verifies the reminder function call and subsequent spoken audio without creating a real reminder.

Interactive acceptance: add a future reminder on one client, wait for **Synced**, open the same account on the other two, grant notification permission, and verify delivery. Repeat with permission denied, a snooze/cancellation, backend offline/restart, and a concurrent edit. Android does not require Android Studio: build/install using the existing command-line runner. No synthetic reminders or personal account changes are made by the automated checks.

Recurrence, location triggers, provider-backed reminders, background push reconciliation, notification action buttons, cross-tab edit coordination, permanent deletion/export, and a complete conversation/action timeline are future work. This implementation does not create calendar events.

SDK/platform references: [Firebase Live function calling](https://firebase.google.com/docs/ai-logic/function-calling), [Android alarms](https://developer.android.com/develop/background-work/services/alarms), [Android notification permission](https://developer.android.com/develop/ui/views/notifications/notification-permission), and [Apple local notifications](https://developer.apple.com/documentation/usernotifications/scheduling-a-notification-locally-from-your-app).
