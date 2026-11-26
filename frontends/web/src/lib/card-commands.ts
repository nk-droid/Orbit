import { useEffect, useRef } from 'react'
import type { CardCommand } from './voice-approval'
import type { Via } from './confirmations'
/**
 * Card commands (docs/features/confirmations.md): the user's own words, when the whole message is a phrase from
 * confirmations.json `phrases`, do what a button on a visible card does. A card registers the commands it offers while it
 * is on screen; a command runs only when exactly one visible card offers it, so nothing is guessed.
 */
type Run = (via: Via) => void
const offers = new Map<CardCommand, Set<Run>>()
export function registerCardCommand(command: CardCommand, run: Run): () => void {
  const set = offers.get(command) ?? new Set<Run>(); offers.set(command, set); set.add(run)
  return () => { set.delete(run); if (!set.size) offers.delete(command) }
}
/** Runs the command when exactly one visible card offers it. Returns whether it ran. */
export function runCardCommand(command: CardCommand | null, via: Via): boolean {
  const set = command ? offers.get(command) : undefined
  if (!set || set.size !== 1) return false
  const [run] = set; run(via); return true
}
/** Offers `command` while this component is mounted and `run` is set (the same function the card's button calls). */
export function useCardCommand(command: CardCommand, run: Run | null) {
  const latest = useRef(run); latest.current = run
  const enabled = !!run
  useEffect(() => enabled ? registerCardCommand(command, via => latest.current?.(via)) : undefined, [command, enabled])
}
