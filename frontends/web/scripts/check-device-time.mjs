import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createServer } from 'vite'

const fixtures = JSON.parse(readFileSync(new URL('../../../shared/fixtures/timezones.json', import.meta.url)))
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
try {
  const time = await server.ssrLoadModule('/src/lib/device-time.ts')
  for (const test of fixtures.valid) assert.equal(time.resolveLocal(test.local, test.offset, test.zone), test.utc, JSON.stringify(test))
  for (const test of fixtures.invalid) assert.throws(() => time.resolveLocal(test.local, test.offset, test.zone), Error, JSON.stringify(test))
  const now = new Date('2026-11-16T20:00:00.123Z'), clock = time.deviceClock(now, 'Asia/Kolkata')
  assert.equal(clock.localDate, '2026-11-17'); assert.equal(clock.weekday, 'Tuesday'); assert.equal(clock.localNow, '2026-11-17T01:30:00.123+05:30')
  assert.equal(clock.now, '2026-11-16T20:00:00.123Z')
  assert.deepEqual(time.reminderSchedule({ delayMinutes: 10 }, now, 'Asia/Kolkata'), { dueAt: '2026-11-16T20:10:00.123Z', timezone: 'Asia/Kolkata' })
  for (const args of [{dueAt:'2026-11-16T20:30:00Z'}, {timezone:'America/New_York'}, {delayMinutes:10,dueLocal:'2026-11-16T20:30'}, {utcOffset:'+05:30'}]) assert.throws(() => time.reminderSchedule(args, now, 'Asia/Kolkata'))
  assert.equal(time.localTimestamp('2026-11-16T15:00:00.000Z', 'America/Los_Angeles'), '2026-11-16T07:00:00.000-08:00')
  // R3/R4: fixed messages, no internal field names, no library text, no +010000 years.
  const message = (args, at = now, zone = 'Asia/Kolkata') => { try { time.reminderSchedule(args, at, zone) } catch (error) { return error.message } throw new Error('expected a refusal') }
  assert.equal(message({ delayMinutes: 0 }), 'Use a positive number of minutes.')
  assert.equal(message({ delayMinutes: -5 }), 'Use a positive number of minutes.')
  assert.equal(message({ delayMinutes: '10' }), 'Use a positive number of minutes.')
  assert.equal(message({ delayMinutes: Infinity }), 'Use a positive number of minutes.')
  assert.equal(message({ dueLocal: '2026-02-30T10:00:00' }), 'That date doesn\u2019t exist.')
  assert.equal(message({ dueLocal: '0000-01-01T10:00:00' }), 'That date doesn\u2019t exist.')
  assert.equal(message({ dueLocal: '2026-11-17T10:00:00', utcOffset: '+25:00' }), 'That time zone offset isn\u2019t valid.')
  for (const bad of ['+14:01', '+15:00', '+05:60', '5:30', '+0530Z', 'UTC', '', '+05:3', '--05:00']) assert.equal(message({ dueLocal: '2026-11-17T10:00:00', utcOffset: bad }), 'That time zone offset isn\u2019t valid.', bad)
  for (const good of ['Z', '+05:30', '+0530', '+14:00', '-14:00']) assert.equal(time.normalizeOffset(good) !== null, true, good)
  assert.equal(time.normalizeOffset('+0530'), '+05:30'); assert.equal(time.normalizeOffset('Z'), '+00:00')
  assert.equal(time.resolveLocal('2026-11-17T10:00:00', '+0530', 'Asia/Kolkata'), '2026-11-17T04:30:00.000Z')
  assert.equal(time.resolveLocal('2026-11-17T10:00:00', 'Z', 'UTC'), '2026-11-17T10:00:00.000Z')
  const forbidden = /delayMinutes|dueLocal|utcOffset|argumentsJson|RangeError|out of range|<=|Temporal/
  for (const args of [{ delayMinutes: 0 }, { dueLocal: '2026-02-30T10:00:00' }, { dueLocal: 'tomorrow' }, { dueLocal: '2026-11-17T10:00:00', utcOffset: 5 }, { dueLocal: 7 }, { utcOffset: '+05:30' }, { dueAt: 'x' }, { dueLocal: '2026-11-17T10:00', delayMinutes: 5 }, { delayMinutes: 5, utcOffset: 'Z' }, { delayMinutes: 600000 }, { dueLocal: '2026-11-17T10:00:00', utcOffset: '+00:00' }])
    assert.ok(!forbidden.test(message(args)), JSON.stringify(args) + ': ' + message(args))
  assert.throws(() => time.utcTimestamp('+010000-01-01T00:00:00Z'), /too far in the future/)
  assert.throws(() => time.utcTimestamp('9999-12-31T23:59:59.500Z'), /too far in the future/)
  assert.equal(time.utcTimestamp('9999-12-31T23:59:59Z'), '9999-12-31T23:59:59.000Z')
  assert.equal(time.MAX_EPOCH_MS, Date.UTC(9999, 11, 31, 23, 59, 59))
  assert.throws(() => time.localTimestamp('+010000-01-01T00:00:00Z', 'UTC'), /too far in the future/)
  assert.equal(message({ delayMinutes: 5 }, new Date(time.MAX_EPOCH_MS - 60_000), 'UTC'), 'That date is too far in the future.')
  assert.throws(() => time.utcTimestamp('not a date T00:00Z'), /doesn\u2019t exist/)
  assert.equal(time.utcTimestamp('2026-11-16T20:30:00.123456+05:30'), '2026-11-16T15:00:00.123Z')
  console.log('ORBIT_TIME_CHECK success: shared conversion/DST vectors, local-date clock, relative durations, UTC milliseconds, and rejected model zones passed.')
} finally { await server.close() }
