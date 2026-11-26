import { getApp, getApps, initializeApp, type FirebaseOptions } from 'firebase/app'
import { CustomProvider, initializeAppCheck, ReCaptchaEnterpriseProvider } from 'firebase/app-check'
import { getAI, getGenerativeModel, getLiveGenerativeModel, GoogleAIBackend, ResponseModality, Schema } from 'firebase/ai'
import reminderTool from '../../../../shared/config/reminder-tool.json'
import workspaceTool from '../../../../shared/config/workspace-tool.json'
import notionTool from '../../../../shared/config/notion-tool.json'
import notionIntents from '../../../../shared/config/notion-intents.json'
import githubTool from '../../../../shared/config/github-tool.json'
import githubIntents from '../../../../shared/config/github-intents.json'
import cardTool from '../../../../shared/config/card-tool.json'
import browserTool from '../../../../shared/config/browser-tool.json'
import screenTool from '../../../../shared/config/screen-awareness.json'
import setupTool from '../../../../shared/config/setup-tool.json'
import browseTool from '../../../../shared/config/browser-automation.json'
import workflowTool from '../../../../shared/config/workflows.json'
import taskTool from '../../../../shared/config/task-tool.json'
import mapsTool from '../../../../shared/config/maps.json'
import deviceTool from '../../../../shared/config/device-tool.json'
import memoryTool from '../../../../shared/config/memory-tool.json'
import settingsTool from '../../../../shared/config/settings.json'
import intentConfig from '../../../../shared/config/workspace-intents.json'

/** The `orbit_settings` tool (docs/features/confirmations.md). Fields match settings.json modelFields; no approve field exists. */
export const settingsDeclaration = { name: settingsTool.name, description: settingsTool.description, parameters: Schema.object({ properties: {
  operation: Schema.enumString({ enum: settingsTool.operations }), setting: Schema.string(), value: Schema.enumString({ enum: ['on', 'off'] }), panel: Schema.enumString({ enum: settingsTool.panels }),
}, optionalProperties: ['setting', 'value', 'panel'] }) }
const browseDeclaration = { name: browseTool.name, description: browseTool.description, parameters: Schema.object({ properties: {
  operation: Schema.enumString({ enum: Object.keys(browseTool.operations) }), url: Schema.string(), ref: Schema.string(), element: Schema.string(),
  text: Schema.string(), submit: Schema.boolean(), values: Schema.array({ items: Schema.string() }), key: Schema.string(),
  tabAction: Schema.enumString({ enum: ['list', 'select', 'close'] }), index: Schema.integer(), seconds: Schema.number(),
  direction: Schema.enumString({ enum: browseTool.scrollDirections }), accept: Schema.boolean(),
}, optionalProperties: ['url', 'ref', 'element', 'text', 'submit', 'values', 'key', 'tabAction', 'index', 'seconds', 'direction', 'accept'] }) }
import { deviceTimeInstruction } from './device-time'

const workflowDeclaration = { name: workflowTool.name, description: workflowTool.description, parameters: Schema.object({ properties: {
  operation: Schema.enumString({ enum: ['list', 'describe', 'draft_from_session', 'update_draft', 'run', 'status', 'step_done', 'answer', 'guide', 'cancel_run'] }),
  workflow: Schema.string(), name: Schema.string(), draftId: Schema.string(), changesJson: Schema.string(), paramsJson: Schema.string(), runId: Schema.string(),
  path: Schema.string(), outputJson: Schema.string(), param: Schema.string(), value: Schema.string(), ref: Schema.string(),
}, optionalProperties: ['workflow', 'name', 'draftId', 'changesJson', 'paramsJson', 'runId', 'path', 'outputJson', 'param', 'value', 'ref'] }) }

