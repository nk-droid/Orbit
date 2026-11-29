package com.orbit.app
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.serialization.json.*
import java.util.concurrent.atomic.AtomicInteger

/**
 * Approval groups (spec: parallel-tools §4.5). Mirrors frontends/web/src/lib/approval-group.ts rule for rule. The reviews the
 * assistant prepares in one model turn, from any integration, form a group of at most `group.max`. The user's next own words
 * seal it: no more reviews join, and a later review starts a new group. A group can still be answered: a short yes or no
 * (shared voiceApproval rule) decides only the members whose integration accepts a spoken answer (Notion); Approve all and
 * Reject all on the Pending changes card decide the members a tap can approve. The model never decides anything.
 * Shared vectors: shared/fixtures/voice-approval.json `group`.
 */
data class GroupMember(
    /** A key of confirmations.json `sources`: notion, github, google, browser, tasks, workflow, memory or screen. */
    val source: String, val id: String, val summary: String, val targets: List<String>,
    /** Accepts the user's own spoken or typed yes or no. */
    val voice: Boolean,
    /** A tap on Approve all is enough (not GitHub high tier, not a Gmail send). */
    val tap: Boolean,
    /** Seconds since the epoch; an expired review can't be decided by a spoken answer. */
    val expiresAt: Double? = null,
    /** Only a typed message equal to this (ignoring case and surrounding spaces) approves; a spoken yes asks for it to be typed. */
    val confirmText: String? = null,
    /** Has its own question (a Gmail send): decided by a yes or no only when it is the only member of its group. */
    val ownQuestion: Boolean = false,
)
/** state: pending, approved, rejected, failed or done (decided somewhere else). */
data class GroupEntry(val member: GroupMember, val state: String = "pending", val error: String? = null) {
    val key get() = groupKey(member)
}
data class GroupView(val id: Int, val entries: List<GroupEntry>, val sealed: Boolean, val older: List<GroupEntry> = emptyList())
interface MemberActions {
    suspend fun approve(member: GroupMember, via: String)
    suspend fun reject(member: GroupMember, via: String)
}
fun groupKey(member: GroupMember) = "${member.source}:${member.id}"

/** The question the assistant asks once for a group of two or more (exact text pinned by the shared vectors). */
fun groupPrompt(members: List<GroupMember>): String {
    val items = members.map { member -> member.summary.trim().removeSuffix(".") + (member.targets.firstOrNull()?.takeIf { it.isNotEmpty() }?.let { " “$it”" } ?: "") }
    val voice = members.filter { it.voice && it.confirmText == null && !it.ownQuestion }; val typed = members.count { it.confirmText != null }; val card = members.size - voice.size - typed
    var text = "${members.size} changes are ready: ${items.joinToString("; ")}."
    if (voice.isNotEmpty()) {
        val which = if (voice.size == members.size) (if (members.size == 2) "both" else "all ${members.size}")
        else "the ${if (voice.size == 1) "" else "${voice.size} "}${voice.map { Confirmations.sourceLabel(it.source) }.distinct().joinToString(" and ")} change${if (voice.size == 1) "" else "s"}"
        text += " Should I go ahead with $which? Say yes or no."
    }
    if (typed > 0) text += if (typed == 1) " One needs its name typed in the message box." else " $typed need their names typed in the message box."
    if (card > 0) text += if (card == 1) " One needs a tap on its card." else " $card need a tap on their cards."
    return text
}

