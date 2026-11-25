import { useEffect, useSyncExternalStore } from 'react'
import { handleSetup, SetupStore } from '../lib/setup'
import { googleServices, type WorkspaceStore } from '../lib/workspace'

export default function SetupCard({ store, workspace, onVoice, onNotifications, onScreen, onStopVoice, onBrowser, onLocation }: {
  store: SetupStore; workspace: WorkspaceStore; onVoice: () => void; onNotifications: () => Promise<unknown>; onScreen: () => void; onStopVoice: () => void; onBrowser?: () => void; onLocation: () => void
}) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const google = useSyncExternalStore(workspace.subscribe, workspace.snapshot)
  // Google status refreshes when the card appears and when the app returns to the foreground (no Refresh button).
  useEffect(() => {
    const again = () => { if (document.visibilityState !== 'hidden') void workspace.refresh(false, true) }
    again(); document.addEventListener('visibilitychange', again); window.addEventListener('focus', again)
    return () => { document.removeEventListener('visibilitychange', again); window.removeEventListener('focus', again) }
  }, [workspace])
  if (!state.active) return null
  const step = store.step, ready = store.canContinue()
  function choose(action: string) { store.choose(action) }
  return <aside className="task-card setup-card" data-action-requested={state.actionRequested} aria-label="Set up Orbit">
    <header><div><h2>{step.title}</h2></div></header>
    <div className="task-card-body">
      <p>{step.prompt}</p>
      {step.id === 'google' && <>
        <div className="workspace-services">{Object.entries(googleServices).map(([id, label]) => <label key={id}><input type="checkbox" checked={state.services.includes(id)} onChange={() => store.tool({ action: 'services', step: 'google', services: state.services.includes(id) ? state.services.filter(value => value !== id) : [...state.services, id] })} />{label}</label>)}</div>
        <p role="status">{google.status ? google.status.configured ? `${google.status.connections.length} Google account(s) connected. You can add more.` : 'Google is not configured yet. You can skip this step.' : 'Checking Google availability…'}</p>
        <button className="setup-action" disabled={!google.status?.configured || google.busy || !state.services.length} onClick={() => { void handleSetup({ action: 'connect', step: 'google', services: state.services }, store, workspace) }}>{google.busy ? 'Preparing Google connection…' : step.button}</button>
        {google.authorizationUrl && [...google.authorizationServices].sort().join(',') === [...state.services].sort().join(',') && <a className="workspace-continue" href={google.authorizationUrl} target="_blank" rel="noopener noreferrer" onClick={onStopVoice}>Continue with Google ↗</a>}
        {google.error && <p className="orbit-error" role="alert">{google.error}</p>}
      </>}
      {step.id === 'notifications' && <><p className="task-card-meta">Reminder times follow this device’s timezone.</p><button className="setup-action" onClick={() => { choose('prepare'); void onNotifications().then(() => { if (store.step.id === 'notifications' && typeof Notification !== 'undefined' && Notification.permission === 'granted') choose('next') }) }}>{step.button}</button></>}
      {step.id === 'voice' && <><p className="task-card-meta">Voice uses cloud AI. The microphone starts when you choose it.</p><button className="setup-action" onClick={onVoice}>{step.button}</button></>}
      {step.id === 'browser' && <><p className="task-card-meta">Open Chrome on this device.</p><button className="setup-action" onClick={onBrowser}>Open Chrome</button></>}
      {step.id === 'location' && <><p className="task-card-meta">Asked only now, on your tap. Orbit rounds it to about 1 km before use and doesn’t save it.</p><button className="setup-action" onClick={() => { choose('prepare'); onLocation() }}>{step.button}</button></>}
      {step.id === 'screen' && <><p className="task-card-meta">Images and answers stay on this device. Opening setup does not approve capture.</p><button className="setup-action" onClick={() => { choose('prepare'); onScreen() }}>{step.button}</button></>}
      {step.id === 'done' && <p>Connected Google accounts: {google.status?.connections.length ?? 'not checked'}. You can add accounts or revisit integrations from your account menu whenever you like.</p>}
      {state.actionRequested && <p role="status">Use the button above to finish this step. Google consent and OS permissions need your interaction.</p>}
      <div className="task-card-actions">
        {state.index > 0 && <button className="quiet" onClick={() => choose('back')}>Back</button>}
        {ready && <button className="primary" onClick={() => choose('next')}>{step.id === 'done' ? 'Start using Orbit' : step.id === 'welcome' ? 'Connect my apps' : 'Continue'}</button>}
        {step.id !== 'done' && <button className="quiet" onClick={() => choose('skip')}>Skip for now</button>}
      </div>
      {state.error && <p role="status">{state.error}</p>}
    </div>
  </aside>
}
