import { getAI, getGenerativeModel, GoogleAIBackend, InferenceMode, InferenceSource, type Schema } from 'firebase/ai'
import settings from '../../../../shared/config/hybrid-tasks.json'

/**
 * Prefer-on-device runner for short, one-shot, cloud-allowed tasks (spec: .kiro/specs/hybrid-inference).
 * It never handles screen data: screen awareness stays ONLY_ON_DEVICE in nano-vision.ts.
 * No tools, no chat history, one independent request per call.
 */
export type HybridTaskName = keyof typeof settings.tasks
export type Route = 'local' | 'cloud' | 'refuse'
export type InferenceOrigin = 'on_device' | 'in_cloud'
export type HybridMode = 'prefer_on_device' | 'only_on_device' | 'only_in_cloud'
interface TaskSettings { platforms: string[]; local: string[]; cloudModel: string | null; localChars: number; maxOutputTokens: number; output: string; maxChars?: number; retryInCloudOnInvalid?: boolean; instruction: string }
export const hybridSettings = settings
export const sourceLabel = (source: InferenceOrigin) => settings.sourceLabels[source]
const FALLBACK_KEY = 'orbit:hybrid:cloudFallback'

function task(name: string): TaskSettings | undefined { return (settings.tasks as Record<string, TaskSettings>)[name] }

/** Where a task runs. Pure, and replayed from shared/fixtures/hybrid-routing.json on every client. */
export function route(name: string, platform: string, input: { localReady: boolean; chars: number; fallback: boolean }): Route {
  const config = task(name)
  if (!config || !config.platforms.includes(platform)) return 'refuse'
  if (config.local.includes(platform) && input.localReady && input.chars <= config.localChars) return 'local'
  return config.cloudModel !== null && input.fallback ? 'cloud' : 'refuse'
}

/** Untrusted content goes between markers, after a reminder that it is data. */
export function framed(text: string) { return `${settings.framing}\nBEGIN DATA\n${text}\nEND DATA` }

/** The per-device "Use the cloud when this device can't run it" setting. On unless turned off. */
export function cloudFallbackAllowed(storage: Pick<Storage, 'getItem'> | undefined = globalThis.localStorage) {
  try { return storage?.getItem(FALLBACK_KEY) !== 'off' } catch { return true }
}
export function setCloudFallback(allowed: boolean, storage: Pick<Storage, 'setItem'> | undefined = globalThis.localStorage) {
  try { storage?.setItem(FALLBACK_KEY, allowed ? 'on' : 'off') } catch { /* the choice still applies until reload */ }
}

export class HybridError extends Error {
  constructor(public code: 'local_unavailable' | 'unsupported' | 'invalid_output' | 'failed', message: string) { super(message) }
}
export interface HybridRequest {
  task: HybridTaskName
  /** The full user prompt. Wrap untrusted content with framed(). */
  prompt: string
  /** Overrides the task's instruction and cloud model (memory learning takes both from the server's job). */
  instruction?: string; cloudModel?: string
  /** JSON tasks: the response schema used in the cloud and as the on-device response constraint. */
  schema?: Schema
  /** Extra check on the parsed value. Returning false makes the output invalid. */
  validate?: (value: any) => boolean
}
export interface HybridResult<T> { value: T; source: InferenceOrigin; model: string; durationMs: number }
export interface GenerateParams { instruction: string; cloudModel: string; maxOutputTokens: number; schema?: Schema }
export interface HybridDeps {
  platform: string
  localReady(): Promise<boolean>
  fallbackAllowed(): boolean
  generate(mode: HybridMode, prompt: string, params: GenerateParams): Promise<{ text: string; source: InferenceOrigin }>
  now(): number
}

const textOnly = { expectedInputs: [{ type: 'text' as const, languages: ['en'] }], expectedOutputs: [{ type: 'text' as const, languages: ['en'] }] }
type PromptProvider = { availability(options: object): Promise<string> }

/** True only when Chrome's on-device model is already downloaded. Never starts a download. */
async function promptApiReady() {
  const provider = typeof window !== 'undefined' && globalThis.isSecureContext ? (window as Window & { LanguageModel?: PromptProvider }).LanguageModel : undefined
  if (!provider || typeof provider.availability !== 'function') return false
  try { return await Promise.race([provider.availability(textOnly), new Promise<string>(done => setTimeout(() => done('timeout'), 3000))]) === 'available' }
  catch { return false }
}

/** Firebase's hybrid parameters for one call. A task with no cloud model gets no cloud parameters: the SDK refuses an
 *  empty model name, even in on-device-only mode, and then the local model would never run. */
