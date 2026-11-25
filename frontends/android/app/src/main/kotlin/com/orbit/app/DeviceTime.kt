package com.orbit.app

import java.time.*
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

/** UTC at rest; the OS timezone resolves input and renders output. No model-selected zone. */
object DeviceTime {
    private val utc = DateTimeFormatter.ofPattern("uuuu-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC)
    private val local = DateTimeFormatter.ofPattern("uuuu-MM-dd'T'HH:mm:ss.SSSxxx")
    /** The latest time Orbit stores: 9999-12-31T23:59:59Z. Later times are refused, and never formatted with a five-digit year. */
    val MAX_DUE: Instant = Instant.parse("9999-12-31T23:59:59Z")
    private val MIN_INSTANT: Instant = Instant.parse("0001-01-01T00:00:00Z")
    const val PAST_MESSAGE = "That time has already passed. Ask the user for a time in the future."
    const val FAR_MESSAGE = "That date is too far in the future."
    private fun inRange(value: Instant): Instant = if (value.isAfter(MAX_DUE)) MAX_DUE else if (value.isBefore(MIN_INSTANT)) MIN_INSTANT else value
    fun canonical(value: Instant): String = utc.format(inRange(value).truncatedTo(ChronoUnit.MILLIS))
    fun canonical(value: String): String = canonical(OffsetDateTime.parse(value).toInstant())
    fun local(value: Instant, zone: ZoneId = ZoneId.systemDefault()): String = local.format(inRange(value).atZone(zone))
    /** A due time to save or move: not more than 60 s in the past and not after [MAX_DUE]. Throws one plain message. */
    fun checkDue(due: Instant, now: Instant = Instant.now()) {
        require(!due.isAfter(MAX_DUE)) { FAR_MESSAGE }
        require(!due.isBefore(now.minusSeconds(60))) { PAST_MESSAGE }
    }
    private val offsetPattern = Regex("^(?:Z|([+-])(\\d{2}):?(\\d{2}))$")
    /** Z, ±HH:MM or ±HHMM; hours up to 14, minutes up to 59, at most 14:00 in all. */
    fun parseOffset(value: String): ZoneOffset {
        val match = offsetPattern.matchEntire(value) ?: throw IllegalArgumentException(BAD_OFFSET)
        if (value == "Z") return ZoneOffset.UTC
        val hours = match.groupValues[2].toInt(); val minutes = match.groupValues[3].toInt()
        require(hours <= 14 && minutes <= 59 && hours * 60 + minutes <= 14 * 60) { BAD_OFFSET }
        val seconds = (hours * 60 + minutes) * 60
        return ZoneOffset.ofTotalSeconds(if (match.groupValues[1] == "-") -seconds else seconds)
    }
    const val BAD_OFFSET = "That time zone offset isn't valid."
    fun clock(now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): Map<String, String> {
        val zoned = now.atZone(zone)
        return mapOf("now" to canonical(now), "timezone" to zone.id, "localNow" to local(now, zone), "localDate" to zoned.toLocalDate().toString(),
            "weekday" to zoned.dayOfWeek.getDisplayName(java.time.format.TextStyle.FULL, Locale.ENGLISH), "utcOffset" to zoned.offset.id.replace("Z", "+00:00"))
    }
    fun instruction() = "Device clock: ${clock()}. For current time/date questions, relative calendar dates, and Google Calendar tasks, call manage_reminders with action=clock for a fresh device clock. UTC now is not the local clock."
    fun resolveLocal(value: String, utcOffset: String? = null, zone: ZoneId = ZoneId.systemDefault()): Instant {
        require(Regex("\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}(:\\d{2}(\\.\\d{1,3})?)?").matches(value)) { "Give the date and time like 2026-12-01T09:00, without a time zone." }
        val wall = try { LocalDateTime.parse(value) } catch (_: DateTimeException) { throw IllegalArgumentException("That date doesn't exist.") }
        require(wall.year in 1..9999) { "Choose a year between 1 and 9999." }
        val wanted = utcOffset?.let { parseOffset(it) }
        val offsets = zone.rules.getValidOffsets(wall)
        require(offsets.isNotEmpty()) { "That local time does not exist in ${zone.id} because the clock changes. Ask for another time." }
        val selected = if (wanted == null) offsets else offsets.filter { it == wanted }
        require(wanted == null || selected.isNotEmpty()) { "That time zone offset doesn't match this device's time zone (${zone.id})." }
        require(selected.size == 1) { "This local time happens twice in ${zone.id}. Ask the user which one they mean. The UTC offsets are ${offsets.joinToString(" or ") { it.id.replace("Z", "+00:00") }}." }
        val instant = wall.toInstant(selected.single()).truncatedTo(ChronoUnit.MILLIS)
        require(!instant.isAfter(MAX_DUE)) { FAR_MESSAGE }
        return instant
    }
    fun schedule(dueLocal: String? = null, delayMinutes: Double? = null, utcOffset: String? = null, now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): Instant? {
        require(dueLocal == null || delayMinutes == null) { "Give either a date and time or a number of minutes, not both." }
        if (delayMinutes != null) {
            require(delayMinutes.isFinite() && delayMinutes > 0 && delayMinutes <= 525600 && utcOffset == null) { "Use a positive number of minutes." }
            return now.plusMillis((delayMinutes * 60_000).toLong()).truncatedTo(ChronoUnit.MILLIS)
        }
        if (dueLocal != null) return resolveLocal(dueLocal, utcOffset, zone)
        require(utcOffset == null) { "A time zone offset needs a date and time." }
        return null
    }
}
