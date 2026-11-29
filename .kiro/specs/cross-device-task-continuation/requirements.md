# Requirements: cross-device task continuation

Status: Implemented on the backend and all clients; broader real-device acceptance remains open. See [feature guide](../../../docs/features/task-continuation.md).

Derived from `design.md` (design-first). The first vertical slice is the `reminder_plan` task kind on web, Android, macOS and iOS. "The system" means the Orbit backend together with the Orbit client the user is using.

**Glossary**

| Term | Meaning |
| --- | --- |
| Device | One Orbit installation for one signed-in account, registered with the backend |
| Task | A server-owned record with steps, status, revision and an append-only event log |
| Checkpoint | The full task state at a revision, as returned by the backend |
| Consequential step | A step whose effect changes data outside the task. In the slice: `reminder.create` |
| Command | A client request that changes a task. It carries a `commandId` and `expectedRevision` |

## Requirement 1: Authenticated device identity

**User story:** As a user, I want each of my Orbit installations to be recognised as a distinct device of my account, so that task indicators and approvals show where things actually happened.

1.1 WHEN a verified user signs in on a client without a valid device credential, THE system SHALL register the installation and return a device ID and a one-time credential, storing only a hash of the secret.

1.2 WHEN a client re-registers with an installation ID already registered to the same account, THE system SHALL keep the device ID, issue a new secret, and invalidate the previous secret.

1.3 WHEN a task request is received, THE system SHALL require both a valid Firebase ID token for a verified email and a device credential whose device belongs to that token's account and is active.

1.4 IF the device credential is missing, malformed or does not match, THEN THE system SHALL reject the request with 401 and code `device_unregistered`, and the client SHALL re-register once and retry the same command.

1.5 IF the device is revoked, THEN THE system SHALL reject the request with 403 and code `device_revoked`, and the client SHALL stop sending task commands, clear its task outbox, and tell the user this device was removed.

1.6 WHEN a user revokes a device or signs out, THE system SHALL mark that device revoked so its credential is no longer accepted.

1.7 THE system SHALL never accept a device ID or account ID supplied in a request body as the acting device or account.

1.8 WHEN a user lists devices, THE system SHALL return only that account's devices, with platform, display name, status, last-seen time, a server-computed online flag, and a flag marking the calling device.

## Requirement 2: Shared task and event schemas

**User story:** As a developer, I want one schema for tasks, events, commands and devices, so that all clients and the backend agree on meaning.

2.1 THE system SHALL define device, task, task-event and task-command JSON Schemas in `shared/schemas/`, and the backend SHALL validate every command against the command schema and reject unknown fields with 422.

2.2 THE system SHALL bound task fields: title 1–120 characters, summary at most 1000, step title 1–200, 1–12 steps, at most 10 `reminder.create` steps.

2.3 THE system SHALL derive each step's `consequential` flag from its kind on the server, and SHALL ignore any client-supplied value.

2.4 WHEN a client creates or revises a `reminder.create` step, THE client SHALL resolve the due time with its existing device-time rules, and THE system SHALL store the due instant in UTC together with the IANA timezone.

2.5 WHEN any client displays a reminder step, THE client SHALL show the stored instant in the viewing device's timezone and also name the stored timezone when it differs.

2.6 THE system SHALL give each task event a per-task sequence number that starts at 1, has no gaps, and is never changed after it is written.

2.7 THE system SHALL publish the status labels and the allowed status transition table in shared configuration and fixtures, and every client SHALL use those labels.

## Requirement 3: Persistent task checkpoints

**User story:** As a user, I want my task progress saved on the server, so that I can close a device and continue on another from the same point.

3.1 WHEN a command is accepted, THE system SHALL persist the new checkpoint and its events in the same transaction before responding.

3.2 WHEN a client opens Orbit or regains connectivity, THE client SHALL fetch active tasks and display the latest server checkpoint for each.

3.3 WHILE a client is offline, THE client SHALL display the last checkpoint it received, labelled with the time it was last confirmed.

3.4 WHEN a client receives events whose first sequence number is not one more than its stored last sequence, THE client SHALL discard its local copy and fetch the full checkpoint.

3.5 THE system SHALL keep a step that the server has confirmed as `succeeded` unchanged by any later command. A checklist step confirmed `done` SHALL change only through an explicit user action that records a `step.reopened` event.

3.6 WHEN the user signs out or a different account signs in, THE client SHALL delete the previous account's cached checkpoints and outbox from the device.

3.7 THE system SHALL keep terminal tasks visible in the active list for 7 days and retain them for 30 days.

## Requirement 4: Idempotent action execution

**User story:** As a user, I want retries after network problems never to duplicate my reminders or repeat a change.