const taskDeclaration = { name: taskTool.name, description: taskTool.description, parameters: Schema.object({ properties: {
  operation: Schema.enumString({ enum: taskTool.operations }), taskId: Schema.string(), title: Schema.string(), summary: Schema.string(),
  steps: Schema.array({ items: Schema.object({ properties: { id: Schema.string(), kind: Schema.enumString({ enum: taskTool.stepKinds }), title: Schema.string(), dueLocal: Schema.string(), delayMinutes: Schema.number(), utcOffset: Schema.string() }, optionalProperties: ['id', 'dueLocal', 'delayMinutes', 'utcOffset'] }) }),
}, optionalProperties: ['taskId', 'title', 'summary', 'steps'] }) }
/** The `notion` tool (spec: notion-integration). Fields match notion-tool.json modelFields; no approve or confirmation field exists. */
export const notionDeclaration = { name: notionTool.name, description: notionTool.description, parameters: Schema.object({ properties: {
  operation: Schema.enumString({ enum: notionTool.operations }), connectionId: Schema.string(), intent: Schema.enumString({ enum: Object.keys(notionIntents.intents) }),
  paramsJson: Schema.string(), toolName: Schema.string(), argumentsJson: Schema.string(), taskId: Schema.string(),
}, optionalProperties: ['connectionId', 'intent', 'paramsJson', 'toolName', 'argumentsJson', 'taskId'] }) }
/** The `github` tool (spec: github-integration). Fields match github-tool.json modelFields; no approve or confirmation field exists. */
export const githubDeclaration = { name: githubTool.name, description: githubTool.description, parameters: Schema.object({ properties: {
  operation: Schema.enumString({ enum: githubTool.operations }), connectionId: Schema.string(), intent: Schema.enumString({ enum: Object.keys(githubIntents.intents) }),
  paramsJson: Schema.string(), toolName: Schema.string(), argumentsJson: Schema.string(), taskId: Schema.string(),
}, optionalProperties: ['connectionId', 'intent', 'paramsJson', 'toolName', 'argumentsJson', 'taskId'] }) }
const mapsDeclaration = { name: mapsTool.name, description: mapsTool.description, parameters: Schema.object({ properties: {
  operation: Schema.enumString({ enum: mapsTool.operations }), query: Schema.string(), origin: Schema.string(), destination: Schema.string(), stops: Schema.array({ items: Schema.string() }),
  mode: Schema.enumString({ enum: mapsTool.modes }), departAt: Schema.string(), arriveAt: Schema.string(), traffic: Schema.boolean(), details: Schema.boolean(), pageSize: Schema.integer(),
  nearMe: Schema.boolean(), kinds: Schema.array({ items: Schema.enumString({ enum: mapsTool.weatherKinds }) }), place: Schema.string(), placeUrl: Schema.string(),
}, optionalProperties: ['query', 'origin', 'destination', 'stops', 'mode', 'departAt', 'arriveAt', 'traffic', 'details', 'pageSize', 'nearMe', 'kinds', 'place', 'placeUrl'] }) }
const chartSchema = Schema.object({ properties: {
  type: Schema.enumString({ enum: ['line', 'bar', 'area', 'pie', 'donut'] }),
  dataKind: Schema.enumString({ enum: ['illustrative', 'provided', 'calculated', 'sourced'] }),
  labels: Schema.array({ items: Schema.string() }),
  series: Schema.array({ items: Schema.object({ properties: { name: Schema.string(), values: Schema.array({ items: Schema.number({ nullable: true }) }) } }) }),
  xLabel: Schema.string(), yLabel: Schema.string(), unit: Schema.string(), source: Schema.string(),
}, optionalProperties: ['xLabel', 'yLabel', 'unit', 'source'] })

