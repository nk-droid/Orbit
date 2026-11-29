import { MemoryStore } from '../lib/memory'
import { extractFacts } from '../lib/memory-extract'
import { draftReminder, isReminderRequest, prepareOfflineCapture } from '../lib/offline-capture'
import { DeviceCommandStore } from '../lib/device-commands'
import { useEffect, useMemo, useRef, useState, useSyncExternalStore, type CSSProperties, type FormEvent } from 'react'
import { useLiveVoice } from '../lib/use-live-voice'
import AccountGate from './AccountGate'
import { BrowserActions } from '../lib/browser-actions'
import { signOutAccount, accountError } from '../lib/account'
import type { User } from 'firebase/auth'
import { glassVariables } from '../styles/glass-theme'
import { ReminderStore } from '../lib/reminders'
import { TaskCardStore } from '../lib/task-cards'
import { WorkspaceStore } from '../lib/workspace'
import { NotionStore } from '../lib/notion'
import { ApprovalGroup, type GroupMember } from '../lib/approval-group'
import type { Via } from '../lib/confirmations'
import { decideApproval } from '../lib/voice-approval'
import { OrbitSettings, type SettingsHost } from '../lib/orbit-settings'
import { GitHubStore } from '../lib/github'
import { BrowserSessionStore } from '../lib/browser-session'
import { WorkflowStore } from '../lib/workflows'
import { TaskStore } from '../lib/tasks'
import { MapsStore } from '../lib/maps'
import { ConversationLog } from '../lib/conversation'
import { coarseLocation, forgetLocation } from '../lib/location'
import { AboutGoogle, ConversationPanel } from './GoogleCards'
import { SettingsPanel } from './SettingsPanel'
import TaskCards, { CardUndo, TaskCardShelf } from './TaskCards'
import { ScreenAwareness, attachScreenGroup, screenGroupActions } from '../lib/screen-awareness'
import { screenIntent } from '../lib/screen-policy'
import { checkMessage, composerCounter, MESSAGE_LIMIT, restoreComposer } from '../lib/composer'
import { isBlank, plainMessage } from '../lib/text'
import ScreenAwarenessPanel from './ScreenAwareness'
import OrbitOrb, { OrbitLogo } from '../components/OrbitOrb'
import { SetupStore } from '../lib/setup'
import SetupCard from './SetupCard'
import Onboarding from './Onboarding'
import { LightText } from './RichText'

