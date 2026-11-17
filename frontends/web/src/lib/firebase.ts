import { getApp, getApps, initializeApp, type FirebaseOptions } from 'firebase/app'
import { CustomProvider, initializeAppCheck, ReCaptchaEnterpriseProvider } from 'firebase/app-check'
import { getAI, getLiveGenerativeModel, GoogleAIBackend, ResponseModality, Schema } from 'firebase/ai'
import reminderTool from '../../../../shared/config/reminder-tool.json'
import workspaceTool from '../../../../shared/config/workspace-tool.json'
import cardTool from '../../../../shared/config/card-tool.json'
import browserTool from '../../../../shared/config/browser-tool.json'
import screenTool from '../../../../shared/config/screen-awareness.json'
import setupTool from '../../../../shared/config/setup-tool.json'
import { deviceTimeInstruction } from './device-time'

const chartSchema = Schema.object({ properties: {
  type: Schema.enumString({ enum: ['line', 'bar', 'area', 'pie', 'donut'] }),
  dataKind: Schema.enumString({ enum: ['illustrative', 'provided', 'calculated', 'sourced'] }),
  labels: Schema.array({ items: Schema.string() }),
  series: Schema.array({ items: Schema.object({ properties: { name: Schema.string(), values: Schema.array({ items: Schema.number({ nullable: true }) }) } }) }),
  xLabel: Schema.string(), yLabel: Schema.string(), unit: Schema.string(), source: Schema.string(),
}, optionalProperties: ['xLabel', 'yLabel', 'unit', 'source'] })

export function createVoiceModel(config: FirebaseOptions, options: {
  model: string; voice: string; systemInstruction: string; debugToken?: string; siteKey?: string; reminders?: boolean; cards?: boolean; workspace?: boolean; browser?: boolean; screen?: boolean; maxOutputTokens?: number; setupContext?: string
}) {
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
  return getLiveGenerativeModel(getAI(app, {
    backend: new GoogleAIBackend(), useLimitedUseAppCheckTokens: true,
  }), {
    model: options.model,
    generationConfig: {
      responseModalities: [ResponseModality.AUDIO],
      speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: options.voice } } },
      maxOutputTokens: options.maxOutputTokens ?? 4096,
      inputAudioTranscription: {}, outputAudioTranscription: {},
    },
    systemInstruction: options.systemInstruction + (options.setupContext ? `\n${options.setupContext}` : '') + (options.screen ? `\n${screenTool.instruction}` : '') + (options.browser ? `\n${browserTool.instruction}` : '') + (options.workspace ? `\n${workspaceTool.instruction}` : '') + (options.cards ? `\n${cardTool.instruction}` : '') + (options.reminders ? `\n${reminderTool.instruction}\n${deviceTimeInstruction()}` : ''),
    ...((options.reminders || options.cards || options.workspace || options.browser || options.screen || options.setupContext) ? { tools: [{ functionDeclarations: [...(options.screen ? [{ name: screenTool.name, description: screenTool.description, parameters: Schema.object({ properties: { action: Schema.enumString({ enum: ['snapshot', 'stream', 'status', 'stop'] }), question: Schema.string() }, optionalProperties: ['question'] }) }] : []), ...(options.browser ? [{ name: browserTool.name, description: browserTool.description, parameters: Schema.object({ properties: { action: Schema.enumString({ enum: ['capabilities', 'profiles', 'open', 'search', 'new_tab', 'new_window'] }), mode: Schema.enumString({ enum: ['current', 'default', 'profile', 'guest'] }), profile: Schema.string(), url: Schema.string(), query: Schema.string() }, optionalProperties: ['mode', 'profile', 'url', 'query'] }) }] : []), ...(options.reminders ? [{ name: reminderTool.name, description: reminderTool.description,
      parameters: Schema.object({ properties: {
        action: Schema.enumString({ enum: ['clock', 'create', 'list', 'edit', 'complete', 'cancel', 'snooze', 'reopen'] }),
        id: Schema.string(), revision: Schema.integer(), title: Schema.string(), dueLocal: Schema.string(), utcOffset: Schema.string(), delayMinutes: Schema.number(),
        includeHistory: Schema.boolean(), offset: Schema.integer(),
      }, optionalProperties: ['id', 'revision', 'title', 'dueLocal', 'utcOffset', 'delayMinutes', 'includeHistory', 'offset'] }),
    }] : []), ...(options.cards ? [{ name: cardTool.name, description: cardTool.description, parameters: Schema.object({ properties: {
      kind: Schema.enumString({ enum: ['note', 'checklist', 'chart'] }), title: Schema.string(), body: Schema.string(), items: Schema.array({ items: Schema.string() }), chart: chartSchema,
    }, optionalProperties: ['items', 'chart'] }) }] : []), ...(options.workspace ? [{ name: workspaceTool.name, description: workspaceTool.description, parameters: Schema.object({ properties: {
      operation: Schema.enumString({ enum: ['status', 'connections', 'tools', 'call', 'task'] }), service: Schema.enumString({ enum: ['gmail', 'chat', 'calendar', 'docs', 'sheets'] }), connectionId: Schema.string(), toolName: Schema.string(), argumentsJson: Schema.string(), taskId: Schema.string(),
    }, optionalProperties: ['service', 'connectionId', 'toolName', 'argumentsJson', 'taskId'] }) }] : []), ...(options.setupContext ? [{ name: setupTool.name, description: setupTool.description, parameters: Schema.object({ properties: {
      action: Schema.enumString({ enum: ['status', 'services', 'connect', 'navigate', 'prepare', 'next', 'skip', 'back', 'dismiss', 'restart'] }), step: Schema.enumString({ enum: setupTool.steps.map(step => step.id) }), target: Schema.enumString({ enum: setupTool.steps.map(step => step.id) }), services: Schema.array({ items: Schema.enumString({ enum: setupTool.services }) }),
    }, optionalProperties: ['step', 'services', 'target'] }) }] : [])] }] } : {}),
  })
}
