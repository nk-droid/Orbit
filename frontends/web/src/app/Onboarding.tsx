import { useState, useSyncExternalStore, type ReactNode } from 'react'
import { glassVariables } from '../styles/glass-theme'
import { setupSteps, type SetupStore } from '../lib/setup'
import type { useLiveVoice } from '../lib/use-live-voice'
import WelcomePresence from './WelcomePresence'

export default function Onboarding({ name, store, voice, children, onSignOut, onLeaveSetup, localMode = false }: {
  name: string; store: SetupStore; voice: ReturnType<typeof useLiveVoice>; children: ReactNode; onSignOut: () => void; onLeaveSetup: () => void; localMode?: boolean
}) {
  const state = useSyncExternalStore(store.subscribe, store.snapshot)
  const [input, setInput] = useState('')
  const busy = voice.phase === 'connecting' || voice.phase === 'working'
  const canTalk = !localMode && (!busy || voice.micOn)
  const caption = localMode ? 'Local screen setup' : store.step.id === 'welcome' && name ? `Good to have you, ${name}.` : voice.phase === 'idle' ? undefined : voice.phase
  return <main className="onboarding-screen welcome-split glass-scene" style={glassVariables} aria-label="Orbit onboarding">
    <WelcomePresence phase={localMode ? 'approval' : voice.phase} caption={caption} onOrbit={canTalk ? () => { void voice.startOnboarding() } : undefined} label={voice.micOn ? 'Stop listening' : 'Talk with Orbit'}>
      {/* Orbit says its reply aloud; the transcript is for screen readers only. */}
      {!localMode && voice.reply && <p className="sr-only" aria-live="polite">{voice.reply}</p>}
      <button className="primary" disabled={!canTalk} aria-pressed={voice.micOn} onClick={() => { void voice.startOnboarding() }}>{voice.micOn ? 'Stop listening' : 'Talk with Orbit'}</button>
      {voice.error && <p className="orbit-error" role="alert">{voice.error}</p>}
    </WelcomePresence>
    <section className="onboarding-surface">
      <header className="onboarding-topbar"><span className="eyebrow">{state.index + 1} / {setupSteps.length}</span><div><button className="destructive" onClick={onSignOut}>Sign out</button><button className="quiet" onClick={() => { onLeaveSetup(); void voice.stop(); store.choose('dismiss') }}>Set up later</button></div></header>
      <div className="onboarding-step-progress" role="progressbar" aria-label="Onboarding progress" aria-valuenow={state.index + 1} aria-valuemin={1} aria-valuemax={setupSteps.length}><span style={{width:`${(state.index + 1) / setupSteps.length * 100}%`}} /></div>
      <div className="onboarding-conversation">{children}</div>
      <form className="onboarding-compose" onSubmit={event => { event.preventDefault(); const value = input; void voice.sendText(value).then(sent => { if (sent) setInput(current => current === value ? '' : current) }) }}><input aria-label="Reply to Orbit during onboarding" placeholder="Or tell Orbit…" maxLength={2000} value={input} disabled={localMode} onChange={event => setInput(event.target.value)} /><button type="submit" className="primary" disabled={localMode || busy || !input.trim()}>Send</button></form>
    </section>
  </main>
}