4.1 WHEN the system receives a command whose command ID it has already processed for the same account with an identical body, THE system SHALL return the original response marked `replayed`, without applying the command again.

4.2 IF a command ID is reused with a different body, THEN THE system SHALL reject it with 409 `command_reused` and change nothing.

4.3 IF a command's expected revision differs from the task's current revision, THEN THE system SHALL reject it with 409 `revision_conflict` and include the current checkpoint.

4.4 WHEN the system executes a `reminder.create` step, THE system SHALL use a reminder ID allocated when the step was planned and an operation ID derived from the task, the step and the approval digest, and SHALL record the reminder and the step result in one transaction.

4.5 WHEN execution is interrupted (process restart, crash or timeout) and later resumed, THE system SHALL resume unfinished steps and SHALL create each step's reminder at most once.

4.6 IF a reminder step cannot be applied because of validation or a conflict, THEN THE system SHALL mark that step `failed` with a reason, continue with the remaining steps, and move the task to `needs_attention`.

4.7 THE system SHALL NOT retry a failed consequential step automatically. Retrying requires a revision and a new approval.

## Requirement 5: Explicit approval for consequential actions

**User story:** As a user, I want nothing consequential to happen until I approve the exact plan on one of my devices.

5.1 WHEN a task with consequential steps is submitted, THE system SHALL compute a digest over the consequential steps and the task revision, set the approval decision to pending, and set an expiry 24 hours ahead by default.

5.2 THE system SHALL execute consequential steps only after an `approve` command whose digest and expected revision match the current pending approval.

5.3 THE `manage_tasks` model tool SHALL NOT expose approve, reject, step-marking or focus operations, and THE system SHALL reject an `approve` or `reject` command whose source is `assistant` with 403 `user_action_required`.

5.4 WHEN a client shows an approval control, THE client SHALL display every field covered by the digest: each step's title, local and stored-timezone due time, and the number of reminders to be created.

5.5 WHEN a plan is revised while approval is pending, THE system SHALL clear the approval and return the task to `draft`. Any device that then sends the old digest SHALL receive 409 `approval_stale` and the current checkpoint.

5.6 WHEN a checklist step changes while approval is pending, THE system SHALL keep the approval pending, recompute the digest for the new revision, and leave the expiry unchanged.

5.7 WHEN two devices approve the same pending approval concurrently, THE system SHALL execute the steps once. The second request SHALL receive either the replayed result (same command ID) or 409 with the current checkpoint.

5.8 WHEN the approval expiry passes without a decision, THE system SHALL mark the task `expired` and SHALL reject any later approval.

5.9 WHEN a user rejects a pending approval, THE system SHALL record the rejecting device and optional reason, and return the task to `draft` without executing anything.

## Requirement 6: Recovery after temporary network failure

**User story:** As a user, I want my actions on a device to be delivered once connectivity returns, without repeating them by hand.

6.1 WHEN a user or the assistant issues a command, THE client SHALL first store it durably in the task outbox and then send it.

6.2 IF sending fails because of a network error, timeout or 5xx response, THEN THE client SHALL keep the command and retry the identical body with backoff from 2 to 60 seconds, and also when the device comes online or the app returns to the foreground.

6.3 IF the server rejects a command with 400, 403, 404, 409 or 422, THEN THE client SHALL stop retrying it, keep it marked with the error and any current checkpoint, and offer to discard the local change.

6.4 THE client SHALL send a task's commands in the order they were created, and SHALL NOT send a later command for that task until the earlier one is acknowledged or discarded.

6.5 WHILE a command is unacknowledged, THE client SHALL show it as a pending local intent ("Saved on this device" or "Sending…") and SHALL NOT show a status that only the server can confirm.

6.6 WHEN the app restarts with commands in the outbox for the signed-in account, THE client SHALL resume sending them.

6.7 IF a queued command reaches the server after its task has become terminal or changed revision, THEN THE system SHALL reject it without effect, and THE client SHALL show the current checkpoint.

## Requirement 7: Accurate device ownership and task-status indicators

**User story:** As a user, I want to see where a task started, where it's being continued, and who approved it.

7.1 WHEN any client displays a task, THE client SHALL show the status label, the origin device name, and "(this device)" when the origin is the viewing device.

7.2 WHEN a user chooses "Continue here", THE system SHALL record that device as the focus device, and every client SHALL show "Continuing on {device}" with the server's online indicator.

7.3 WHEN an approval is granted or rejected, THE client SHALL show the deciding device's name and the local decision time.

7.4 THE system SHALL compute device online state from server time and last authenticated contact (online if seen within 45 seconds), and clients SHALL NOT derive it from their own clocks.

7.5 WHEN a referenced device has been revoked, THE client SHALL show its name with "(removed)".

