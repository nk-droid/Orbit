import { Temporal } from '@js-temporal/polyfill'

export const deviceTimezone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
/** 9999-12-31T23:59:59Z and 0001-01-01T00:00:00Z in epoch milliseconds: the range the backend and every client can store. */
export const MAX_EPOCH_MS = 253_402_300_799_000
export const MIN_EPOCH_MS = -62_135_596_800_000
export const TOO_FAR = 'That date is too far in the future.'
export const NO_SUCH_DATE = 'That date doesn\u2019t exist.'
function checkedInstant(text: string): Temporal.Instant {
  let instant: Temporal.Instant
  try { instant = Temporal.Instant.from(text) } catch { throw new Error(NO_SUCH_DATE) }
  const ms = instant.epochMilliseconds
  if (ms > MAX_EPOCH_MS) throw new Error(TOO_FAR)
  if (ms < MIN_EPOCH_MS) throw new Error(NO_SUCH_DATE)
  return instant
}
export function utcTimestamp(value: string | Date): string {
  let text: string
  try { text = value instanceof Date ? value.toISOString() : value } catch { throw new Error(NO_SUCH_DATE) }
  if (!/T.*(?:Z|[+-]\d{2}:\d{2})$/.test(text)) throw new Error('A timestamp must include an offset.')
  return checkedInstant(text).toString({ smallestUnit: 'millisecond', roundingMode: 'trunc' })
}
export function localTimestamp(value: string, zone = deviceTimezone()): string {
  try { return checkedInstant(value).toZonedDateTimeISO(zone).toString({ smallestUnit: 'millisecond', timeZoneName: 'never' }) }
  catch (error) { throw error instanceof Error && (error.message === TOO_FAR || error.message === NO_SUCH_DATE) ? error : new Error(NO_SUCH_DATE) }
}
export function deviceClock(now = new Date(), zone = deviceTimezone()) {
  const instant = Temporal.Instant.from(now.toISOString()), local = instant.toZonedDateTimeISO(zone)
  return { now: utcTimestamp(now), timezone: zone, localNow: localTimestamp(now.toISOString(), zone), localDate: local.toPlainDate().toString(),
    weekday: new Intl.DateTimeFormat('en', { weekday: 'long', timeZone: zone }).format(now), utcOffset: local.offset }
}
export const deviceTimeInstruction = () => 'Device clock: ' + JSON.stringify(deviceClock()) + '. For any current-time/date question, relative calendar date, or Google Calendar task, call manage_reminders with action=clock for a fresh device clock. The UTC now field is not the local clock.'

/** Accepts Z, ±HH:MM and ±HHMM (hours up to 14, minutes up to 59, at most 14:00 in total) and returns ±HH:MM, or null. */
export function normalizeOffset(value: unknown): string | null {
  if (typeof value !== 'string') return null
  if (value === 'Z') return '+00:00'
  const match = /^([+-])(\d{2}):?(\d{2})$/.exec(value)
  if (!match) return null
  const hours = Number(match[2]), minutes = Number(match[3])
  if (hours > 14 || minutes > 59 || hours * 60 + minutes > 840) return null
  return `${match[1]}${match[2]}:${match[3]}`
}
const BAD_OFFSET = 'That time zone offset isn\u2019t valid.'
/** Resolve a wall time on this device; reject DST gaps and ask for an offset during folds. */
export function resolveLocal(value: string, offset?: string, zone = deviceTimezone()): string {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::[0-5]\d(?:\.\d{1,3})?)?$/.test(value)) throw new Error('Use a date and time like 2026-03-05T14:30:00, without a time zone or offset.')
  const wanted = offset === undefined ? undefined : normalizeOffset(offset)
  if (offset !== undefined && !wanted) throw new Error(BAD_OFFSET)
  let local: Temporal.PlainDateTime
  try { local = Temporal.PlainDateTime.from(value, { overflow: 'reject' }) } catch { throw new Error(NO_SUCH_DATE) }
  if (local.year < 1 || local.year > 9999) throw new Error(NO_SUCH_DATE)
  let candidates: Temporal.ZonedDateTime[]
  try {
    candidates = ['earlier', 'later'].map(disambiguation => local.toZonedDateTime(zone, { disambiguation: disambiguation as 'earlier' | 'later' }))
      .filter(zoned => zoned.toPlainDateTime().equals(local))
      .filter((item, index, all) => all.findIndex(other => other.epochNanoseconds === item.epochNanoseconds) === index)
  } catch { throw new Error(NO_SUCH_DATE) }
  if (!candidates.length) throw new Error(`That local time does not exist in ${zone} because the clock changes. Ask for another time.`)
  const matching = wanted ? candidates.filter(item => item.offset === wanted) : candidates
  if (matching.length !== 1) throw new Error(wanted ? `That UTC offset doesn\u2019t match this time in ${zone}. Available offsets: ${candidates.map(item => item.offset).join(', ')}.` : `This time happens twice in ${zone} because the clocks change. Ask which one the user means, then give the UTC offset (${candidates.map(item => item.offset).join(' or ')}).`)
  return utcTimestamp(matching[0].toInstant().toString())
}

export function reminderSchedule(args: Record<string, unknown>, now = new Date(), zone = deviceTimezone()): { dueAt?: string; timezone?: string } {
  if (args.dueAt !== undefined || args.timezone !== undefined) throw new Error('Orbit uses this device\u2019s time zone. Give a local date and time or a number of minutes.')
  if (args.dueLocal !== undefined && args.delayMinutes !== undefined) throw new Error('Give either a date and time or a number of minutes, not both.')
  if (args.delayMinutes !== undefined) {
    if (args.utcOffset !== undefined) throw new Error('A number of minutes can\u2019t be combined with a UTC offset.')
    if (typeof args.delayMinutes !== 'number' || !Number.isFinite(args.delayMinutes) || args.delayMinutes <= 0) throw new Error('Use a positive number of minutes.')
    if (args.delayMinutes > 525600) throw new Error('That delay is too long. Use at most one year (525600 minutes).')
    return { dueAt: utcTimestamp(new Date(now.getTime() + args.delayMinutes * 60_000)), timezone: zone }
  }
  if (args.dueLocal !== undefined) {
    if (typeof args.dueLocal !== 'string') throw new Error('Use a date and time like 2026-03-05T14:30:00.')
    if (args.utcOffset !== undefined && typeof args.utcOffset !== 'string') throw new Error(BAD_OFFSET)
    return { dueAt: resolveLocal(args.dueLocal, args.utcOffset as string | undefined, zone), timezone: zone }
  }
  if (args.utcOffset !== undefined) throw new Error('A UTC offset needs a local date and time.')
  return {}
}
