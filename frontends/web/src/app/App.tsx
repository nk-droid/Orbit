import { useEffect, useMemo, useRef, useState, useSyncExternalStore, type FormEvent } from 'react'
import { useLiveVoice } from '../lib/use-live-voice'
import AccountGate from './AccountGate'
import { BrowserActions, browserPlatform } from '../lib/browser-actions'
import { signOutAccount, accountError } from '../lib/account'
import type { User } from 'firebase/auth'
import { glassVariables } from '../styles/glass-theme'
import { ReminderStore } from '../lib/reminders'
import { TaskCardStore } from '../lib/task-cards'
import { WorkspaceStore } from '../lib/workspace'
import TaskCards, { TaskCardShelf } from './TaskCards'
import { ScreenAwareness } from '../lib/screen-awareness'
import { screenIntent } from '../lib/screen-policy'
import ScreenAwarenessPanel from './ScreenAwareness'
import OrbitOrb, { OrbitLogo } from '../components/OrbitOrb'
import { SetupStore } from '../lib/setup'
import SetupCard from './SetupCard'
import Onboarding from './Onboarding'

const labels = { idle: 'Idle', standby: 'Standby', connecting: 'Connecting', listening: 'Listening', speaking: 'Speaking', working: 'Working', error: 'Needs attention' }
function MicIcon({ on }: { on: boolean }) {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3M8 22h8" />{on && <path d="m3 3 18 18" />}</svg>
}
export default function App() { return <AccountGate>{user => <OrbitWorkspace key={user.uid} user={user} />}</AccountGate> }
function OrbitWorkspace({ user }: { user: User }) {
  const reminders = useMemo(() => new ReminderStore(user), [user.uid])
  const saved = useSyncExternalStore(reminders.subscribe, reminders.snapshot)
  useEffect(() => { reminders.start(); return () => reminders.stop() }, [reminders])
  const cards = useMemo(() => new TaskCardStore(), [user.uid])
  const shownCards = useSyncExternalStore(cards.subscribe, cards.snapshot)
  const workspace = useMemo(() => new WorkspaceStore(user, cards), [user.uid])
  useEffect(() => { workspace.start(); return () => workspace.stop() }, [workspace])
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
  const voice = useLiveVoice(reminders, cards, workspace, screen, setup)
  voiceEnabled.current = voice.micOn
  cloudStop.current = voice.stop
  const browser = useMemo(() => new BrowserActions(cards), [cards])
  const [input, setInput] = useState(''), [notice, setNotice] = useState('')
  const [now, setNow] = useState(() => new Date())
  useEffect(() => { const timer = setInterval(() => setNow(new Date()), 30_000); return () => clearInterval(timer) }, [])
  const visible = shownCards.filter(card => !card.minimized)
  const awaiting = visible.some(card => card.workspace && ['pending', 'confirmation_required'].includes(card.workspace.status))
  const displayPhase = localMode ? screenState.phase === 'analyzing' ? 'working' : 'approval' : awaiting && ['idle', 'standby', 'listening'].includes(voice.phase) ? 'approval' : voice.phase
  const label = localMode ? 'Local screen mode' : displayPhase === 'approval' ? 'Awaiting review' : labels[voice.phase]
  const microphoneLabel = !voice.micOn ? 'Microphone off' : voice.phase === 'speaking' && !voice.allowVoiceInterruptions ? 'Listening after reply' : 'Microphone on'
  const busy = voice.phase === 'connecting' || voice.phase === 'working'
  const running = voice.micOn || ['connecting', 'working', 'speaking'].includes(voice.phase)
  async function submit(event: FormEvent) {
    event.preventDefault()
    const value = input
    const intent = screenIntent(value)
    if (intent) { screen.request({ action: intent, question: value }); setInput(''); return }
    if (localMode) return
    if (await voice.sendText(value)) setInput(current => current === value ? '' : current)
  }
  async function signOut() {
    if (saved.queue.length && !window.confirm('Sign out with pending changes? Local unsynced reminder changes will be discarded. Synced reminders stay in your account.')) return
    screen.stop(); await voice.stop()
    try { await signOutAccount() } catch (error) { setNotice(accountError(error)) }
  }
  const conflict = saved.queue.find(item => item.error)
  if (setupState.active) return <Onboarding name={user.displayName?.split(' ')[0] ?? ''} store={setup} voice={voice} onSignOut={() => { void signOut() }} onLeaveSetup={() => screen.stop()} localMode={localMode}>
    {localMode ? <ScreenAwarenessPanel store={screen} state={screenState} /> : <>
      <SetupCard store={setup} workspace={workspace} onVoice={() => { void voice.startOnboarding() }}
        onNotifications={async () => { try { await reminders.enableAlerts() } catch (error) { setNotice(error instanceof Error ? error.message : 'Could not enable notifications.') } }}
        onScreen={() => { screen.request({ action: 'snapshot' }) }} onStopVoice={() => { void voice.stop() }} onBrowser={() => { browser.tool({ action: 'open' }) }} />
      {visible.length > 0 && <TaskCards cards={visible} store={cards} reminders={reminders} workspace={workspace} stopVoice={() => { void voice.stop() }} />}
      {notice && <p role="status">{notice}</p>}
    </>}
  </Onboarding>
  return <main className={`orbit-stage glass-scene state-${displayPhase}${visible.length || localMode || setupState.active ? ' has-task-cards' : ''}`} style={glassVariables}>
    <header className="orbit-topbar">
      <div className="orbit-wordmark"><OrbitLogo /><span>Orbit</span></div>
      <div className="orbit-readouts"><span className="orbit-system"><i />Voice <b>{label}</b></span><time className="orbit-date">{now.toLocaleDateString(undefined, { day: '2-digit', month: 'short' })}</time><time>{now.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}</time></div>
      <button className="orbit-utility" aria-label="Google accounts and tasks" title="Google accounts and tasks" onClick={() => { void workspace.refresh(true) }}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 6h9m5 0h4M3 12h3m5 0h10M3 18h11m5 0h2" /><circle cx="14.5" cy="6" r="2.5" /><circle cx="8.5" cy="12" r="2.5" /><circle cx="16.5" cy="18" r="2.5" /></svg></button>
      <details className="orbit-menu"><summary aria-label="Account and controls"><span className="orbit-account-initial">{(user.displayName || user.email || 'O').slice(0, 1).toUpperCase()}</span></summary><div>
        <p>{user.email}</p>
        <button onClick={() => setup.restart()}>Set up Orbit</button>
        <button onClick={() => { void workspace.refresh(true) }}>Google accounts and tasks</button>
        <button onClick={() => { browser.tool({ action: 'open' }) }}>Open Chrome</button>
        <button onClick={() => { screen.request({ action: 'snapshot' }) }}>See my screen</button>
        <button onClick={() => { screen.request({ action: 'stream' }) }}>Watch my screen</button>
        {screenState.approved && <button onClick={() => screen.stop()}>Stop screen access</button>}
        {browserPlatform() === 'macos' && <button onClick={() => { browser.tool({ action: 'profiles' }) }}>Chrome profiles</button>}
        <button aria-pressed={voice.allowVoiceInterruptions} onClick={() => { voice.setVoiceInterruptions(!voice.allowVoiceInterruptions); setNotice(voice.allowVoiceInterruptions ? 'Orbit finishes speaking before listening again.' : 'You can speak over Orbit. Headphones help prevent echo.') }}>Voice interruptions: {voice.allowVoiceInterruptions ? 'on' : 'off'}</button>
        <button onClick={() => { void reminders.enableAlerts().catch(error => setNotice(error.message)) }}>Enable notifications</button>
        <button onClick={() => { void reminders.sync(); setNotice('Sync requested.') }}>Sync saved changes{saved.queue.length ? ` (${saved.queue.length})` : ''}</button>
        {voice.phase !== 'idle' && <button onClick={() => { void voice.stop() }}>End conversation</button>}
        {shownCards.length > 0 && <button onClick={() => cards.clear()}>Clear task cards</button>}
        <button onClick={() => { void signOut() }}>Sign out</button>
      </div></details>
    </header>
    <div className="orbit-content">
      <div className="orbit-workspace">
        <section className="orbit-presence" aria-label="Orbit assistant">
          <div className="orbit-coordinate" aria-hidden="true">PERSONAL ASSISTANT</div>
          <OrbitOrb phase={displayPhase} onClick={() => { if (!localMode) void (running ? voice.stop() : voice.start()) }} label={running ? 'Stop Orbit and turn off microphone' : 'Talk to Orbit'} />
          <p className="orbit-state" role="status" aria-live="polite">{label}</p>
          <div className={`orbit-response${voice.reply ? ' is-reply' : ''}`} aria-live="polite" aria-atomic="false">
            {localMode ? <p className="orbit-hint">Screen questions and answers stay in the local panel. Close it to resume cloud conversation.</p> : voice.error ? <p role="alert" className="orbit-error">{voice.error}</p> : voice.reply ? <p>{voice.reply}</p> : <p className="orbit-hint">Type a thought. Or tap Orbit to talk.</p>}
          </div>
          {(notice || saved.message) && <p className="orbit-feedback" role="status">{notice || saved.message}{notice && <button aria-label="Dismiss notice" onClick={() => setNotice('')}>×</button>}</p>}
          {conflict && <div className="orbit-feedback orbit-conflict"><p>{conflict.error}</p><button onClick={() => { reminders.discard(conflict.id); setNotice('Local changes discarded. Syncing the latest version.') }}>Use latest saved version</button></div>}
        </section>
        {localMode && <ScreenAwarenessPanel store={screen} state={screenState} />}
        {!localMode && visible.length > 0 && <TaskCards cards={visible} store={cards} reminders={reminders} workspace={workspace} stopVoice={() => { void voice.stop() }} />}
      </div>
      <TaskCardShelf cards={shownCards} store={cards} />
    </div>
    <footer className="orbit-dock">
      <OrbitOrb phase={displayPhase} small />
      <div className="orbit-dock-state"><b>{label}</b><span>{microphoneLabel}</span></div>
      <form className="orbit-composer" onSubmit={event => { void submit(event) }}>
        <input disabled={localMode} value={input} onChange={event => setInput(event.target.value)} maxLength={2000} placeholder="Type to Orbit, or just say it…" aria-label="Message Orbit" autoComplete="off" />
        <button type="button" className={voice.micOn ? 'mic-active' : ''} onClick={() => { if (!localMode) void (running ? voice.stop() : voice.start()) }} aria-label={running ? 'End conversation' : 'Use microphone'} title={running ? 'End conversation' : 'Use microphone'}><MicIcon on={voice.micOn} /></button>
        <button type="submit" disabled={localMode || !input.trim() || busy} aria-label="Send message" title="Send message"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14m-6-6 6 6-6 6" /></svg></button>
      </form>
      <span className="orbit-mic-note">{microphoneLabel}</span>
    </footer>
  </main>
}
