// Development harness for scripts/check-card-layout-browser.mjs: the real stage, orb and cards without sign-in.
// Query: ?cards=N&attention=2,5&drag=1 (drag=1 drags the oldest card's header 200 px toward the center and 60 px down). It writes measured boxes to document.documentElement.dataset.result.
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
      const slots = [...document.querySelectorAll('.task-card-slot')].filter(el => !(el as HTMLElement).hidden).map(el => ({ title: el.querySelector('h2')?.textContent ?? '', z: Number((el as HTMLElement).style.zIndex), rect: box(el) }))
      const orb = box(document.querySelector('.orbit-orb-anchor')!)
      const result: Record<string, unknown> = { stage: { w: element.clientWidth, h: element.clientHeight }, orb, slots, count: store.snapshot().length, scrollW: document.documentElement.scrollWidth, viewW: innerWidth }
      const first = document.querySelector<HTMLElement>(`[data-slot-for="${CSS.escape(store.snapshot()[0]?.id ?? '')}"]`)
      if (params.has('drag') && first) {
        const handle = first.querySelector('header h2')!, start = handle.getBoundingClientRect(), before = box(first)
        const dx = before.x + before.w / 2 < element.clientWidth / 2 ? 200 : -200, dy = 60
        const fire = (type: string, x: number, y: number) => handle.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, pointerId: 7, isPrimary: true, button: 0, buttons: type === 'pointerup' ? 0 : 1, clientX: x, clientY: y }))
        fire('pointerdown', start.left + 4, start.top + 4)
        for (let n = 1; n <= 5; n++) fire('pointermove', start.left + 4 + dx * n / 5, start.top + 4 + dy * n / 5)
        fire('pointerup', start.left + 4 + dx, start.top + 4 + dy)
        setTimeout(() => {
          const moved = store.layoutState().placements.find(p => p.id === store.snapshot()[0].id)
          result.drag = { before, after: box(first), expected: { x: before.x + dx, y: before.y + dy }, moved: moved?.moved, top: moved?.z === Math.max(...store.layoutState().placements.map(p => p.z)) }
          document.documentElement.dataset.result = JSON.stringify(result)
        }, 300)
      } else document.documentElement.dataset.result = JSON.stringify(result)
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
