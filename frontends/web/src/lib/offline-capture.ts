import { Schema } from 'firebase/ai'
import { deviceClock, deviceTimezone, localTimestamp, reminderSchedule } from './device-time'
import { codePointLength, isBlank, truncate } from './text'
import { HybridError, hybridSettings, runHybrid, warmHybrid, type HybridDeps, browserDeps } from './hybrid-task'

/**
 * Offline reminder capture (hybrid-inference spec, slice 3): while the Live session can't connect, a typed reminder
 * request is read by this device's own model only. The result is a draft the user saves; nothing is sent anywhere.
 */
const config = hybridSettings.tasks.offline_reminder
export interface ReminderDraft { title: string; dueLocal?: string; delayMinutes?: number; dueAt: string; localDueAt: string; source: 'on_device' }

/** "in 20 minutes", "after an hour", "2 hours from now". Keep in step with OfflineCaptureModel on Mac and iOS. */
const RELATIVE_TIME = /\b(?:in|after)\s+(?:about\s+)?(?:an?|half|one|two|three|four|five|six|ten|fifteen|twenty|thirty|\d+)\b[^.]{0,16}?\b(?:min|hour|hr|day|week)|\bfrom now\b/i

export function isReminderRequest(text: string) {
  const value = text.toLowerCase().replace(/[’']/g, "'")
  return !isBlank(value) && codePointLength(value) <= config.localChars && config.keywords.some(word => value.includes(word))
}

const schema = Schema.object({ properties: { isReminder: Schema.boolean(), title: Schema.string(), delayMinutes: Schema.number(), dueLocal: Schema.string() }, optionalProperties: ['title', 'delayMinutes', 'dueLocal'] })

/** Throws HybridError('local_unavailable') without a local model: the cloud is never used for this task. */
export async function draftReminder(text: string, now = new Date(), zone = deviceTimezone(), deps: HybridDeps = browserDeps): Promise<ReminderDraft | null> {
  const clock = deviceClock(now, zone)
  const prompt = `Current local time: ${clock.localNow} (${clock.weekday}, ${zone}).\nThe user typed: ${text}`
  const result = await runHybrid<{ isReminder: boolean; title?: string; delayMinutes?: number; dueLocal?: string }>({ task: 'offline_reminder', prompt, schema,
    validate: value => typeof value?.isReminder === 'boolean' }, deps)
  const value = result.value
  if (!value.isReminder || typeof value.title !== 'string' || isBlank(value.title)) return null
  if (result.source !== 'on_device') throw new HybridError('failed', 'This needs an on-device model.')
  const delay = typeof value.delayMinutes === 'number' && value.delayMinutes > 0 ? { delayMinutes: Math.round(value.delayMinutes) } : null
  const local = typeof value.dueLocal === 'string' && value.dueLocal ? { dueLocal: value.dueLocal.length === 16 ? `${value.dueLocal}:00` : value.dueLocal } : null
  // A local model can return both. The user's own words decide: a delay only when they asked for one.
  const args: Record<string, unknown> = (delay && local ? (RELATIVE_TIME.test(text) ? delay : local) : delay ?? local) ?? {}
  // The same rules the reminder tool applies, before anything is shown (requirement 5.3).
  const schedule = reminderSchedule(args, now, zone)
  if (!schedule.dueAt) throw new HybridError('invalid_output', 'Orbit couldn’t tell when to remind you. Try “remind me at 6 pm to …” or “in 20 minutes”.')
  if (Date.parse(schedule.dueAt) <= now.getTime()) throw new HybridError('invalid_output', 'That time has already passed. Try another time.')
  return { title: truncate(value.title.trim(), 80), ...args, dueAt: schedule.dueAt, localDueAt: localTimestamp(schedule.dueAt, zone), source: 'on_device' } as ReminderDraft
}

/** Call once when the app opens: offline capture must not need the network for its own code. */
export const prepareOfflineCapture = () => warmHybrid()
