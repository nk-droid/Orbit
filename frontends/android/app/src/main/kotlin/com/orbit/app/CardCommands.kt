package com.orbit.app
import androidx.compose.runtime.*
/**
 * Card commands (confirmations.json `phrases`): a visible card that offers an action registers it while it is on screen. A
 * command from the user's own words (speech transcript or typed message, see `cardCommand`) runs only when exactly one visible
 * card offers it, through the same function as the card's button. The assistant has no path here.
 */
object CardCommands {
    private val offers = mutableMapOf<String, MutableList<Offer>>()
    private class Offer(val run: (String) -> Unit)
    /** Registers an offer; the returned function withdraws it. */
    fun register(command: String, run: (via: String) -> Unit): () -> Unit {
        val offer = Offer(run)
        synchronized(offers) { offers.getOrPut(command) { mutableListOf() }.add(offer) }
        return { synchronized(offers) { offers[command]?.remove(offer) } }
    }
    fun count(command: String): Int = synchronized(offers) { offers[command]?.size ?: 0 }
    /** Runs the command when exactly one visible card offers it. Returns whether it ran. */
    fun run(command: String, via: String): Boolean {
        val offer = synchronized(offers) { offers[command]?.singleOrNull() } ?: return false
        offer.run(via); return true
    }
    fun clear() = synchronized(offers) { offers.clear() }
}
/** Offers [command] while this composable is shown and [enabled]; [run] always sees the latest state. */
@Composable fun OfferCardCommand(command: String, enabled: Boolean = true, run: (String) -> Unit) {
    val latest by rememberUpdatedState(run)
    DisposableEffect(command, enabled) {
        val off = if (enabled) CardCommands.register(command) { via -> latest(via) } else null
        onDispose { off?.invoke() }
    }
}
