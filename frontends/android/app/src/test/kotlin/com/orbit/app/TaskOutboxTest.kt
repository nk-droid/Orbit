package com.orbit.app
import kotlinx.serialization.json.*
import org.junit.Assert.*
import org.junit.Test
import kotlin.random.Random
/** Seeded random interleavings of enqueue, success, dropped request, lost response, busy, unavailable and final rejection. */
class TaskOutboxTest {
    private class Server {
        val tasks = mutableMapOf<String, Int>(); val responses = mutableMapOf<String, Int>(); val applied = mutableListOf<Pair<String, String>>(); val resolved = mutableSetOf<String>(); val posts = mutableListOf<String>()
    }
    private fun run(seed: Int) {
        val random = Random(seed); val server = Server(); val outbox = TaskOutbox(); var shown = emptyMap<String, JsonObject>(); val received = mutableMapOf<String, Int>(); val enqueued = mutableListOf<Triple<String, String, String>>()
        val created = mutableSetOf<String>(); var counter = 0
        fun checkpoint(id: String, revision: Int) = buildJsonObject { put("id", id); put("revision", revision); put("status", "s$revision") }
        // One attempt to send the head of every task's queue. `outcome` decides what the network does.
        fun pump(outcomes: MutableList<String>): Boolean {
            for (head in outbox.heads()) {
                val revision = head.expectedRevision ?: (TaskModel.revision(shown[head.taskId])).also { outbox.bind(head.commandId, it) }
                val command = outbox.commands.first { it.commandId == head.commandId }
                val body = command.body(command.expectedRevision ?: revision)
                server.posts += body["commandId"]!!.jsonPrimitive.content
                assertFalse("${command.commandId} was sent after it was acknowledged", command.commandId in server.resolved)
                val outcome = if (outcomes.isEmpty()) "ok" else outcomes.removeAt(0)
                var status = 200; var code: String? = null; var task: JsonObject? = null
                when (outcome) {
                    "drop" -> return false
                    "unavailable" -> { status = 503 }
                    "busy" -> { status = 409; code = "task_busy" }
                    "final" -> { status = 409; code = "revision_conflict"; server.resolved += command.commandId }
                    else -> {
                        val stored = server.responses[command.commandId]
                        if (stored != null) task = checkpoint(command.taskId, stored)
                        else {
                            val current = server.tasks[command.taskId]
                            if (if (command.type == "create") current != null else current == null || current != body["expectedRevision"]!!.jsonPrimitive.int) { status = 409; code = "revision_conflict"; server.resolved += command.commandId }
                            else { val next = (current ?: 0) + 1; server.tasks[command.taskId] = next; server.responses[command.commandId] = next; server.applied += command.commandId to command.taskId; task = checkpoint(command.taskId, next) }
                        }
                        if (outcome == "lost" && task != null) return false
                    }
                }
                when (TaskModel.classify(status, code)) {
                    SendOutcome.SENT -> { server.resolved += command.commandId; outbox.acknowledge(command.commandId); shown = TaskModel.merge(shown, task!!); received[command.taskId] = maxOf(received[command.taskId] ?: 0, TaskModel.revision(task)) }
                    SendOutcome.FINAL -> outbox.reject(command.commandId, code!!, TaskModel.message(code, null))
                    SendOutcome.RETRY -> return false
                    SendOutcome.REVOKED -> fail("not used")
                }
            }
            return true
        }
        repeat(random.nextInt(5, 40)) {
            when (random.nextInt(3)) {
                0 -> { val task = "t${random.nextInt(3)}"; if (task !in created && !outbox.hasError(task)) { created += task; val id = "c${++counter}"; outbox.enqueue(TaskCommand(id, task, "create", 0, JsonObject(emptyMap()), "user")); enqueued += Triple("create", task, id) } }
                1 -> { val task = "t${random.nextInt(3)}"; if (task in created && !outbox.hasError(task)) { val id = "c${++counter}"; outbox.enqueue(TaskCommand(id, task, "set_step", null, JsonObject(emptyMap()), "user")); enqueued += Triple("set_step", task, id) } }
                else -> { val outcomes = MutableList(random.nextInt(1, 5)) { listOf("ok", "ok", "ok", "drop", "lost", "final", "busy", "unavailable").random(random) }; pump(outcomes) }
            }
        }
        // The network recovers: the outbox must drain by itself.
        var rounds = 0
        while (outbox.heads().isNotEmpty() && rounds++ < 60) pump(mutableListOf())
        for (command in outbox.commands) assertTrue("seed $seed: ${command.commandId} was never delivered", command.errorCode != null || outbox.blocked(command))
        for ((_, _, id) in enqueued) assertTrue("seed $seed: $id disappeared", server.applied.any { it.first == id } || outbox.commands.any { it.commandId == id } || id in server.resolved)
        assertEquals("seed $seed: applied once", server.applied.size, server.applied.map { it.first }.toSet().size)
        for (task in listOf("t0", "t1", "t2")) {
            val order = enqueued.filter { it.second == task }.map { it.third }; val got = server.applied.filter { it.second == task }.map { it.first }
            assertEquals("seed $seed: order for $task", order.filter { it in got }, got)
        }
        for (id in server.resolved) assertTrue("seed $seed: $id acknowledged but still queued", outbox.commands.none { it.commandId == id && it.errorCode == null })
        for ((task, revision) in received) { assertEquals("seed $seed: $task", revision, TaskModel.revision(shown[task])); assertEquals("s$revision", TaskModel.text(shown[task], "status")) }
    }
    @Test fun theOutboxConvergesWithoutLossOrDuplicationAcrossRandomFailures() { for (seed in 1..400) run(seed) }
}
