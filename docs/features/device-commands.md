# Doing things on your other devices

When you're signed in to Orbit with the same account on more than one device, you can ask one device to act on another. For example, from the phone: "show the sales graph on my Mac", "put this checklist on my phone", or "open example.com on my Mac".

## What works

| Action | Targets | What happens on the target |
| --- | --- | --- |
| `show_card` (note, checklist or chart) | web, Android, macOS, iOS | The card appears straight away, with the same validation as a card Orbit shows locally |
| `open_url` | macOS only | A card asks "Open on this Mac?" with **Open in Chrome** and **Dismiss**. Nothing opens until you tap Open on the Mac. An address without a scheme, such as `example.com`, opens as https |

The sending device doesn't draw the card itself. It shows a short note with the real outcome: "Shown on Mac (Studio).", "Waiting for you to tap Open on Mac (Studio).", "Mac (Studio) isn't open right now…", or the error. The assistant says the same.

## How it works

1. The assistant calls `use_device` (`shared/config/device-tool.json`) with `operation: send`, the device as you said it ("mac", "phone", "web", or the device's name), and the action.
2. The backend (`backend/src/orbit/device_commands.py`) resolves the device among **your own active devices**, excluding the sending device. It checks that the device can do the action and validates the card or link, then queues the command.
3. The target polls its inbox while Orbit is open: every 4 s in the foreground and every 10 s otherwise (a hidden web tab, a background Android process, or a Mac window that isn't frontmost). It leases each command for 30 s, runs it with its own local code, and reports the outcome. A lease that runs out without a report makes the command available again. The target remembers outcomes in memory, so a redelivered command re-sends its result instead of running twice.
4. The sender waits up to 8 s for an outcome, then reports what it knows. Ask "did it work?" and the assistant reads the outcome with `operation: status`.

A command that no device picks up within 5 minutes expires and never runs late. A page waiting for a tap on the Mac expires after an hour. Closing that card without tapping Dismiss leaves it waiting until then.

Name matching works like this. An exact ID or name wins first. A platform word comes next: "mac", "macbook", "laptop" and "computer" mean macOS, and "phone" and "mobile" can match Android or iOS; "iPhone", "iPad" and "tablet" match iOS. Part of a device name also matches. If two devices match and exactly one is online, Orbit picks that one. Otherwise the assistant is told to ask which one you mean.

## Limits

- **Orbit must be open on the target.** There are no push notifications, so a Mac with Orbit closed, or an Android phone whose Orbit process was stopped, can't receive anything. The command waits up to 5 minutes and then expires.
- **Supported commands are limited to two actions.** Showing cards and opening a page on the Mac. Other device-local actions (screen capture, Chrome profiles, reminders on a specific device) are not included. Reminders sync to every device.
- **The assistant can't tap for you.** The tool has no approve, tap or open-here operation, and only the target device can report an outcome.
- **At most 20 commands** can wait for any one device at a time.

## API

All routes need the verified Firebase token and a registered device credential (`X-Orbit-Device`), the same as `/api/tasks`.

| Route | Purpose |
| --- | --- |
| `GET /api/device-commands/devices` | Your other active devices: `id`, `displayName`, `platform`, `online`, `actions` |
| `POST /api/device-commands` | `{operationId, device, action: show_card/open_url, args}`. Retrying with the same `operationId` returns the same command |
| `GET /api/device-commands/inbox` | This device's waiting commands, leased for 30 s, with `args` |
| `GET /api/device-commands/{id}` | A command's status: `queued`, `delivered`, `needs_tap`, `done`, `declined`, `failed` or `expired` |
| `POST /api/device-commands/{id}/result` | Target only: `{status: done/needs_tap/failed/declined, message?}` |

## Checks

- `backend/tests/test_device_commands.py`: ownership, resolution, platform rules, URL and card validation, idempotency, leases, expiry and the tap flow.
- `npm run test:device-commands`: the real web store and card deck with a scripted transport.
- `npm run live:device-commands` (run by `scripts/regression.py --real`): two web devices and a Mac stand-in against the real backend.
- Android `DeviceCommandModelTest`.
- `scripts/check-device-commands.swift`.

The iOS Simulator manual record includes a note delivered to the Mac. Physical-phone-to-Mac page opening remains unverified. That needs both signed in to one account against a backend both can reach (see [running](../getting-started/running.md)).
