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
  assert.equal(time.utcTimestamp('2026-11-16T20:30:00.123456+05:30'), '2026-11-16T15:00:00.123Z')
  console.log('ORBIT_TIME_CHECK success: shared conversion/DST vectors, local-date clock, relative durations, UTC milliseconds, and rejected model zones passed.')
} finally { await server.close() }