class ApprovalGroup(private val actions: Map<String, MemberActions?>) {
    private var entries: List<GroupEntry> = emptyList()
    private var sealed = false
    private var older: List<GroupEntry> = emptyList()
    private var counter = 0
    /** Where the outcomes of its members are told (Outcomes.kt), set by the runtime. */
    var outcomes: Outcomes? = null
    private val listeners = LinkedHashSet<() -> Unit>()
    /** Observable by Compose; every change replaces it. */
    var view by mutableStateOf(GroupView(0, emptyList(), false, emptyList())); private set
    fun subscribe(listener: () -> Unit): () -> Unit { synchronized(listeners) { listeners.add(listener) }; return { synchronized(listeners) { listeners.remove(listener) } } }
    @Synchronized private fun snapshot() = GroupView(counter, entries, sealed, older)
    private fun emit() { view = snapshot(); val copy = synchronized(listeners) { listeners.toList() }; copy.forEach { it() } }
    /** A review the assistant just prepared. Returns false when the group is full (it still has its own card). */
    fun add(member: GroupMember): Boolean {
        synchronized(this) {
            if (sealed || entries.none { it.state == "pending" }) { older = (older + entries).filter { it.state == "pending" }.takeLast(OLDER_MAX); entries = emptyList(); sealed = false; counter++ }
            if (entries.any { it.key == groupKey(member) }) return true
            if (entries.size >= Parallel.groupMax) return false
            entries = entries + GroupEntry(member)
        }
        emit(); return true
    }
    @Synchronized fun hasId(id: String) = entries.any { it.member.id == id }
    @Synchronized fun has(source: String, id: String) = entries.any { it.member.source == source && it.member.id == id }
    @Synchronized fun size() = entries.size
    @Synchronized fun members(): List<GroupMember> = entries.filter { it.state == "pending" }.map { it.member }
    @Synchronized fun prompt(): String? = if (entries.size >= 2) groupPrompt(entries.map { it.member }) else null
    /** The user spoke or typed: the group takes no more members. */
    fun seal() { val changed = synchronized(this) { if (entries.isNotEmpty()) { sealed = true; true } else false }; if (changed) emit() }
    /** Decided somewhere else (its own card, another device, expiry). */
    fun settle(source: String, id: String, status: String) {
        val changed = synchronized(this) {
            val entry = entries.find { it.member.source == source && it.member.id == id } ?: older.find { it.member.source == source && it.member.id == id }
            if (entry == null || entry.state != "pending" || status == "pending") false
            else { update(entry.key, if (status == "cancelled" || status == "rejected") "rejected" else "done", null); true }
        }
        if (changed) emit()
    }
    fun clear() { synchronized(this) { entries = emptyList(); older = emptyList(); sealed = false; counter++ }; emit() }
    private fun update(key: String, state: String, error: String?) {
        entries = entries.map { if (it.key == key) it.copy(state = state, error = error) else it }
        older = older.map { if (it.key == key) it.copy(state = state, error = error) else it }.filter { it.state == "pending" }
    }
    private suspend fun decide(targets: List<GroupEntry>, approve: Boolean, via: String) {
        val next = AtomicInteger(0)
        coroutineScope {
            repeat(minOf(Parallel.clientCalls, targets.size)) {
                launch {
                    while (true) {
                        val at = next.getAndIncrement(); if (at >= targets.size) break
                        val entry = targets[at]
                        val handler = actions[entry.member.source]
                        if (handler == null || synchronized(this@ApprovalGroup) { entries.find { it.key == entry.key }?.state } != "pending") continue
                        try {
                            if (approve) handler.approve(entry.member, via) else handler.reject(entry.member, via)
                            synchronized(this@ApprovalGroup) { update(entry.key, if (approve) "approved" else "rejected", null) }
                        } catch (cancelled: CancellationException) { throw cancelled }
                        catch (error: Exception) { synchronized(this@ApprovalGroup) { update(entry.key, "failed", error.message ?: "This change could not be decided.") } } // fails alone
                        emit()
                    }
                }
            }
        }
    }
    /** Approve all on the card: every pending member a tap can approve. */
    suspend fun approveAll(via: String = "card") = decide(synchronized(this) { entries.filter { it.state == "pending" && it.member.tap } }, true, via)
    suspend fun rejectAll(via: String = "card") = decide(synchronized(this) { entries.filter { it.state == "pending" } }, false, via)
    /** Pending members of the current group a tap on Approve all would approve (for the card command). */
    @Synchronized fun approvable(): Boolean = entries.any { it.state == "pending" && it.member.tap }
    /** The name a pending change is waiting to have typed, for the "Type {text} in the message box" reply. */
    @Synchronized fun typedName(): String? = entries.firstOrNull { it.state == "pending" && it.member.confirmText != null }?.member?.confirmText
    @Synchronized fun hasPending(): Boolean = entries.any { it.state == "pending" }
    /**
     * The user's own words (speech transcript or typed message, never model output). Returns "yes", "no", "typed_needed"
     * (a change that needs its name typed heard a yes or the spoken name), "clarify" (only an older group's review is pending),
     * "expired" (the only voice-decidable reviews expired) or null (nothing decided). Either way the group is sealed.
     */
    suspend fun hear(text: String, via: String): String? {
        val now = System.currentTimeMillis()
        val (pending, olderPending, total) = synchronized(this) { Triple(entries.filter { it.state == "pending" }, older.any { it.state == "pending" }, entries.size) }
        seal()
        val decision = VoiceApproval.decide(text)
        if (pending.isEmpty()) return if (decision != null && olderPending) "clarify" else null
        val candidates = pending.filter { it.member.voice && (!it.member.ownQuestion || total == 1) }
        if (candidates.isEmpty()) return null
        val live = candidates.filter { entry -> !(entry.member.expiresAt?.let { it > 0 && it * 1000 < now } ?: false) }
        fun same(a: String, b: String) = a.trim().equals(b.trim(), ignoreCase = true)
        val typedHit = if (via == "typed") live.filter { it.member.confirmText?.let { name -> same(name, text) } == true } else emptyList()
        if (typedHit.isNotEmpty()) { decide(typedHit, true, via); return "yes" }
        val spokenName = decision == null && live.any { it.member.confirmText?.let { name -> same(name, text) } == true }
        if (decision == null && !spokenName) return null
        if (live.isEmpty()) return "expired"
        if (decision == "no") { decide(live, false, via); return "no" }
        val plain = live.filter { it.member.confirmText == null }
        if (spokenName || plain.isEmpty()) return "typed_needed"
        decide(plain, true, via)
        return "yes"
    }
    companion object { const val OLDER_MAX = 50 }
}
/**
 * Two or more reviews prepared in this turn: the last one carries the group's question, the others say to ask it once
 * (spec: parallel-tools §4.5). The question is built on this device from the reviews; the model can't approve anything.
 * `items` are the turn's (tool name, response) pairs in request order; returns the responses, annotated where they are members.
 */