export function hybridParams(mode: HybridMode, params: GenerateParams) {
  const json = !!params.schema
  return {
    mode: mode === 'prefer_on_device' ? InferenceMode.PREFER_ON_DEVICE : mode === 'only_on_device' ? InferenceMode.ONLY_ON_DEVICE : InferenceMode.ONLY_IN_CLOUD,
    ...(params.cloudModel ? { inCloudParams: { model: params.cloudModel, systemInstruction: params.instruction,
      generationConfig: { maxOutputTokens: params.maxOutputTokens, ...(json ? { responseMimeType: 'application/json', responseSchema: params.schema } : {}) } } } : {}),
    onDeviceParams: {
      createOptions: { ...textOnly, initialPrompts: [{ role: 'system' as const, content: [{ type: 'text' as const, value: params.instruction }] }] },
      // Chrome's Prompt API takes a plain JSON Schema object.
      ...(json ? { promptOptions: { responseConstraint: (params.schema as unknown as { toJSON(): object }).toJSON() } } : {}),
    },
  }
}

/** Loads the Firebase setup while the page is online. It is a separate chunk, so without this the first offline
 *  reminder would try to download it and fail exactly when the network is gone. Sends nothing and starts no model. */
export async function warmHybrid() { try { await import('./hybrid-firebase'); return true } catch { return false } }

async function firebaseGenerate(mode: HybridMode, prompt: string, params: GenerateParams) {
  // Without a cloud model only the on-device mode makes sense; never let the SDK pick a default cloud model.
  if (!params.cloudModel && mode !== 'only_on_device') throw new Error('This task has no cloud model.')
  // Loaded lazily: it reads the ignored local Firebase config and sets up App Check, like memory learning always has.
  const { hybridApp } = await import('./hybrid-firebase')
  const model = getGenerativeModel(getAI(hybridApp(), { backend: new GoogleAIBackend(), useLimitedUseAppCheckTokens: true }), hybridParams(mode, params))
  const result = await model.generateContent(prompt)
  const reported = result.response.inferenceSource
  // The SDK reports where it ran; without a report, say "in the cloud" unless the mode allowed nothing else.
  const source: InferenceOrigin = reported === InferenceSource.ON_DEVICE ? 'on_device' : reported === InferenceSource.IN_CLOUD ? 'in_cloud' : mode === 'only_on_device' ? 'on_device' : 'in_cloud'
  return { text: result.response.text(), source }
}

export const browserDeps: HybridDeps = { platform: 'web', localReady: promptApiReady, fallbackAllowed: () => cloudFallbackAllowed(), generate: firebaseGenerate, now: () => Date.now() }

function check(config: TaskSettings, request: HybridRequest, text: string): { ok: true; value: unknown } | { ok: false } {
  if (config.output === 'json') {
    try { const value = JSON.parse(text); return value && typeof value === 'object' && (request.validate?.(value) ?? true) ? { ok: true, value } : { ok: false } } catch { return { ok: false } }
  }
  const value = text.trim().replace(/^["“']+|["”']+$/g, '').slice(0, config.maxChars ?? 4000).trim()
  return value && (request.validate?.(value) ?? true) ? { ok: true, value } : { ok: false }
}

/** Runs one task: route, generate, validate, retry once in the cloud if the task allows it, and report where it ran. */
export async function runHybrid<T = unknown>(request: HybridRequest, deps: HybridDeps = browserDeps): Promise<HybridResult<T>> {
  const config = task(request.task)
  if (!config) throw new HybridError('unsupported', 'Orbit doesn’t know this task.')
  const fallback = deps.fallbackAllowed()
  const localReady = config.local.includes(deps.platform) ? await deps.localReady() : false
  const chosen = route(request.task, deps.platform, { localReady, chars: request.prompt.length, fallback })
  if (chosen === 'refuse') {
    if (!config.platforms.includes(deps.platform)) throw new HybridError('unsupported', 'This isn’t available on this device.')
    throw new HybridError('local_unavailable', config.cloudModel === null ? 'This needs an on-device model, and none is ready on this device.' : 'This device can’t run it, and using the cloud is turned off in Settings.')
  }
  const params: GenerateParams = { instruction: request.instruction ?? config.instruction, cloudModel: request.cloudModel ?? (config.cloudModel === 'job' ? '' : config.cloudModel ?? ''), maxOutputTokens: config.maxOutputTokens, schema: request.schema }
  const started = deps.now()
  const mode: HybridMode = chosen === 'cloud' ? 'only_in_cloud' : fallback && config.cloudModel !== null ? 'prefer_on_device' : 'only_on_device'
  let output: { text: string; source: InferenceOrigin }
  try { output = await deps.generate(mode, request.prompt, params) }
  catch (error) { throw new HybridError('failed', error instanceof Error && !('code' in error) ? error.message : 'The model couldn’t finish this. Try again.') }
  let checked = check(config, request, output.text)
  if (!checked.ok && output.source === 'on_device' && config.retryInCloudOnInvalid && fallback && config.cloudModel !== null) {
    try { output = await deps.generate('only_in_cloud', request.prompt, params) } catch { throw new HybridError('failed', 'The model couldn’t finish this. Try again.') }
    checked = check(config, request, output.text)
  }
  if (!checked.ok) throw new HybridError('invalid_output', 'The model’s answer wasn’t usable. Nothing was changed.')
  const model = output.source === 'on_device' ? (deps.platform === 'macos' ? 'apple-foundation-models' : 'gemini-nano') : params.cloudModel
  return { value: checked.value as T, source: output.source, model, durationMs: Math.max(0, deps.now() - started) }
}
