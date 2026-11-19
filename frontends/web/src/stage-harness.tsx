// Development harness for scripts/check-card-layout-browser.mjs: the real stage, orb and cards without sign-in.
// Query: ?cards=N&attention=2,5 . It writes measured boxes to document.documentElement.dataset.result.
import { useEffect, useMemo, useRef, useSyncExternalStore } from 'react'
import { createRoot } from 'react-dom/client'
import TaskCards from './app/TaskCards'
import OrbitOrb from './components/OrbitOrb'
import { TaskCardStore } from './lib/task-cards'
import { glassVariables } from './styles/glass-theme'
import type { ReminderStore } from './lib/reminders'
import './styles/global.css'

const params = new URLSearchParams(location.search)
// Headless Chrome's virtual time doesn't advance CSS transitions, so measurements are taken without them.
const still = document.createElement('style'); still.textContent = '*,*::before,*::after { transition:none !important; animation:none !important; }'; document.head.append(still)
const count = Number(params.get('cards') || 0), attention = new Set((params.get('attention') || '').split(',').filter(Boolean).map(Number))

function Harness() {
  const store = useMemo(() => new TaskCardStore(), [])
  const cards = useSyncExternalStore(store.subscribe, store.snapshot)
  const layout = useSyncExternalStore(store.subscribe, store.layoutState)
  const stage = useRef<HTMLDivElement>(null)
  const reminders = useMemo(() => ({ snapshot: () => ({ items: [], queue: [], online: true, syncing: false }) }) as unknown as ReminderStore, [])
  useEffect(() => {
    const element = stage.current!
    const apply = () => store.setStage(element.clientWidth, element.clientHeight)
    apply(); const observer = new ResizeObserver(apply); observer.observe(element)
    for (let i = 1; i <= count; i++) {
      if (attention.has(i)) store.recordWorkspace({ action: { id: `g${i}`, digest: 'd'.repeat(64), status: 'pending', readOnly: false, account: 'a@example.invalid', title: `Review ${i}` } })
      else store.present({ kind: 'note', title: `Card ${i}`, body: `Body of card ${i}` })
    }
    const timer = setTimeout(() => {
      const box = (el: Element) => { const r = el.getBoundingClientRect(), s = element.getBoundingClientRect(); return { x: Math.round(r.left - s.left), y: Math.round(r.top - s.top), w: Math.round(r.width), h: Math.round(r.height) } }
      const slots = [...document.querySelectorAll('.task-card-slot')].filter(el => !(el as HTMLElement).hidden).map(el => ({ title: el.querySelector('h2')?.textContent ?? '', covered: el.classList.contains('is-covered'), z: Number((el as HTMLElement).style.zIndex), rect: box(el) }))
      const orb = box(document.querySelector('.orbit-orb-anchor')!)
      document.documentElement.dataset.result = JSON.stringify({ stage: { w: element.clientWidth, h: element.clientHeight }, orb, slots, count: store.snapshot().length, scrollW: document.documentElement.scrollWidth, viewW: innerWidth })
    }, 1400)
    return () => { observer.disconnect(); clearTimeout(timer) }
  }, [store])
  return <main className="orbit-stage glass-scene" style={glassVariables}>
    <header className="orbit-topbar" />
    <div className="orbit-content">
      <div className="orbit-workspace is-stage" ref={stage}>
        <div className="orbit-stage-inner" style={{ height: layout.contentHeight, '--orb-x': `${layout.orb.x}px`, '--orb-y': `${layout.orb.y}px`, '--orb-size': `${layout.orb.size}px`, '--zone-w': `${layout.zone.w}px` } as React.CSSProperties}>
          <section className="orbit-presence" aria-label="Orbit assistant">
            <div className="orbit-orb-anchor" data-mode={layout.orb.mode}><OrbitOrb phase="idle" label="Talk to Orbit" onClick={() => {}} /></div>
            <div className="orbit-presence-text" data-mode={layout.orb.mode}><p className="orbit-state">Standby</p><div className="orbit-response"><p className="orbit-hint">Type a thought. Or tap Orbit to talk.</p></div></div>
          </section>
          <TaskCards stage cards={cards.filter(card => !card.minimized)} store={store} reminders={reminders} stopVoice={() => {}} />
        </div>
      </div>
    </div>
    <footer className="orbit-dock" style={{ minHeight: 76 }} />
  </main>
}
createRoot(document.getElementById('root')!).render(<Harness />)
