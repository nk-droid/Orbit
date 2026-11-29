import type { ScreenAwareness, ScreenState } from '../lib/screen-awareness'

export default function ScreenAwarenessPanel({ store, state }: { store: ScreenAwareness; state: ScreenState }) {
  if (state.phase === 'idle') return null
  const pending = state.pending
  const busy = ['choosing', 'analyzing'].includes(state.phase)
  return <aside className="task-card local-screen-card" aria-label="Local screen awareness">
    <header><div><p className="task-card-eyebrow">On this device · local answers stay private</p><h2>{pending ? 'Allow screen access for this session?' : 'Local screen awareness'}</h2></div><button className="icon-button sm" onClick={() => store.finish()} aria-label="Close panel and keep session screen access">×</button></header>
    <div className="task-card-body local-screen-body">
      {pending ? <div className="local-screen-consent">
        <p>Allow Orbit to analyze your selected screen, window, or tab for this app session? Later screenshots and watch requests reuse this approval and source. You can also say or type yes or no; the browser’s own screen picker still needs a tap.</p>
        <p>Images and answers stay on this device. Cloud voice stops before analysis. Done keeps access; Stop screen access revokes it. Closing or reloading Orbit clears session approval.</p>
      </div> : <p className="local-screen-status" role="status" data-busy={busy || undefined}>{state.phase === 'choosing' ? 'Choose a source in the browser picker.' : state.phase === 'analyzing' ? 'Analyzing locally…' : state.phase === 'sharing' ? 'Watching locally. Done pauses analysis and keeps session access.' : state.phase === 'reconnect' ? 'Session approval is remembered. Choose an OS source to reconnect.' : state.phase === 'result' ? 'Local answer · session screen access stays available.' : 'Session screen access is ready for another question.'}</p>}
      <label className="local-screen-question"><span>Question for the local model</span><textarea rows={2} disabled={busy} value={state.question} maxLength={1000} onChange={event => store.setQuestion(event.target.value.replace(/\n/g, ' '))} aria-label="Local screen question" /></label>
      {!pending && state.answer && <section className="local-screen-answer" aria-label="Local answer"><p className="local-screen-answer-label">Answer<span className="task-card-badge">On this device</span></p><p className="local-screen-answer-text">{state.answer}</p></section>}
      {!state.ready && <div className="local-screen-setup">
        <button className="primary" disabled={state.loading} onClick={() => { void store.loadModel() }}>{state.loading ? `Setting up local model · ${state.progress}%` : 'Set up local model'}</button>
        <p className="task-card-meta">Requires desktop Chrome with image-capable Gemini Nano. Chrome manages the initial model download.{state.error && <> <a href="https://firebase.google.com/docs/ai-logic/hybrid/web/get-started" target="_blank" rel="noreferrer">Setup instructions</a></>}</p>
      </div>}
      {pending ? <div className="task-card-actions"><button className="primary" disabled={!state.ready || state.loading} onClick={() => { void store.approve(pending.id) }}>Allow screen access for this session</button><button className="quiet" onClick={() => store.finish()}>Cancel</button></div> : <>
        {state.sourceReady ? <div className="task-card-actions"><button className="primary" disabled={!state.ready || busy} onClick={() => { void store.run('snapshot') }}>Analyze screen</button><button disabled={!state.ready || busy} onClick={() => { void store.run('stream') }}>Watch screen</button></div>
          : <div className="task-card-actions"><button className="primary" disabled={!state.ready || busy} onClick={() => { void store.chooseSource() }}>Choose screen source</button></div>}
        <label className="screen-read-aloud"><input type="checkbox" checked={state.readAloud} onChange={event => store.setReadAloud(event.target.checked)} /> Read answers aloud with this device’s voice</label>
        {state.speechNote && <p className="task-card-meta">{state.speechNote}</p>}
      </>}
      {state.error && <p className="orbit-error" role="alert">{state.error}</p>}
    </div>
    <footer className="local-screen-footer">
      <p className="task-card-meta">Gemini Nano · Firebase AI Logic · on-device only{!pending && <>. Local models can miss small text. Analysis cannot execute actions. Screen sharing stays visible until stopped.</>}</p>
      {!pending && <div className="task-card-actions"><button onClick={() => store.finish()}>Done · keep screen access</button><button className="destructive" onClick={() => store.stop()}>Stop screen access</button></div>}
    </footer>
  </aside>
}
