import { Temporal } from '@js-temporal/polyfill'

export const deviceTimezone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
export function utcTimestamp(value: string | Date): string {
  const text = value instanceof Date ? value.toISOString() : value
  if (!/T.*(?:Z|[+-]\d{2}:\d{2})$/.test(text)) throw new Error('A timestamp must include an offset.')
  return Temporal.Instant.from(text).toString({ smallestUnit: 'millisecond', roundingMode: 'trunc' })
}
export function localTimestamp(value: string, zone = deviceTimezone()): string {
  return Temporal.Instant.from(value).toZonedDateTimeISO(zone).toString({ smallestUnit: 'millisecond', timeZoneName: 'never' })
}
export function deviceClock(now = new Date(), zone = deviceTimezone()) {
  const instant = Temporal.Instant.from(now.toISOString()), local = instant.toZonedDateTimeISO(zone)
  return { now: utcTimestamp(now), timezone: zone, localNow: localTimestamp(now.toISOString(), zone), localDate: local.toPlainDate().toString(),
    weekday: new Intl.DateTimeFormat('en', { weekday: 'long', timeZone: zone }).format(now), utcOffset: local.offset }
}
export const deviceTimeInstruction = () => 'Device clock: ' + JSON.stringify(deviceClock()) + '. For any current-time/date question, relative calendar date, or Google Calendar task, call manage_reminders with action=clock for a fresh device clock. The UTC now field is not the local clock.'

/** Resolve a wall time on this device; reject DST gaps and ask for an offset during folds. */
export function resolveLocal(value: string, offset?: string, zone = deviceTimezone()): string {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::[0-5]\d(?:\.\d{1,3})?)?$/.test(value)) throw new Error('Use dueLocal as YYYY-MM-DDTHH:mm:ss without a timezone or offset.')
  const local = Temporal.PlainDateTime.from(value, { overflow: 'reject' })
  if (local.year < 1 || local.year > 9999) throw new Error('Choose a year between 1 and 9999.')
  const candidates = ['earlier', 'later'].map(disambiguation => local.toZonedDateTime(zone, { disambiguation: disambiguation as 'earlier' | 'later' }))
    .filter(zoned => zoned.toPlainDateTime().equals(local))
    .filter((item, index, all) => all.findIndex(other => other.epochNanoseconds === item.epochNanoseconds) === index)
  if (!candidates.length) throw new Error(`That local time does not exist in ${zone} because the clock changes. Ask for another time.`)
  const matching = offset ? candidates.filter(item => item.offset === offset) : candidates
  if (matching.length !== 1) throw new Error(`Use this device's timezone ${zone}. This time requires a valid utcOffset; available offsets: ${candidates.map(item => item.offset).join(', ')}. Ask which occurrence if the time repeats.`)
  return utcTimestamp(matching[0].toInstant().toString())
}

export function reminderSchedule(args: Record<string, unknown>, now = new Date(), zone = deviceTimezone()): { dueAt?: string; timezone?: string } {
  if (args.dueAt !== undefined || args.timezone !== undefined) throw new Error('Use dueLocal without an offset, or delayMinutes. Orbit resolves the device timezone; do not supply dueAt or timezone.')
  if (args.dueLocal !== undefined && args.delayMinutes !== undefined) throw new Error('Use dueLocal or delayMinutes, not both.')
  if (args.delayMinutes !== undefined) {
    if (typeof args.delayMinutes !== 'number' || !Number.isFinite(args.delayMinutes) || args.delayMinutes <= 0 || args.delayMinutes > 525600 || args.utcOffset !== undefined) throw new Error('Use a positive delayMinutes without a local time or offset.')
    return { dueAt: new Date(now.getTime() + args.delayMinutes * 60_000).toISOString(), timezone: zone }
  }
  if (args.dueLocal !== undefined) {
    if (typeof args.dueLocal !== 'string' || args.utcOffset !== undefined && typeof args.utcOffset !== 'string') throw new Error('Use a local date/time string and, only when needed, a UTC offset string.')
    return { dueAt: resolveLocal(args.dueLocal, args.utcOffset as string | undefined, zone), timezone: zone }
  }
  if (args.utcOffset !== undefined) throw new Error('utcOffset needs a dueLocal time.')
  return {}
}