const deviceDeclaration = { name: deviceTool.name, description: deviceTool.description, parameters: Schema.object({ properties: {
  operation: Schema.enumString({ enum: deviceTool.operations }), device: Schema.string(), action: Schema.enumString({ enum: Object.keys(deviceTool.actions) }),
  kind: Schema.enumString({ enum: ['note', 'checklist', 'chart'] }), title: Schema.string(), body: Schema.string(), items: Schema.array({ items: Schema.string() }), chart: chartSchema,
  url: Schema.string(), commandId: Schema.string(),
}, optionalProperties: ['device', 'action', 'kind', 'title', 'body', 'items', 'chart', 'url', 'commandId'] }) }
const memoryDeclaration = { name: memoryTool.name, description: memoryTool.description, parameters: Schema.object({ properties: {
  operation: Schema.enumString({ enum: memoryTool.operations }), text: Schema.string(), kind: Schema.enumString({ enum: memoryTool.kinds }), query: Schema.string(),
}, optionalProperties: ['text', 'kind', 'query'] }) }
/** Automatic learning's output (design §6.6): at most a few operations. Used in the cloud and as the on-device constraint. */
export const extractionSchema = Schema.object({ properties: {
  operations: Schema.array({ items: Schema.object({ properties: {
    op: Schema.enumString({ enum: ['add', 'update'] }), text: Schema.string(), kind: Schema.enumString({ enum: memoryTool.kinds }),
    category: Schema.enumString({ enum: [...memoryTool.allowedCategories, ...memoryTool.blockedCategories] }), evidence: Schema.string(), id: Schema.string(),
  }, optionalProperties: ['kind', 'id'] }) }),
} })
export function createVoiceModel(config: FirebaseOptions, options: {
  model: string; voice: string; systemInstruction: string; debugToken?: string; siteKey?: string; reminders?: boolean; cards?: boolean; workspace?: boolean; notion?: boolean; github?: boolean; browser?: boolean; screen?: boolean; browse?: boolean; workflows?: boolean; tasks?: boolean; maps?: boolean; devices?: boolean; memory?: boolean; settings?: boolean; memoryDigest?: string; maxOutputTokens?: number; setupContext?: string
}) {
  const app = ensureAppCheck(config, options)
  return getLiveGenerativeModel(getAI(app, {
    backend: new GoogleAIBackend(), useLimitedUseAppCheckTokens: true,
  }), voiceModelParams(options))
}

/** Firebase AI Logic needs App Check (not a signed-in user). Shared by Live voice and spoken account prompts. */
export function ensureAppCheck(config: FirebaseOptions, options: { debugToken?: string; siteKey?: string }) {
  const app = getApps().length ? getApp() : initializeApp(config)
  if (options.debugToken) {
    ;(globalThis as typeof globalThis & { FIREBASE_APPCHECK_DEBUG_TOKEN?: string }).FIREBASE_APPCHECK_DEBUG_TOKEN = options.debugToken
  } else if (!options.siteKey) {
    throw new Error('App Check is not configured for this build. Use the local development server or configure a production site key.')
  }
  try {
    initializeAppCheck(app, {
    provider: options.debugToken
      ? new CustomProvider({ getToken: async () => { throw new Error('The App Check debug provider did not initialize.'); } })
      : new ReCaptchaEnterpriseProvider(options.siteKey!),
    isTokenAutoRefreshEnabled: true,
    })
  } catch (error) {
    // Vite hot reload keeps the Firebase app and its already configured provider.
    if (!(error && typeof error === 'object' && 'code' in error && error.code === 'app-check/already-initialized')) throw error
  }
  return app
}