7.6 WHEN polling first detects that a task needs approval and the approval was requested by a different device, THE client SHALL show a local notification, if the user has allowed notifications.

7.7 THE focus device SHALL be informational only and SHALL NOT block commands from the user's other devices.

## Requirement 8: Consistent behaviour across platforms

**User story:** As a user, I want the same task to look and behave the same on web, Android, macOS and iOS.

8.1 THE web, Android, macOS and iOS clients SHALL each implement registration, the task outbox, polling, the task card, and the `manage_tasks` tool for the `reminder_plan` kind before any second task kind is added.

8.2 THE clients SHALL use the same shared labels, limits, command types and error codes from `shared/config/task-tool.json`.

8.3 Each client's test suite SHALL replay the shared contract fixture `shared/fixtures/task-contract.json` and the transition fixture `shared/fixtures/task-transitions.json`, and SHALL produce the same parsed status, indicators and outbox decisions.

8.4 WHERE a platform cannot support a behaviour (for example, background polling on web), THE client SHALL say so in the UI, and the behaviour SHALL be listed in `docs/features/task-continuation.md`.

8.5 WHEN a created reminder step succeeds, THE existing reminder store on every client SHALL show the reminder after its next sync, without a separate task-specific reminder path.

## Requirement 9: iPhone and iPad as devices

9.1 THE backend device registry and every client type SHALL accept the platform `ios` (`orbit/devices.py`, the web `DeviceRef`, `shared/config/device-tool.json` platforms and aliases).
9.2 An iPhone or iPad SHALL be a target for `show_card` device commands. Opening a page SHALL still target a Mac.
9.3 Reminder alerts on iOS SHALL use `UNUserNotificationCenter` with the same Done and Snooze actions, SHALL show while Orbit is open, and SHALL be enabled only from the user's tap on Enable notifications. A declined permission SHALL point to Settings → Notifications.
9.4 Task approval, the outbox and sign-out checks SHALL behave on iOS exactly as on the Mac.

## Offline and concurrent-device edge cases (required behaviour)

| # | Scenario | Required outcome | Covered by |
| --- | --- | --- | --- |
| E1 | Server commits, response lost, client retries | Replay with the same response; one effect | 4.1, 6.2 |
| E2 | Two devices approve at the same moment | One execution; the other gets a replay or 409 | 5.7 |
| E3 | Device A revises while device B taps Approve on the old card | B gets `approval_stale` and the refreshed card; nothing runs | 5.5 |
| E4 | Device B ticks a checklist step while A approves | A's approval may fail as stale (revision moved); A sees the refreshed card; the digest is valid again on retry | 5.6, 4.3 |
| E5 | Offline device queues Approve; meanwhile the task is cancelled or expired | Rejected on reconnect; card shows the terminal state; queued change can be discarded | 6.7, 5.8 |
| E6 | Backend restarts during execution | Resumes; each reminder is created at most once | 4.5 |
| E7 | Reminder ID already used with different content | Step fails as a conflict; task needs attention; no automatic retry | 4.6, 4.7 |
| E8 | Step 2 of 3 fails | Step 1 stays succeeded; step 3 still runs; task needs attention | 4.6, 3.5 |
| E9 | Device revoked while offline with queued commands | 403 on reconnect; outbox cleared; user told | 1.5 |
| E10 | Sign-out with unsent commands | Existing warning; outbox and cache deleted; device revoked | 3.6, 1.6 |
| E11 | Different account signs in on the same device | Previous account's tasks and outbox removed before any display | 3.6 |
| E12 | Client missed events (long sleep) | Gap detected; full checkpoint fetched | 3.4 |
| E13 | Responses arrive out of order | Client keeps the checkpoint with the highest revision | 3.2 |
| E14 | Client clock is wrong | Expiry and online state come from server time | 5.8, 7.4 |
| E15 | Devices in different timezones | Same instant; each shows local time plus the stored zone | 2.4, 2.5 |
| E16 | Concurrent registration with the same installation ID | One device row; the last secret wins; earlier secret gets 401 and re-registers | 1.2 |
| E17 | Another account guesses a task ID | 404; no data | 1.3, 1.7 |
| E18 | Model tries to approve through `manage_tasks` | Operation not available; a forged `source=assistant` approve gets 403 | 5.3 |
| E19 | Command sent while the task is executing | 409 `task_busy`; client retries after the next poll | 4.3, 6.3 |
| E20 | Same device, two windows or tabs | Shared outbox per account; one sender at a time (web uses `navigator.locks`, as the reminder alerts do) | 6.4 |

## Non-requirements for this slice

Push notifications, Google step kinds, executing device-local actions on another device, persistent conversation transcripts, per-device key-pair signatures, and production deployment.
