import { useSyncExternalStore } from 'react'
import { SetupStore } from '../lib/setup'
import { googleServices, type WorkspaceStore } from '../lib/workspace'

export default function SetupCard({ store, workspace, onVoice, onNotifications, onScreen, onStopVoice }: {
  store: SetupStore; workspace: WorkspaceStore; onVoice: () => void; onNotifications: () => Promise<unknown>; onScreen: () => void; onStopVoice: () => void
}) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const google = useSyncExternalStore(workspace.subscribe, workspace.snapshot)
  if (!state.active) return null
  const step = store.step, ready = store.canContinue()
  function choose(action: string) { store.choose(action) }
  return <aside className="task-card setup-card" data-action-requested={state.actionRequested} aria-label="Set up Orbit">
    <header><div><p className="task-card-eyebrow">Set up Orbit · {state.index + 1} of 5</p><h2>{step.title}</h2></div><button className="task-card-dismiss" onClick={() => choose('dismiss')} aria-label="Set up later">×</button></header>
    <div className="task-card-body">
      <p>{step.prompt}</p>
      {step.id === 'google' && <>
        <div className="workspace-services">{Object.entries(googleServices).map(([id, label]) => <label key={id}><input type="checkbox" checked={state.services.includes(id)} onChange={() => store.tool({ action: 'services', step: 'google', services: state.services.includes(id) ? state.services.filter(value => value !== id) : [...state.services, id] })} />{label}</label>)}</div>
        <p role="status">{google.status ? google.status.configured ? `${google.status.connections.length} Google account(s) connected. You can add more.` : 'Google services are not configured by this Orbit host yet. Skip for now and connect later.' : 'Checking Google availability. The shared backend must be running to connect accounts.'}</p>
        <button className="setup-action" disabled={!google.status?.configured || google.busy || !state.services.length} onClick={() => { choose('prepare'); void workspace.connect(state.services) }}>{step.button}</button>
        {google.authorizationUrl && [...google.authorizationServices].sort().join(',') === [...state.services].sort().join(',') && <a className="workspace-continue" href={google.authorizationUrl} target="_blank" rel="noopener noreferrer" onClick={onStopVoice}>Continue with Google ↗</a>}
        <button disabled={google.busy} onClick={() => { void workspace.refresh(false, true) }}>Refresh Google status</button>
        {google.error && <p className="orbit-error" role="alert">{google.error}</p>}
      </>}
      {step.id === 'notifications' && <><p className="task-card-meta">Your device timezone is detected automatically. Notifications are optional and device-specific.</p><button className="setup-action" onClick={() => { choose('prepare'); void onNotifications().then(() => { if (store.step.id === 'notifications' && typeof Notification !== 'undefined' && Notification.permission === 'granted') choose('next') }) }}>{step.button}</button></>}
      {step.id === 'voice' && <><p className="task-card-meta">Voice and typed chat use cloud Gemini Live. Microphone access starts only when you choose it.</p><button className="setup-action" onClick={onVoice}>{step.button}</button></>}
      {step.id === 'screen' && <><p className="task-card-meta">Images and answers stay on this device. Opening setup does not approve capture.</p><button className="setup-action" onClick={() => { choose('prepare'); onScreen() }}>{step.button}</button></>}
      {step.id === 'done' && <p>Connected Google accounts: {google.status?.connections.length ?? 'not checked'}. Skipped options stay optional; reopen Set up Orbit from your account menu at any time.</p>}
      {state.actionRequested && <p role="status">Use the button above to finish this step. Google consent and OS permissions need your interaction.</p>}
      <div className="task-card-actions">
        {state.index > 0 && <button onClick={() => choose('back')}>Back</button>}
        {ready && <button onClick={() => choose('next')}>{step.id === 'done' ? 'Finish setup' : 'Continue'}</button>}
        {step.id !== 'done' && <button onClick={() => choose('skip')}>Skip for now</button>}
        <button onClick={onVoice}>Talk through setup</button>
        <button onClick={() => choose('dismiss')}>Set up later</button>
      </div>
      <p className="task-card-meta">Use the choices, type a reply, or tap Talk through setup and answer by voice. Say “Skip for now” or “Back” at any step.</p>
      {state.error && <p role="status">{state.error}</p>}
    </div>
  </aside>
}
