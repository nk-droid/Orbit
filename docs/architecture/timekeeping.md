# Device time and UTC storage

[Documentation index](../README.md)

Orbit uses the current operating-system/browser timezone and clock. It does not infer a timezone from the server, Firebase account, locale, city, or an existing reminder. Web reads the browser's timezone; Android reads `ZoneId.systemDefault()`; macOS uses `TimeZone.autoupdatingCurrent`.

Reminder `dueAt`, `createdAt`, and `updatedAt` are persisted and returned as **UTC RFC 3339 strings with exactly three millisecond digits**:

```text
2026-11-16T15:00:00.000Z
```

`timezone` keeps the IANA zone in which a reminder was scheduled. It is context, not the display timezone. Each device renders the stored instant in its own current timezone. Changing a device timezone does not move a saved one-off reminder's instant; new or rescheduled reminders use the new device zone.

For example, a reminder requested for 8:30 pm on 16 November 2026 on an India-configured phone is stored once as `2026-11-16T15:00:00.000Z`:

| Device timezone | The same reminder displays as |
| --- | --- |
| Asia/Kolkata | 16 November, 8:30 pm |
| America/New_York | 16 November, 10:00 am |
| America/Los_Angeles | 16 November, 7:00 am |
| UTC | 16 November, 3:00 pm |

## Scheduling and conversion flow

The device clock is read at tool execution time. A saved reminder keeps one instant even when devices display it in different zones.

```mermaid
flowchart TD
    Request["Resolved reminder request"] --> Clock["Read device clock and IANA timezone"]
    Clock --> Kind{"Elapsed duration or calendar time?"}
    Kind -->|"delayMinutes"| Duration["Add elapsed minutes to the device's current instant"]
    Kind -->|"dueLocal"| Rules["Resolve the wall-clock time using device zone rules"]
    Rules --> Valid{"Valid occurrence?"}
    Valid -->|"DST gap or invalid date"| Clarify["Ask for a valid time; do not save"]
    Valid -->|"Repeated time without a confirmed offset"| Offset["Ask which valid UTC offset is intended"]
    Offset --> Rules
    Valid -->|"Unique or explicitly disambiguated"| Instant["Canonical UTC instant"]
    Duration --> Instant
    Instant --> Store["Save UTC RFC 3339 milliseconds and scheduling timezone"]
    Store --> DeviceA["Device A converts UTC using its current timezone"]
    Store --> DeviceB["Device B converts the same UTC using its current timezone"]
```

The `clock` action can perform this resolution without creating a reminder; Google Calendar tools can reuse its converted values. The model cannot override the device zone by supplying storage-level `dueAt` or `timezone` fields at the reminder-tool boundary.

## Assistant input and conversions

All three Live clients expose `manage_reminders` with a read-only **clock** action. It reads the device at call time, without a backend request or reminder creation. Results include UTC `now`, device `timezone`, offset-bearing `localNow`, `localDate`, `weekday`, and `utcOffset`. The model is instructed to read it for current-time questions, calendar dates, today/tomorrow, and Google Calendar work, so a long-lived conversation does not rely on its connection-start clock.

For a calendar-based reminder, the model supplies **dueLocal**, for example `2026-11-16T20:30:00`, without an offset or timezone suffix. The client resolves it using the device's timezone rules, then saves canonical UTC. Model-supplied `dueAt` and `timezone` are rejected at the assistant boundary. Those remain trusted storage/API fields, and older backend clients can still send aware timestamps with offsets.

For an elapsed duration, the model supplies **delayMinutes**. The client adds that duration to the device clock. A duration stays elapsed time across a daylight-saving change; “tomorrow at 9” is a calendar time instead. The model must ask for a missing or ambiguous due time. When another timezone is explicitly requested, it asks for confirmation of the intended device-local time rather than guessing an offset.

The clock action may take `dueLocal` or `delayMinutes` to return a read-only **resolvedTime** with UTC `dueAt`, offset-bearing `localDueAt`, and device `timezone`. Google Calendar tools can copy these converted values into their discovered provider schema. Provider-specific formats are handled at that boundary; OAuth expiry values/durations remain numeric protocol fields. Google writes still need their existing review cards.

Reminder tool results include computed `localDueAt`, `displayTimezone`, and `dueLabel`. The assistant uses those for spoken confirmations instead of interpreting a stored UTC clock as a local clock. Reminder cards use the current device zone as well. Android refreshes display context on system time/timezone broadcasts and resume; macOS observes system timezone changes and activation; web refreshes with its existing clock/focus updates.

## Invalid and repeated local times

Dates and offsets are validated before saving. A local time in a daylight-saving gap is rejected instead of silently moved. A repeated time requires clarification: the client reports the valid `utcOffset` choices, and that optional field selects the confirmed occurrence. An offset that does not apply to the device's zone at that local date/time is rejected.

For example, New York's `2026-11-01T01:30:00` can mean `05:30Z` with `-04:00` or `06:30Z` with `-05:00`. New York's `2026-03-08T02:30:00` does not exist. Web uses the Temporal polyfill, Android uses `java.time` zone rules, and macOS uses strict Gregorian calendar matching; the same fixture cases test all three.

## Existing data and retries

The backend performs an atomic, one-time normalization of existing reminder timestamps and cached operation responses. IDs, ownership, statuses, revisions, notification versions, and receipt hashes stay intact. Canonical storage has millisecond precision; sub-millisecond precision from older clients is discarded, matching Android alarm precision. The existing scheduled instant is preserved to that precision. Formatting an equivalent instant does not re-arm notifications.

Client caches normalize reminder records when read/written. Previously queued operation bodies retain their original timestamp representation until acknowledged: changing an in-flight request could invalidate its saved idempotency fingerprint. The backend accepts these legacy aware timestamps and writes/returns canonical UTC.

A private SQLite snapshot was saved under `.cache/timezone-backups/` before this change. Normalization does not infer what an earlier spoken request intended. A reminder whose actual saved instant was wrong must be explicitly edited; converting its display timezone alone does not reschedule it.

## Verification

`shared/fixtures/timezones.json` covers India, Nepal, UTC, New York winter/summer, Los Angeles day rollover, DST gaps/folds, Samoa's skipped date, invalid dates, and invalid offsets. Checks include:

- `frontends/web`: `npm run test:time`, `npm run test:reminders`, assistant/card/Workspace regressions, and `npm run build`. The reminder check exercises local-time creation, rejects model timezone injection, verifies clock conversion is read-only, and preserves legacy queued bodies.
- Android: `:app:testDebugUnitTest`, `:app:assembleDebug`, and `:app:compileReleaseKotlin`. Tests also change the test JVM's default zone to prove the next clock read uses the new device zone.
- macOS: compile `DeviceTime.swift` with `scripts/check-device-time.swift` and run from `orbit/`; `./scripts/run-macos.sh --build-only` builds the complete app.
- Backend: `uv run --extra dev pytest -q` covers legacy database/receipt migration, retry compatibility, canonical storage, equivalent timestamps, and existing reminder/Google ownership behavior.

The updated Android app was installed on the S23 FE. A read-only Live question returned the phone’s actual local time and Asia/Kolkata timezone; backend health and adb forwarding were verified. All 47 backend tests and nine Android tests passed, along with the shared Swift/web fixtures, web regressions, and all three builds.

After updating, start a new Live connection. Refresh the web tab and relaunch the built Mac app to load the new schema and instructions.
