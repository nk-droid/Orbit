import parallel from '../../../../shared/config/parallel.json'

/**
 * Runs one model turn's tool calls (spec: .kiro/specs/parallel-tools §4.2). Calls to `parallel` tools in
 * shared/config/parallel.json run concurrently, at most `clientCalls` at a time; every other call runs one after another,
 * in request order, alongside them. Results come back in request order. Same rules on every client
 * (shared/fixtures/tool-scheduler.json).
 */
export type ToolClass = 'parallel' | 'ordered'
export const CLIENT_CALLS: number = parallel.clientCalls
export const BATCH_READS: number = parallel.batchReads
const classes = parallel.tools as Record<string, string>
const budgets = parallel.batchChars as Record<string, number>
/** A tool missing from the config runs ordered: parallel is opt-in. */
export function toolClass(name: string | undefined): ToolClass { return classes[name ?? ''] === 'parallel' ? 'parallel' : 'ordered' }
export interface BatchCall { id?: string; name?: string }
export interface BatchOptions { cap?: number; classify?: (name: string | undefined) => ToolClass; alive?: () => boolean }
/**
 * `handle` runs one call and must return its response (errors included). Returns null when `alive` turns false before
 * the batch finishes, so the caller drops every late result (sign-out, account switch, stopped session).
 */
export async function runBatch<C extends BatchCall, R>(calls: readonly C[], handle: (call: C, index: number) => Promise<R>, fail: (call: C, error: unknown) => R, options: BatchOptions = {}): Promise<R[] | null> {
  const cap = Math.max(1, options.cap ?? CLIENT_CALLS), classify = options.classify ?? toolClass, alive = options.alive ?? (() => true)
  const results = new Array<R>(calls.length)
  const indexed = calls.map((call, index) => ({ call, index }))
  const ordered = indexed.filter(item => classify(item.call.name) === 'ordered')
  const concurrent = indexed.filter(item => classify(item.call.name) === 'parallel')
  let stopped = false
  const run = async ({ call, index }: { call: C; index: number }) => {
    if (stopped || !alive()) { stopped = true; return }
    try { results[index] = await handle(call, index) } catch (error) { results[index] = fail(call, error) }
  }
  const orderedLane = (async () => { for (const item of ordered) await run(item) })()
  let next = 0
  const worker = async () => { while (next < concurrent.length) await run(concurrent[next++]) }
  await Promise.all([orderedLane, ...Array.from({ length: Math.min(cap, concurrent.length) }, worker)])
  return stopped || !alive() ? null : results
}
/**
 * Tools that get several parallel reads in one turn: the model's copy of each result is cut to the tool's batchChars
 * (cards keep the full text). Returns the tool names whose results should be trimmed.
 */
export function budgetedTools(calls: readonly BatchCall[]): Set<string> {
  const counts = new Map<string, number>()
  for (const call of calls) if (call.name && toolClass(call.name) === 'parallel') counts.set(call.name, (counts.get(call.name) ?? 0) + 1)
  return new Set([...counts].filter(([, count]) => count > BATCH_READS).map(([name]) => name))
}
/** A copy of `value` with every string longer than the tool's batchChars cut to that length plus "…". */
export function trimForModel<T>(name: string, value: T): T {
  const limit = budgets[name]
  if (!limit) return value
  const visit = (item: unknown): unknown => {
    if (typeof item === 'string') return item.length > limit ? item.slice(0, limit) + '…' : item
    if (Array.isArray(item)) return item.map(visit)
    if (item && typeof item === 'object') return Object.fromEntries(Object.entries(item as Record<string, unknown>).map(([key, entry]) => [key, visit(entry)]))
    return item
  }
  return visit(value) as T
}