function voiceModelParams(options: Parameters<typeof createVoiceModel>[1]) {
  return {
    model: options.model,
    generationConfig: {
      responseModalities: [ResponseModality.AUDIO],
      speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: options.voice } } },
      maxOutputTokens: options.maxOutputTokens ?? 4096,
      inputAudioTranscription: {}, outputAudioTranscription: {},
      // Lets one conversation run past the ~15 minute audio limit; the server slides the window (design §5.7).
      contextWindowCompression: { slidingWindow: {} },
    },
    systemInstruction: options.systemInstruction + (options.setupContext ? `\n${options.setupContext}` : '') + (options.screen ? `\n${screenTool.instruction}` : '') + (options.browser ? `\n${browserTool.instruction}` : '') + (options.browse ? `\n${browseTool.instruction}` : '') + (options.workflows ? `\n${workflowTool.instruction}` : '') + (options.tasks ? `\n${taskTool.instruction}` : '') + (options.devices ? `\n${deviceTool.instruction}` : '') + (options.settings ? `\n${settingsTool.instruction}` : '') + (options.memory ? `\n${memoryTool.instruction}` + (options.memoryDigest ? `\n${options.memoryDigest}` : '') : '') + (options.maps ? `\n${mapsTool.instruction}` : '') + (options.workspace ? `\n${workspaceTool.instruction}` : '') + (options.notion ? `\n${notionTool.instruction}` : '') + (options.github ? `\n${githubTool.instruction}` : '') + (options.cards ? `\n${cardTool.instruction}\n${cardTool.manageCards.instruction}` : '') + (options.reminders ? `\n${reminderTool.instruction}\n${deviceTimeInstruction()}` : ''),
    ...((options.reminders || options.tasks || options.devices || options.memory || options.settings || options.maps || options.cards || options.workspace || options.notion || options.github || options.browser || options.browse || options.workflows || options.screen || options.setupContext) ? { tools: [{ functionDeclarations: [...(options.maps ? [mapsDeclaration] : []), ...(options.notion ? [notionDeclaration] : []), ...(options.github ? [githubDeclaration] : []), ...(options.tasks ? [taskDeclaration] : []), ...(options.devices ? [deviceDeclaration] : []), ...(options.memory ? [memoryDeclaration] : []), ...(options.settings ? [settingsDeclaration] : []), ...(options.browse ? [browseDeclaration] : []), ...(options.workflows ? [workflowDeclaration] : []), ...(options.screen ? [{ name: screenTool.name, description: screenTool.description, parameters: Schema.object({ properties: { action: Schema.enumString({ enum: ['snapshot', 'stream', 'status', 'stop'] }), question: Schema.string() }, optionalProperties: ['question'] }) }] : []), ...(options.browser ? [{ name: browserTool.name, description: browserTool.description, parameters: Schema.object({ properties: { action: Schema.enumString({ enum: ['capabilities', 'profiles', 'open', 'search', 'new_tab', 'new_window', 'navigate'] }), mode: Schema.enumString({ enum: ['current', 'default', 'profile', 'guest'] }), profile: Schema.string(), url: Schema.string(), query: Schema.string() }, optionalProperties: ['mode', 'profile', 'url', 'query'] }) }] : []), ...(options.reminders ? [{ name: reminderTool.name, description: reminderTool.description,
      parameters: Schema.object({ properties: {
        action: Schema.enumString({ enum: ['clock', 'create', 'list', 'edit', 'complete', 'cancel', 'snooze', 'reopen'] }),
        id: Schema.string(), revision: Schema.integer(), title: Schema.string(), dueLocal: Schema.string(), utcOffset: Schema.string(), delayMinutes: Schema.number(),
        includeHistory: Schema.boolean(), offset: Schema.integer(),
      }, optionalProperties: ['id', 'revision', 'title', 'dueLocal', 'utcOffset', 'delayMinutes', 'includeHistory', 'offset'] }),
    }] : []), ...(options.cards ? [{ name: cardTool.name, description: cardTool.description, parameters: Schema.object({ properties: {
      kind: Schema.enumString({ enum: ['note', 'checklist', 'chart'] }), title: Schema.string(), body: Schema.string(), items: Schema.array({ items: Schema.string() }), chart: chartSchema,
    }, optionalProperties: ['items', 'chart'] }) }, { name: cardTool.manageCards.name, description: cardTool.manageCards.description, parameters: Schema.object({ properties: {
      action: Schema.enumString({ enum: cardTool.manageCards.actions }), cardId: Schema.string(), item: Schema.integer({ description: 'Checklist item number, counting from 1, for check and uncheck' }),
    }, optionalProperties: ['cardId', 'item'] }) }] : []), ...(options.workspace ? [{ name: workspaceTool.name, description: workspaceTool.description, parameters: Schema.object({ properties: {
      operation: Schema.enumString({ enum: ['status', 'connections', 'tools', 'call', 'task', 'intent'] }), service: Schema.enumString({ enum: ['gmail', 'chat', 'calendar', 'docs', 'sheets', 'drive'] }), connectionId: Schema.string(), toolName: Schema.string(), argumentsJson: Schema.string(), taskId: Schema.string(),
      intent: Schema.enumString({ enum: Object.keys(intentConfig.intents) }), paramsJson: Schema.string(),
    }, optionalProperties: ['service', 'connectionId', 'toolName', 'argumentsJson', 'taskId', 'intent', 'paramsJson'] }) }] : []), ...(options.setupContext ? [{ name: setupTool.name, description: setupTool.description, parameters: Schema.object({ properties: {
      action: Schema.enumString({ enum: ['status', 'services', 'connect', 'navigate', 'prepare', 'next', 'skip', 'back', 'dismiss', 'restart'] }), step: Schema.enumString({ enum: setupTool.steps.map(step => step.id) }), target: Schema.enumString({ enum: setupTool.steps.map(step => step.id) }), services: Schema.array({ items: Schema.enumString({ enum: setupTool.services }) }),
    }, optionalProperties: ['step', 'services', 'target'] }) }] : [])] }] } : {}),
  }
}