const labels = { idle: 'Idle', standby: 'Standby', connecting: 'Connecting', listening: 'Listening', speaking: 'Speaking', working: 'Working', error: 'Needs attention' }
function MicIcon({ on }: { on: boolean }) {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M8 22h8" />{on && <path d="m3 3 18 18" />}</svg>
}
export default function App() { return <AccountGate>{user => <OrbitWorkspace key={user.uid} user={user} />}</AccountGate> }
function OrbitWorkspace({ user }: { user: User }) {
  const reminders = useMemo(() => new ReminderStore(user), [user.uid])
  const saved = useSyncExternalStore(reminders.subscribe, reminders.snapshot)
  useEffect(() => { void prepareOfflineCapture() }, [])
  useEffect(() => { reminders.start(); return () => reminders.stop() }, [reminders])
  const cards = useMemo(() => new TaskCardStore(), [user.uid])
  const shownCards = useSyncExternalStore(cards.subscribe, cards.snapshot)
  const deck = useSyncExternalStore(cards.subscribe, cards.deckView)
  const stageLayout = useSyncExternalStore(cards.subscribe, cards.layoutState)
  const stageRef = useRef<HTMLDivElement>(null)
  const workspace = useMemo(() => new WorkspaceStore(user, cards), [user.uid])
  useEffect(() => { workspace.start(); return () => workspace.stop() }, [workspace])
  const notion = useMemo(() => new NotionStore(user, cards), [user.uid])
  useEffect(() => { notion.start(); return () => notion.stop() }, [notion])
  const github = useMemo(() => new GitHubStore(user, cards), [user.uid])
  useEffect(() => { github.start(); return () => github.stop() }, [github])
  const browse = useMemo(() => new BrowserSessionStore(user, cards), [user.uid])
  useEffect(() => { browse.start(); void browse.refresh(); return () => browse.stop() }, [browse])
  const workflowDevice = useMemo(() => new BrowserActions(cards, undefined, browse.localChrome), [cards, browse])
  const workflows = useMemo(() => new WorkflowStore(user, cards, args => workflowDevice.tool(args)), [user.uid])
  useEffect(() => { workflows.start(); return () => workflows.stop() }, [workflows])
  const tasks = useMemo(() => new TaskStore(user, cards, reminders), [user.uid])
  const taskState = useSyncExternalStore(tasks.subscribe, tasks.snapshot)
  useEffect(() => { tasks.start(); return () => tasks.stop() }, [tasks])
  const devices = useMemo(() => new DeviceCommandStore(tasks.request, cards), [tasks, cards])
  useEffect(() => { devices.start(); return () => devices.stop() }, [devices])
  const conversation = useMemo(() => new ConversationLog(), [user.uid])
  const memory = useMemo(() => new MemoryStore(tasks.request, cards, { extract: extractFacts }), [tasks, cards])
  const memoryState = useSyncExternalStore(memory.subscribe, memory.snapshot)
  useEffect(() => { void memory.load() }, [memory])
  const maps = useMemo(() => new MapsStore(user, cards), [user.uid])
  const [panel, setPanel] = useState<'conversation' | 'about' | 'settings' | null>(null)
  const [memoryFilter, setMemoryFilter] = useState<'' | 'learned' | 'suggested'>('')
  useEffect(() => () => { conversation.clear(); forgetLocation() }, [conversation])
  const cloudStop = useRef<() => Promise<void>>(async () => {})
  const screen = useMemo(() => new ScreenAwareness(user.uid, () => cloudStop.current()), [user.uid])
  const screenState = useSyncExternalStore(screen.subscribe, screen.snapshot)
  const localMode = screenState.phase !== 'idle'
  useEffect(() => { const stop = () => screen.stop(); window.addEventListener('pagehide', stop); return () => { window.removeEventListener('pagehide', stop); screen.dispose() } }, [screen])
  const voiceEnabled = useRef(false)
  const setup = useMemo(() => new SetupStore(user.uid, () => ({ googleConfigured: workspace.snapshot().status?.configured ?? null,
    googleConnections: workspace.snapshot().status?.connections.length ?? 0,
    googleServices: [...new Set(workspace.snapshot().status?.connections.flatMap(row => row.services) ?? [])],
    notificationsEnabled: typeof Notification !== 'undefined' && Notification.permission === 'granted', voiceEnabled: voiceEnabled.current,
    screenReady: screen.snapshot().ready && screen.snapshot().approved })), [user.uid, workspace, screen])
  const setupState = useSyncExternalStore(setup.subscribe, setup.snapshot)
  useEffect(() => { setup.start(); return () => setup.dispose() }, [setup])
  const host = useRef<SettingsHost>({})
  const orbitSettings = useMemo(() => new OrbitSettings(() => host.current), [user.uid])
  // One approval group across every kind of review (spec: parallel-tools §4.5, docs/features/confirmations.md): reviews prepared in
  // one turn, decided together or by the user's own spoken or typed yes or no.
  const group = useMemo(() => {
    const browserActions = { approve: (member: GroupMember, via: Via) => (member.id.startsWith('run:') ? workflows : browse).groupActions.approve(member, via), reject: (member: GroupMember, via?: Via) => (member.id.startsWith('run:') ? workflows : browse).groupActions.reject(member, via) }
    const value = new ApprovalGroup({ notion: notion.groupActions, github: github.groupActions, google: workspace.groupActions, browser: browserActions,
      tasks: tasks.groupActions, workflow: workflows.groupActions, memory: memory.groupActions, screen: screenGroupActions(screen), settings: orbitSettings.groupActions })
    notion.group = value; github.group = value; workspace.group = value; browse.group = value; tasks.group = value; workflows.group = value; memory.group = value; orbitSettings.group = value; attachScreenGroup(screen, value)
    return value
  }, [notion, github, workspace, browse, tasks, workflows, memory, screen, orbitSettings])
  useEffect(() => group.subscribe(() => cards.recordGroup(group.view())), [group, cards])
  const memoryActions = { onContinue: (yes: boolean) => { void memory.choose(yes).then(plan => voice.applyReplay(plan)).catch(error => setNotice(error.message)) }, onReview: () => { setMemoryFilter('learned'); setPanel('settings') } }
  const voice = useLiveVoice(reminders, cards, workspace, screen, setup, browse, workflows, tasks, maps, conversation, devices, memory, notion, github, group, orbitSettings)
  voiceEnabled.current = voice.micOn
  cloudStop.current = voice.stop
  host.current = { memory, reminders, workspace, notion, github, workflows, browse, setup, screen,
    interruptions: () => voice.allowVoiceInterruptions, setInterruptions: allowed => voice.setVoiceInterruptions(allowed),
    openPanel: (target, section) => { setMemoryFilter(''); setPanel(target); if (section) setTimeout(() => document.querySelector('.memory-settings')?.scrollIntoView?.({ block: 'start' }), 50) },
    closePanel: () => setPanel(null), signOut: () => { void signOut() } }
  const browser = useMemo(() => new BrowserActions(cards, undefined, browse.localChrome), [cards, browse])
  // The stage is the area between the top bar and the input dock; its size drives where cards sit.
  useEffect(() => {
    const element = stageRef.current
    if (!element || typeof ResizeObserver === 'undefined') return
    const apply = () => cards.setStage(element.clientWidth, element.clientHeight)
    apply(); const observer = new ResizeObserver(apply); observer.observe(element)
    return () => observer.disconnect()
  }, [cards, setupState.active])
  const [pulse, setPulse] = useState(false)
  const seenCards = useRef(new Set<string>())
  useEffect(() => {
    const open = shownCards.filter(card => !card.minimized)
    const fresh = open.filter(card => !seenCards.current.has(card.id)); open.forEach(card => seenCards.current.add(card.id))
    if (!fresh.length) return
    setPulse(true); const timer = setTimeout(() => setPulse(false), 220)
    return () => clearTimeout(timer)
  }, [shownCards.filter(card => !card.minimized).map(card => card.id).join()])
  const [input, setInput] = useState(''), [notice, setNotice] = useState('')
  const [now, setNow] = useState(() => new Date())
  useEffect(() => { const timer = setInterval(() => setNow(new Date()), 30_000); return () => clearInterval(timer) }, [])
  const visible = shownCards.filter(card => !card.minimized)
  const awaiting = visible.some(card => (card.workspace && ['pending', 'confirmation_required'].includes(card.workspace.status)) || ((card.kind === 'notion_review' || card.kind === 'github_review') && card.status === 'pending'))
  const displayPhase = localMode ? screenState.phase === 'analyzing' ? 'working' : 'approval' : awaiting && ['idle', 'standby', 'listening'].includes(voice.phase) ? 'approval' : voice.phase
  const label = localMode ? 'Local screen mode' : displayPhase === 'approval' ? 'Awaiting review' : labels[voice.phase]
  const microphoneLabel = !voice.micOn ? 'Microphone off' : voice.phase === 'speaking' && !voice.allowVoiceInterruptions ? 'Listening after reply' : 'Microphone on'
  const busy = voice.phase === 'connecting' || voice.phase === 'working'
  const running = voice.micOn || ['connecting', 'working', 'speaking'].includes(voice.phase)
  async function submit(event: FormEvent) {
    event.preventDefault()
    const value = input
    // Over-limit text is refused where the user can see it, never cut short.
    const check = checkMessage(value)
    if (!check.ok) { if (check.message) setNotice(check.message); return }
    // The composer clears at once. A failed send puts the text back only if nothing new was typed meanwhile.
    setInput(''); setNotice('')
    const restore = (message: string) => { setInput(current => restoreComposer(current, value)); setNotice(message) }
    // Screen access is waiting for a yes: the user's typed answer decides it without going to the cloud conversation.
    if (screenState.phase === 'confirmation' && decideApproval(value)) { await voice.hearTyped(value); return }
    const intent = screenIntent(value)
    if (intent) { screen.request({ action: intent, question: value }); return }
    if (localMode) { restore('Local screen mode is on. Finish or stop it to send messages.'); return }
    // Offline reminder capture: only when Orbit can't connect, and only with this device's own model (hybrid-inference slice 3).
    const capture = async () => {
      try {
        const draft = await draftReminder(value)
        if (!draft) { restore('Orbit can’t connect right now. Only reminders can be captured offline.'); return }
        cards.recordReminderDraft({ ...draft }); setNotice('')
      } catch (error) { restore(`Orbit can’t connect right now. ${plainMessage(error, 'The reminder couldn’t be captured on this device.')}`) }
    }
    if (typeof navigator !== 'undefined' && navigator.onLine === false && isReminderRequest(value)) { await capture(); return }
    if (await voice.sendText(value)) return
    if (voice.phaseNow() === 'error' && isReminderRequest(value)) await capture()
    else restore('Your message wasn’t sent. Check the connection and try again.')
  }
  async function signOut() {
    if ((saved.queue.length || taskState.outbox.length) && !window.confirm('Sign out with pending changes? Local unsynced reminder and task changes will be discarded. Synced reminders and tasks stay in your account.')) return
    screen.stop(); await voice.stop(); await browse.close(); await tasks.signOut()
    try { await signOutAccount() } catch (error) { setNotice(accountError(error)) }
  }
  const conflict = saved.queue.find(item => item.error)
  if (setupState.active) return <Onboarding name={user.displayName?.split(' ')[0] ?? ''} store={setup} voice={voice} onSignOut={() => { void signOut() }} onLeaveSetup={() => screen.stop()} localMode={localMode}>
    {localMode ? <ScreenAwarenessPanel store={screen} state={screenState} /> : <>
      <SetupCard store={setup} workspace={workspace} onVoice={() => { void voice.startOnboarding() }}
        onNotifications={async () => { try { await reminders.enableAlerts() } catch (error) { setNotice(plainMessage(error, 'Could not enable notifications.')) } }}
        onScreen={() => { screen.request({ action: 'snapshot' }) }} onStopVoice={() => { void voice.stop() }} onBrowser={() => { browser.tool({ action: 'open' }) }} onLocation={() => { void coarseLocation().then(result => setNotice(result.status === 'ok' ? 'Approximate location works for nearby searches this session. It isn’t saved.' : result.message)) }} />
      {visible.length > 0 && <TaskCards cards={visible} store={cards} reminders={reminders} workspace={workspace} notion={notion} github={github} group={group} browse={browse} workflows={workflows} tasks={tasks} memory={memory} memoryActions={memoryActions} onSources={() => setPanel('about')} stopVoice={() => { void voice.stop() }} />}
      {notice && <p role="status">{notice}</p>}
      <CardUndo store={cards} />
    </>}
  </Onboarding>
  return <main className={`orbit-stage glass-scene state-${displayPhase}${visible.length || localMode || setupState.active ? ' has-task-cards' : ''}`} style={glassVariables}>
    <header className="orbit-topbar">
      <div className="orbit-wordmark"><OrbitLogo /><span>Orbit</span></div>
      <div className="orbit-readouts"><span className="orbit-system"><i />Voice <b>{label}</b></span><time className="orbit-date">{now.toLocaleDateString(undefined, { day: '2-digit', month: 'short' })}</time><time>{now.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}</time></div>
      <details className="orbit-menu"><summary aria-label="Account and controls"><span className="orbit-account-initial">{(user.displayName || user.email || 'O').slice(0, 1).toUpperCase()}</span></summary><div>
        <p>{user.email}</p>
        <button onClick={() => { setMemoryFilter(''); setPanel('settings') }}>Settings</button>
        <button onClick={() => setPanel('conversation')}>Conversation</button>
        {voice.phase !== 'idle' && <button onClick={() => { void voice.stop() }}>End conversation</button>}
        {screenState.approved && <button className="destructive" onClick={() => screen.stop()}>Stop screen access</button>}
        <hr />
        <button className="destructive" onClick={() => { void signOut() }}>Sign out</button>
      </div></details>
    </header>
    <div className="orbit-content">
      <div className="orbit-workspace is-stage" ref={stageRef}>
      <div className="orbit-stage-inner" style={{ height: stageLayout.contentHeight, '--orb-x': `${stageLayout.orb.x}px`, '--orb-y': `${stageLayout.orb.y}px`, '--orb-size': `${stageLayout.orb.size}px`, '--zone-w': `${stageLayout.zone.w}px` } as CSSProperties}>
        <section className="orbit-presence" aria-label="Orbit assistant">
          <div className={`orbit-orb-anchor${pulse ? ' is-pulsing' : ''}`} data-mode={stageLayout.orb.mode}>
            <OrbitOrb phase={displayPhase} onClick={() => { if (!localMode) void (running ? voice.stop() : voice.start()) }} label={running ? 'Stop Orbit and turn off microphone' : 'Talk to Orbit'} />
          </div>
          <div className="orbit-presence-text" data-mode={stageLayout.orb.mode}>
          <p className="orbit-state" role="status" aria-live="polite">{label}</p>
          <div className={`orbit-response${voice.reply ? ' is-reply' : ''}`} aria-live="polite" aria-atomic="false">
            {localMode ? <p className="orbit-hint">Screen questions and answers stay in the local panel. Close it to resume cloud conversation.</p> : voice.error ? <p role="alert" className="orbit-error">{voice.error}</p> : voice.status ? <p className="orbit-hint" role="status">{voice.status}</p> : voice.reply ? <LightText text={voice.reply} /> : <p className="orbit-hint">Type a thought. Or tap Orbit to talk.</p>}
          </div>
          {(notice || saved.message) && <p className="orbit-feedback" role="status">{notice || saved.message}{notice && <button className="icon-button sm" aria-label="Dismiss notice" onClick={() => setNotice('')}>×</button>}</p>}
          {conflict && <div className="orbit-feedback orbit-conflict"><p>{conflict.error}</p><button onClick={() => { reminders.discard(conflict.id); setNotice('Local changes discarded. Syncing the latest version.') }}>Use latest saved version</button></div>}
          </div>
        </section>
        {localMode && <div className="orbit-local-panel"><ScreenAwarenessPanel store={screen} state={screenState} /></div>}
        {!localMode && <TaskCards stage cards={visible} store={cards} reminders={reminders} workspace={workspace} notion={notion} github={github} group={group} browse={browse} workflows={workflows} tasks={tasks} memory={memory} memoryActions={memoryActions} onSources={() => setPanel('about')} stopVoice={() => { void voice.stop() }} />}
      </div>
      </div>
      <CardUndo store={cards} />
      <TaskCardShelf cards={shownCards} store={cards} />
      {panel === 'conversation' && <ConversationPanel log={conversation} onClose={() => setPanel(null)} memory={{ on: memoryState.available && memoryState.enabled, recording: memoryState.recording, notice: memoryState.notice, forget: () => { void memory.forgetConversation().catch(error => setNotice(error.message)) }, fresh: () => { void memory.startFresh().catch(error => setNotice(error.message)) } }} />}
      {panel === 'about' && <AboutGoogle onClose={() => setPanel(null)} />}
      {panel === 'settings' && <SettingsPanel email={user.email ?? ''} onClose={() => setPanel(null)} onSetUp={() => { setPanel(null); setup.restart() }}
        interruptions={voice.allowVoiceInterruptions} onInterruptions={allowed => voice.setVoiceInterruptions(allowed)}
        onEnableAlerts={() => reminders.enableAlerts().catch(error => setNotice(error.message))}
        pending={saved.queue.length}
        screenOn={screenState.approved} memory={memory}
        connections={[{ label: 'Google accounts', open: () => { void workspace.refresh(true) } }, { label: 'Notion workspaces', open: () => { void notion.refresh(true) } }, { label: 'GitHub accounts', open: () => { void github.refresh(true) } }, { label: 'Saved workflows', open: () => { void workflows.refresh() } }, { label: 'Orbit browser', open: () => { void browse.refresh(true) } }]} memoryFilter={memoryFilter} />}
    </div>
    <footer className="orbit-dock">
      <OrbitOrb phase={displayPhase} small />
      <div className="orbit-dock-state"><b>{label}</b><span>{microphoneLabel}</span></div>
      <form className="orbit-composer" onSubmit={event => { void submit(event) }}>
        <input disabled={localMode} value={input} onChange={event => setInput(event.target.value)} maxLength={MESSAGE_LIMIT} placeholder="Type to Orbit, or just say it…" aria-label="Message Orbit" autoComplete="off" />
        {composerCounter(input) && <span className="orbit-composer-count" role="status" aria-live="polite">{composerCounter(input)}</span>}
        <button type="button" className={voice.micOn ? 'icon-button mic-active' : 'icon-button'} onClick={() => { if (!localMode) void (running ? voice.stop() : voice.start()) }} aria-label={running ? 'End conversation' : 'Use microphone'} title={running ? 'End conversation' : 'Use microphone'}><MicIcon on={voice.micOn} /></button>
        <button type="submit" className="icon-button primary" disabled={localMode || isBlank(input) || busy} aria-label="Send message" title="Send message"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-6-6 6 6-6 6" /></svg></button>
      </form>
      <span className="orbit-mic-note">{microphoneLabel}</span>
    </footer>
  </main>
}
