package com.orbit.app

import java.time.*
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

/** UTC at rest; the OS timezone resolves input and renders output. No model-selected zone. */
object DeviceTime {
    private val utc = DateTimeFormatter.ofPattern("uuuu-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC)
    private val local = DateTimeFormatter.ofPattern("uuuu-MM-dd'T'HH:mm:ss.SSSxxx")
    fun canonical(value: Instant): String = utc.format(value.truncatedTo(ChronoUnit.MILLIS))
    fun canonical(value: String): String = canonical(OffsetDateTime.parse(value).toInstant())
    fun local(value: Instant, zone: ZoneId = ZoneId.systemDefault()): String = local.format(value.atZone(zone))
    fun clock(now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): Map<String, String> {
        val zoned = now.atZone(zone)
        return mapOf("now" to canonical(now), "timezone" to zone.id, "localNow" to local(now, zone), "localDate" to zoned.toLocalDate().toString(),
            "weekday" to zoned.dayOfWeek.getDisplayName(java.time.format.TextStyle.FULL, Locale.ENGLISH), "utcOffset" to zoned.offset.id.replace("Z", "+00:00"))
    }
    fun instruction() = "Device clock: ${clock()}. For current time/date questions, relative calendar dates, and Google Calendar tasks, call manage_reminders with action=clock for a fresh device clock. UTC now is not the local clock."
    fun resolveLocal(value: String, utcOffset: String? = null, zone: ZoneId = ZoneId.systemDefault()): Instant {
        require(Regex("\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}(:\\d{2}(\\.\\d{1,3})?)?").matches(value)) { "Use dueLocal as YYYY-MM-DDTHH:mm:ss without a timezone or offset." }
        val wall = LocalDateTime.parse(value)
        require(wall.year in 1..9999) { "Choose a year between 1 and 9999." }
        val offsets = zone.rules.getValidOffsets(wall)
        require(offsets.isNotEmpty()) { "That local time does not exist in ${zone.id} because the clock changes. Ask for another time." }
        val selected = if (utcOffset == null) offsets else offsets.filter { it == ZoneOffset.of(utcOffset) }
        require(selected.size == 1) { "Use this device's timezone ${zone.id}. Ask which occurrence of this local time is intended and use utcOffset. Available offsets: ${offsets.joinToString { it.id.replace("Z", "+00:00") }}." }
        return wall.toInstant(selected.single()).truncatedTo(ChronoUnit.MILLIS)
    }
    fun schedule(dueLocal: String? = null, delayMinutes: Double? = null, utcOffset: String? = null, now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): Instant? {
        require(dueLocal == null || delayMinutes == null) { "Use dueLocal or delayMinutes, not both." }
        if (delayMinutes != null) {
            require(delayMinutes.isFinite() && delayMinutes > 0 && delayMinutes <= 525600 && utcOffset == null) { "Use a positive delayMinutes without a local time or offset." }
            return now.plusMillis((delayMinutes * 60_000).toLong()).truncatedTo(ChronoUnit.MILLIS)
        }
        if (dueLocal != null) return resolveLocal(dueLocal, utcOffset, zone)
        require(utcOffset == null) { "utcOffset needs a dueLocal time." }
        return null
    }
}