fun annotateGroup(group: ApprovalGroup?, items: List<Pair<String?, JsonObject>>): List<JsonObject> {
    val prompt = group?.prompt() ?: return items.map { it.second }
    val isMember = items.map { (_, value) ->
        val id = reviewId(value)
        id != null && group.hasId(id)
    }
    val last = isMember.lastIndexOf(true)
    return items.mapIndexed { index, (_, value) ->
        if (!isMember[index]) value
        else JsonObject(value.filterKeys { it != "approvalPrompt" } + if (index == last) mapOf(
            "groupPrompt" to JsonPrimitive(prompt), "groupSize" to JsonPrimitive(group.size()), "message" to JsonPrimitive(Parallel.groupText("message")),
        ) else mapOf("groupSize" to JsonPrimitive(group.size()), "message" to JsonPrimitive("Part of a group of changes. Ask the groupPrompt once; it comes with the last change.")))
    }
}

/** The review a tool result is about: `reviewId`, `taskId` or the action's id. Review IDs are unique, so no tool name is needed. */
fun reviewId(value: JsonObject): String? = listOf((value["reviewId"] as? JsonPrimitive), (value["taskId"] as? JsonPrimitive), ((value["action"] as? JsonObject)?.get("id") as? JsonPrimitive))
    .firstOrNull { it?.isString == true }?.content
