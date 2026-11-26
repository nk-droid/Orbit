package com.orbit.app
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

/**
 * Pending changes (spec: parallel-tools §4.5): the reviews the assistant prepared together. Approve all covers the changes a
 * tap can approve; the others keep their own confirmation. Each change's own card keeps its buttons. Same labels and order
 * as web and macOS (shared/config/parallel.json `group`).
 */
private val stateLabels = mapOf("pending" to "Waiting for you", "approved" to "Approved", "rejected" to "Rejected", "failed" to "Failed", "done" to "Decided")
@Composable
fun PendingChangesCard(group: ApprovalGroup) {
    val view = group.view
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    val pending = view.entries.filter { it.state == "pending" }
    fun run(work: suspend () -> Unit) { busy = true; scope.launch { try { work() } finally { busy = false } } }
    OfferCardCommand("approveAll", enabled = !busy && pending.any { it.member.tap }) { via -> run { group.approveAll(via) } }
    OfferCardCommand("rejectAll", enabled = !busy && pending.isNotEmpty()) { via -> run { group.rejectAll(via) } }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(Parallel.groupText("intro"), style = MaterialTheme.typography.labelSmall)
        Text(Confirmations.CARD_HINT, style = MaterialTheme.typography.labelSmall)
        view.entries.forEach { entry ->
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(Confirmations.sourceLabel(entry.member.source), style = MaterialTheme.typography.labelMedium)
                    Text(entry.member.summary, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                }
                val detail = listOfNotNull(entry.member.targets.take(3).joinToString(", ").takeIf { it.isNotEmpty() }, stateLabels[entry.state] ?: entry.state,
                    if (entry.state == "pending" && !entry.member.tap) Parallel.groupText("ownConfirmation") else null)
                Text(detail.joinToString(" · "), style = MaterialTheme.typography.labelSmall)
                entry.error?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
            }
        }
        if (pending.isNotEmpty()) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OrbitButton(kind = OrbitButtonKind.Primary, enabled = !busy && pending.any { it.member.tap }, onClick = { run { group.approveAll() } }, voiceLabel = Parallel.groupText("approveAll")) { Text(Parallel.groupText("approveAll")) }
            OrbitButton(enabled = !busy, onClick = { run { group.rejectAll() } }, voiceLabel = Parallel.groupText("rejectAll")) { Text(Parallel.groupText("rejectAll")) }
        }
    }
}
