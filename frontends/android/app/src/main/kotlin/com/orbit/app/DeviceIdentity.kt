package com.orbit.app
import android.content.Context
import android.os.Build
import kotlinx.serialization.json.*
import java.io.File
import java.util.UUID
/** This installation's identity with the Orbit backend. Kept in noBackupFilesDir so a restored backup never carries a device credential to another phone. */
class DeviceIdentity(context: Context, private val uid: String) {
    private val file = File(context.noBackupFilesDir, "orbit-device.json")
    private fun read(): JsonObject = runCatching { Json.parseToJsonElement(file.readText()).jsonObject }.getOrDefault(JsonObject(emptyMap()))
    private fun write(value: JsonObject) { val temporary = File(file.parentFile, file.name + ".tmp"); temporary.writeText(value.toString()); check(temporary.renameTo(file) || run { file.delete(); temporary.renameTo(file) }) { "Device storage is unavailable." } }
    @Synchronized fun installationId(): String {
        val current = read()
        TaskModel.text(current, "installationId")?.let { return it }
        val created = UUID.randomUUID().toString()
        write(JsonObject(current + ("installationId" to JsonPrimitive(created)))); return created
    }
    @Synchronized fun credential(): String? = TaskModel.text((read()["credentials"] as? JsonObject), uid)
    @Synchronized fun store(credential: String) {
        val current = read(); val credentials = (current["credentials"] as? JsonObject) ?: JsonObject(emptyMap())
        write(JsonObject(current + ("credentials" to JsonObject(credentials + (uid to JsonPrimitive(credential))))))
    }
    @Synchronized fun forget(forUid: String = uid) {
        val current = read(); val credentials = (current["credentials"] as? JsonObject) ?: return
        write(JsonObject(current + ("credentials" to JsonObject(credentials - forUid))))
    }
    /** Android shows its model; the user can't rename it yet, so it stays readable in other devices' indicators. */
    fun displayName(): String = "Android ${Build.MODEL ?: "phone"}".take(60)
    fun registrationBody(): JsonObject = buildJsonObject { put("installationId", installationId()); put("platform", "android"); put("displayName", displayName()) }
}
