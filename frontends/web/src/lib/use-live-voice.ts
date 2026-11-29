import type { GitHubStore } from './github'
import type { NotionStore } from './notion'
import type { ApprovalGroup } from './approval-group'
import type { DeviceCommandStore } from './device-commands'
import type { MemoryStore } from './memory'
import type { OrbitSettings } from './orbit-settings'
import voiceConfig from '../../../../shared/config/voice.json'
import { useEffect, useRef, useState } from 'react'
import { LiveVoice, type VoiceState } from './live-voice'
import type { ReminderStore } from './reminders'
import type { WorkspaceStore } from './workspace'
import type { ScreenAwareness } from './screen-awareness'
import type { TaskCardStore } from './task-cards'
import type { SetupStore } from './setup'
import type { BrowserSessionStore } from './browser-session'
import type { WorkflowStore } from './workflows'
import type { TaskStore } from './tasks'
import type { MapsStore } from './maps'
import type { ConversationLog } from './conversation'

export function useLiveVoice(reminders: ReminderStore, cards?: TaskCardStore, workspace?: WorkspaceStore, screen?: ScreenAwareness, setup?: SetupStore, browse?: BrowserSessionStore, workflows?: WorkflowStore, tasks?: TaskStore, maps?: MapsStore, conversation?: ConversationLog, devices?: DeviceCommandStore, memory?: MemoryStore, notion?: NotionStore, github?: GitHubStore, group?: ApprovalGroup, settings?: OrbitSettings) {
  const [state, setState] = useState<VoiceState>({ phase: 'idle', error: null, micOn: false, reply: '', status: '', allowVoiceInterruptions: !voiceConfig.protectSpeakerReplies })
  const controller = useRef<LiveVoice | null>(null)
  controller.current ??= new LiveVoice(setState, reminders, cards, workspace, screen, setup, browse, workflows, tasks, maps, conversation, devices, memory, notion, github, group, settings)
  // What happened to each change the assistant prepared (outcomes.ts).
  useEffect(() => { controller.current!.outcomes = group?.outcomes; return () => { if (controller.current) controller.current.outcomes = undefined } }, [group])
  useEffect(() => {
    const stop = () => { void controller.current?.stop() }
    const visibility = () => { if (document.hidden) stop() }
    window.addEventListener('pagehide', stop)
    window.addEventListener('offline', stop)
    document.addEventListener('visibilitychange', visibility)
    return () => {
      window.removeEventListener('pagehide', stop)
      window.removeEventListener('offline', stop)
      document.removeEventListener('visibilitychange', visibility)
      stop()
    }
  }, [])
  return { ...state, setVoiceInterruptions: (allowed: boolean) => controller.current!.setVoiceInterruptions(allowed), start: () => controller.current!.start(), startOnboarding: () => controller.current!.startOnboarding(), stop: () => controller.current!.stop(), sendText: (text: string) => controller.current!.sendText(text), phaseNow: () => controller.current!.phaseNow(), hearTyped: (text: string) => controller.current!.hearTyped(text), applyReplay: (plan: Parameters<LiveVoice['applyReplay']>[0]) => controller.current!.applyReplay(plan) }
}
