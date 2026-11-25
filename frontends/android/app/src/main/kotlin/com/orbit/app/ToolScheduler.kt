package com.orbit.app
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.serialization.json.*
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/** shared/config/parallel.json, baked into the build (spec: .kiro/specs/parallel-tools). */
object Parallel {
    val config: JsonObject = Json.parseToJsonElement(BuildConfig.PARALLEL).jsonObject
    val clientCalls: Int = config.getValue("clientCalls").jsonPrimitive.int
    val batchReads: Int = config.getValue("batchReads").jsonPrimitive.int
    val tools: Map<String, String> = config.getValue("tools").jsonObject.mapValues { it.value.jsonPrimitive.content }
    val batchChars: Map<String, Int> = config.getValue("batchChars").jsonObject.mapValues { it.value.jsonPrimitive.int }
    val group: JsonObject = config.getValue("group").jsonObject
    val groupMax: Int = group.getValue("max").jsonPrimitive.int
    fun groupText(key: String): String = group.getValue(key).jsonPrimitive.content
    fun sourceLabel(source: String): String = group["sources"]?.jsonObject?.get(source)?.jsonPrimitive?.contentOrNull ?: source
}

/**
 * Runs one model turn's tool calls (spec: parallel-tools §4.2). Mirrors frontends/web/src/lib/tool-scheduler.ts rule for rule:
 * calls to `parallel` tools run concurrently, at most `clientCalls` at a time; every other call runs one after another in
 * request order, alongside them. Results come back in request order. Shared vectors: shared/fixtures/tool-scheduler.json.
 */
object ToolScheduler {
    enum class ToolClass { Parallel, Ordered }
    /** A tool missing from the config runs ordered: parallel is opt-in. */
    fun toolClass(name: String?): ToolClass = if (Parallel.tools[name ?: ""] == "parallel") ToolClass.Parallel else ToolClass.Ordered

    /**
     * `handle` runs one call and returns its response; a thrown exception becomes `fail(call, error)` (cancellation is not
     * swallowed). Returns null when `alive` turns false before the batch finishes, so the caller drops every late result
     * (sign-out, account switch, stopped session).
     */
    suspend fun <C, R> runBatch(
        calls: List<C>, nameOf: (C) -> String?, handle: suspend (C, Int) -> R, fail: (C, Throwable) -> R,
        cap: Int = Parallel.clientCalls, classify: (String?) -> ToolClass = ::toolClass, alive: () -> Boolean = { true },
    ): List<R>? {
        val results = arrayOfNulls<Any?>(calls.size)
        val indexed = calls.mapIndexed { index, call -> index to call }
        val ordered = indexed.filter { classify(nameOf(it.second)) == ToolClass.Ordered }
        val concurrent = indexed.filter { classify(nameOf(it.second)) == ToolClass.Parallel }
        val stopped = AtomicBoolean(false)
        val run: suspend (Pair<Int, C>) -> Unit = { (index, call) ->
            if (stopped.get() || !alive()) stopped.set(true)
            else try { results[index] = handle(call, index) } catch (cancelled: CancellationException) { throw cancelled } catch (error: Throwable) { results[index] = fail(call, error) }
        }
        coroutineScope {
            launch { for (item in ordered) run(item) }
            val next = AtomicInteger(0)
            repeat(minOf(maxOf(1, cap), concurrent.size)) {
                launch { while (true) { val at = next.getAndIncrement(); if (at >= concurrent.size) break; run(concurrent[at]) } }
            }
        }
        if (stopped.get() || !alive()) return null
        @Suppress("UNCHECKED_CAST")
        return results.map { it as R }
    }

    /** Tools that get more than `batchReads` parallel calls in one turn: the model's copy of each result is cut to the tool's batchChars (cards keep the full text). */
    fun budgetedTools(names: List<String?>): Set<String> {
        val counts = linkedMapOf<String, Int>()
        for (name in names) if (name != null && toolClass(name) == ToolClass.Parallel) counts[name] = (counts[name] ?: 0) + 1
        return counts.filterValues { it > Parallel.batchReads }.keys
    }

    /** A copy of `value` with every string longer than the tool's batchChars cut to that length plus "…". */
    fun trimForModel(name: String, value: JsonElement): JsonElement {
        val limit = Parallel.batchChars[name] ?: return value
        fun visit(item: JsonElement): JsonElement = when (item) {
            is JsonPrimitive -> if (item.isString && TextRules.length(item.content) > limit) JsonPrimitive(TextRules.take(item.content, limit) + "…") else item
            is JsonArray -> JsonArray(item.map(::visit))
            is JsonObject -> JsonObject(item.mapValues { visit(it.value) })
        }
        return visit(value)
    }
}
