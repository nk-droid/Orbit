import { useEffect, useRef, useState, type CSSProperties } from 'react'
import theme from '../../../../shared/design/glass.json'
import { HEAD, OrbMotion } from '../lib/orb-motion'

/** The comet's tail: three overlapping dashes ending at the head, longest and faintest first. */
const COMET: [number, number][] = [[64, .22], [36, .45], [14, .9]]
const bars = Array.from({ length: theme.orb.bars }, (_, index) => index)
/** A bar grows outward from its inner end (y 55). */
const barRect = (length: number) => ({ y: (55 - 13 * length).toFixed(2), height: (13 * length).toFixed(2) })
/** Writes one frame into the orb's own nodes, without React. */
function draw(root: HTMLElement, motion: OrbMotion, small: boolean) {
  const find = <T extends Element>(selector: string) => root.querySelector<T>(selector)!
  root.style.setProperty('--energy', motion.color); root.style.setProperty('--halo', `${(18 + 8 * motion.cometOpacity).toFixed(2)}%`)
  find<SVGElement>('.orb-arc-a').style.transform = `rotate(${motion.outer.toFixed(2)}deg)`; find<SVGElement>('.orb-arc-b').style.transform = `rotate(${motion.inner.toFixed(2)}deg)`
  find<SVGElement>('.orb-ring').style.opacity = motion.ring.toFixed(3)
  const comet = find<SVGElement>('.orb-comet'); comet.style.opacity = motion.cometOpacity.toFixed(3); comet.style.transform = `rotate(${motion.comet.toFixed(2)}deg)`
  const center = find<HTMLElement>('.orb-center'); center.style.transform = `scale(${motion.pulse.toFixed(4)})`; center.style.opacity = motion.core.toFixed(3)
  if (!small) root.querySelectorAll('.orb-bar').forEach((bar, index) => { const [length, opacity] = motion.bar(index), box = barRect(length); bar.setAttribute('y', box.y); bar.setAttribute('height', box.height); bar.setAttribute('opacity', opacity.toFixed(3)) })
}
/** The Orbit mark, driven by the current Firebase session state. Its motion is lib/orb-motion.ts, the same on every client. */
export default function OrbitOrb({ phase, small = false, onClick, label }: { phase: string; small?: boolean; onClick?: () => void; label?: string }) {
  const root = useRef<HTMLElement | null>(null), now = useRef(phase), redraw = useRef<(() => void) | null>(null)
  const [motion] = useState(() => new OrbMotion(phase))
  // The first frame, as rendered. These never change, so React leaves the nodes alone while frames are written into them.
  const [first] = useState(() => ({ color: motion.color, ring: motion.ring, comet: motion.cometOpacity, core: motion.core, bars: bars.map(index => motion.bar(index)) }))
  useEffect(() => { now.current = phase; redraw.current?.() }, [phase])
  useEffect(() => {
    if (typeof requestAnimationFrame !== 'function') return
    const still = window.matchMedia?.('(prefers-reduced-motion: reduce)'); let frame = 0, last = 0
    const paint = (time: number) => { if (last) motion.step(now.current, (time - last) / 1000); last = time; if (root.current) draw(root.current, motion, small); frame = requestAnimationFrame(paint) }
    const start = () => {
      cancelAnimationFrame(frame); last = 0
      redraw.current = still?.matches ? () => { motion.settle(now.current); if (root.current) draw(root.current, motion, small) } : null
      if (redraw.current) redraw.current(); else frame = requestAnimationFrame(paint)
    }
    start(); still?.addEventListener?.('change', start)
    return () => { cancelAnimationFrame(frame); redraw.current = null; still?.removeEventListener?.('change', start) }
  }, [motion, small])
  const geometry = <>
    <span className="orb-halo" />
    <svg viewBox="0 0 200 200" aria-hidden="true">
      <circle className="orb-ticks" cx="100" cy="100" r={theme.orb.outerRadius} pathLength="360" strokeDasharray=".6 2.4" />
      <circle className="orb-ring" cx="100" cy="100" r={theme.orb.ringRadius} style={{ opacity: first.ring }} />
      <circle className="orb-arc orb-arc-a" cx="100" cy="100" r={theme.orb.arcRadii[0]} pathLength="360" strokeDasharray="64 40 18 238" />
      <circle className="orb-arc orb-arc-b" cx="100" cy="100" r={theme.orb.arcRadii[1]} pathLength="360" strokeDasharray="26 94 130 110" />
      <circle className="orb-dots" cx="100" cy="100" r={theme.orb.dotsRadius} pathLength="360" strokeDasharray=".5 5.5" />
      {/* Working: a comet circles the ring and a bright sweep follows it through the bars. It fades in and out with the state. */}
      <g className="orb-comet" style={{ opacity: first.comet }}>{COMET.map(([length, opacity]) => <circle key={length} cx="100" cy="100" r={theme.orb.ringRadius} pathLength="360" strokeDasharray={`${length} ${360 - length}`} strokeDashoffset={-(HEAD - length)} style={{ opacity }} />)}
        <circle className="orb-comet-head" cx={100 + theme.orb.ringRadius * Math.cos(HEAD * Math.PI / 180)} cy={100 + theme.orb.ringRadius * Math.sin(HEAD * Math.PI / 180)} r="2.2" /></g>
      <g className="orb-bars">{bars.map(index => <g key={index} transform={`rotate(${index * 360 / theme.orb.bars} 100 100)`}>
        <rect className="orb-bar" x="99.2" width="1.6" rx=".8" {...barRect(first.bars[index][0])} opacity={first.bars[index][1]} />
      </g>)}</g>
    </svg><span className="orb-center" style={{ opacity: first.core }} />
  </>
  const style = { '--energy': first.color } as CSSProperties
  return onClick ? <button ref={node => { root.current = node }} style={style} className={`orbit-orb${small ? ' orb-small' : ''}`} data-phase={phase} onClick={onClick} aria-label={label} title={label}>{geometry}</button>
    : <div ref={node => { root.current = node }} style={style} className={`orbit-orb${small ? ' orb-small' : ''}`} data-phase={phase} aria-hidden="true">{geometry}</div>
}
/** The Orbit logo, the same drawing as public/favicon.svg (scripts/check-logo.py compares every copy). */
export function OrbitLogo() { return <svg viewBox="0 0 32 32" fill="none" aria-hidden="true"><circle cx="16" cy="16" r="4.5" fill="var(--glass-accent)" /><ellipse cx="16" cy="16" rx="13" ry="6" transform="rotate(-28 16 16)" stroke="var(--glass-accent)" strokeWidth="1.4" /><circle cx="27.5" cy="9.9" r="2" fill="var(--warm)" /></svg> }
