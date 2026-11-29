# Task continuation across devices

1. [Documentation index](../README.md)

Start a plan on one Orbit device and finish it on another. A task is saved on the Orbit server, so approvals, results and progress are the same on web, Android, macOS and iOS. The first task kind is a **reminder plan**: a short list of checklist steps and reminders. Spec: `.kiro/specs/cross-device-task-continuation/`.

iOS uses the shared Swift task store, device identity and card implementation. Simulator/build evidence and physical-device acceptance limits are in [the iOS guide](../platforms/ios/README.md).

## How it works

1. Ask Orbit for a plan ("Help me prepare for Friday's trip: pack, and remind me Thursday 8 pm and Friday 7 am"). The assistant calls `manage_tasks` to create a draft and then submits it. It can't approve, reject, tick steps or move the task to another device.
2. A **task card** appears on this device and, within a few seconds, on your other signed-in devices. It lists every step. Each reminder shows its time in the viewing device's zone, and names the zone it was set in when that differs.
3. Review the plan and approve on any device through the card or your own supported spoken/typed answer. Approval is bound to the exact steps on the card (a digest of them) and to the task's revision. Nothing is created before then.
4. The server creates each reminder exactly once, in the same transaction that records the step result. Every device then shows the real result of each step ("Reminder created", or why it failed). The existing reminder sync shows the new reminders.
5. **Continue here** marks this device as the one you are using. It is informational and never blocks the others. Tick checklist steps on any device. The task completes when every step is done.

```mermaid
sequenceDiagram
  actor U as You
  participant W as Web (origin)
  participant S as Orbit server
  participant A as Android (approver)
  U->>W: "Plan Friday's trip…"
  W->>S: create, submit (source: assistant)
  S-->>W: awaiting approval
  A->>S: poll
  S-->>A: awaiting approval (notification)
  U->>A: Approve (digest + revision of the card on screen)
  A->>S: approve
  S->>S: create each reminder once
  S-->>A: in progress, steps succeeded
  W->>S: poll
  S-->>W: "Approved on Android phone"
```

## What every card shows
| Line | Source |
| --- | --- |
| Status: Draft, Needs your approval, Applying, In progress, Done, Needs attention, Cancelled, Expired | `shared/config/task-tool.json` |
| "Started on {device}" and "(this device)" | the task's origin device |
| "Continuing on {device}" with an online dot | the focus device; online means seen in the last 45 seconds by the server clock |
| "Approved on {device}" or "Rejected on {device}", with the local time | the deciding device |
| "{device} (removed)" | a device revoked from another device |
| "Sending from this device…" or "Saved on this device and will send when Orbit is online" | your unacknowledged change |
| "Last confirmed {time}" | shown while offline |

Device names, online state and "this device" come from the latest server response. They are never guessed locally, so a wrong device clock can't change them.

## Devices and security
- Each installation registers once after you sign in. The server issues a credential (`<deviceId>.<secret>`), stores only a hash of the secret and returns the secret once. Every task request needs your Firebase sign-in token **and** the device credential, and both must belong to the same account.
- Credentials are stored: web `localStorage` (per account; same exposure as the reminder cache), Android in `noBackupFilesDir`, macOS in the login keychain (`com.orbit.macos.device`).
- Signing out revokes the device and deletes the local tasks and unsent changes. Another device can revoke a device with `POST /api/devices/{id}/revoke`; that device is told on its next request and stops.
- The assistant can only create, revise, submit, cancel, get and list. A forged approval from the assistant is refused by the server (`user_action_required`). Task titles and summaries are treated as data, never as instructions.

## Offline and failures
- Every change goes into a durable outbox first, then is sent in order per task. A lost response is safe: the retry carries the same command ID and the server returns the original result without repeating it.
- Network errors, timeouts, 5xx and `task_busy` are retried (2 s doubling to 60 s, and when the device comes online or the app returns to the foreground). Other rejections are final: the card says "Changed on another device. Review the latest version." and offers **Discard my change**.
- If the plan changes while you are about to approve (another device revised it), the approval is refused (`approval_stale`) and the card refreshes. Ticking a checklist step keeps an approval pending with a new digest; revising the plan clears it.
- An approval expires after 24 hours (`ORBIT_TASK_APPROVAL_SECONDS`). If the backend restarts while reminders are being created, it resumes on start and on the next read; each reminder is still created once.
- A step that fails (for example a reminder ID that is already taken) is marked failed, later steps still run and the task moves to **Needs attention**. It is never retried automatically. Revise the plan and approve again.

## Platform limits
- **No push notifications.** You learn about an approval request when the app next polls: every 4 s while visible, and on Android and macOS every 60 s while the process runs. Orbit then posts a local notification (browser notifications need permission and an open tab).
- **Web doesn't poll while the tab is hidden.** It catches up as soon as the tab is visible again.
- Two browser tabs share one outbox and one sender (`navigator.locks`).
- Android and macOS show covered cards as strips, so a card's local scroll position resets when it is raised.
- Device-local actions (such as opening Chrome on a Mac from a phone) are not part of this feature.

## Endpoints
See [API](../architecture/api.md#devices-and-tasks). Tool definition and shared labels: `shared/config/task-tool.json`.

## Testing
| Layer | Command |
| --- | --- |
| Backend scenarios (E1–E19), device registry | `cd backend && .venv/bin/python -m pytest tests/test_tasks.py` |
| Backend state-machine property test (invariants I1–I6, replay, crash recovery, isolation) | `.venv/bin/python -m pytest tests/test_tasks_properties.py` (`ORBIT_PROPERTY_EXAMPLES=200 ORBIT_PROPERTY_STEPS=40` for CI effort) |
| Contract fixture the clients replay | `.venv/bin/python -m pytest tests/test_task_contract.py` (`ORBIT_UPDATE_FIXTURES=1` to regenerate `shared/fixtures/task-contract.json`) |
| Web store, card and device identity | `cd frontends/web && npm run test:tasks` and `npm run test:tasks-properties` |
| Web store against the real backend on two simulated devices | `npm run live:tasks` (also run by `python3 scripts/regression.py --real`) |
| Android | `cd frontends/android && ./gradlew testDebugUnitTest` (`TaskContractTest`, `TaskOutboxTest`) |
| macOS | `python3 scripts/regression.py --suite macos` runs `scripts/check-tasks.swift` |

## Manual acceptance (still to run on real devices)
Run these with at least two signed-in devices and tick them off:

- [ ] Web creates a plan; Android shows the card and a notification; approve on Android; macOS shows "Approved on Android phone" and the new reminders; **Continue here** on the Mac, then finish the checklist.
- [ ] Approve on Android with the phone offline (airplane mode), then reconnect: delivered once, two reminders, no duplicates.
- [ ] Revise on web while Android still shows the old card; approving on Android is refused and the card refreshes (E3).
- [ ] Revoke the Mac from Android, then act on the Mac: it is told it was removed and its unsent changes are cleared (E9).
- [ ] Restart the backend during a 10-step plan: it resumes and each reminder exists once (E6).
- [ ] Phone in a different timezone from the Mac: the same instant shows in each device's local time with the stored zone named (E15).
- [ ] Sign out with an unsent change: the warning appears, then local tasks and the device credential are deleted (E10).

To have another device *do* something (show a graph on the Mac, open a page there), see [device commands](device-commands.md). Task plans themselves don't yet include device-targeted steps.
