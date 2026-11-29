import type { CSSProperties } from 'react'
import theme from '../../../../shared/design/glass.json'

/** One revolution of the working comet, in seconds, and where its head starts (degrees clockwise from 3 o'clock). */
export const WORK_PERIOD = 1.6
const HEAD = 52
/** The comet's tail: three overlapping dashes ending at the head, longest and faintest first. */
const COMET: [number, number][] = [[64, .22], [36, .45], [14, .9]]
/** When the comet's head passes bar `index`, so the bright sweep follows it (bars start at 12 o'clock, clockwise). */
function scanDelay(index: number) {
  const angle = -90 + index * 360 / theme.orb.bars
  const reach = ((((angle - HEAD) % 360) + 360) % 360) / 360 * WORK_PERIOD
  return -(WORK_PERIOD - reach)
}
/** The old Orbit mark, driven by the current Firebase session state. */
export default function OrbitOrb({ phase, small = false, onClick, label }: { phase: string; small?: boolean; onClick?: () => void; label?: string }) {
  const geometry = <>
    <span className="orb-halo" />
    <svg viewBox="0 0 200 200" aria-hidden="true">
      <circle className="orb-ticks" cx="100" cy="100" r={theme.orb.outerRadius} pathLength="360" strokeDasharray=".6 2.4" />
      <circle className="orb-ring" cx="100" cy="100" r={theme.orb.ringRadius} />
      <circle className="orb-arc orb-arc-a" cx="100" cy="100" r={theme.orb.arcRadii[0]} pathLength="360" strokeDasharray="64 40 18 238" />
      <circle className="orb-arc orb-arc-b" cx="100" cy="100" r={theme.orb.arcRadii[1]} pathLength="360" strokeDasharray="26 94 130 110" />
      <circle className="orb-dots" cx="100" cy="100" r={theme.orb.dotsRadius} pathLength="360" strokeDasharray=".5 5.5" />
      {/* Working: a comet circles the ring and a bright sweep follows it through the bars (shown only while Orbit works). */}
      <g className="orb-comet">{COMET.map(([length, opacity]) => <circle key={length} cx="100" cy="100" r={theme.orb.ringRadius} pathLength="360" strokeDasharray={`${length} ${360 - length}`} strokeDashoffset={-(HEAD - length)} style={{ opacity }} />)}
        <circle className="orb-comet-head" cx={100 + theme.orb.ringRadius * Math.cos(HEAD * Math.PI / 180)} cy={100 + theme.orb.ringRadius * Math.sin(HEAD * Math.PI / 180)} r="2.2" /></g>
      <g className="orb-bars">{Array.from({ length: theme.orb.bars }, (_, index) => <g key={index} transform={`rotate(${index * 360 / theme.orb.bars} 100 100)`}>
        <rect className="orb-bar" x="99.2" y="42" width="1.6" height="13" rx=".8" style={{ animationDuration: `${.45 + (index * 7 % 11) / 16}s`, animationDelay: `${-(index * 11 % 17) / 14}s`, '--scan-delay': `${scanDelay(index)}s` } as CSSProperties} />
      </g>)}</g>
    </svg><span className="orb-center" />
  </>
  return onClick ? <button className={`orbit-orb${small ? ' orb-small' : ''}`} data-phase={phase} onClick={onClick} aria-label={label} title={label}>{geometry}</button>
    : <div className={`orbit-orb${small ? ' orb-small' : ''}`} data-phase={phase} aria-hidden="true">{geometry}</div>
}
/** The Orbit logo, the same drawing as public/favicon.svg (scripts/check-logo.py compares every copy). */
export function OrbitLogo() { return <svg viewBox="0 0 32 32" fill="none" aria-hidden="true"><circle cx="16" cy="16" r="4.5" fill="var(--glass-accent)" /><ellipse cx="16" cy="16" rx="13" ry="6" transform="rotate(-28 16 16)" stroke="var(--glass-accent)" strokeWidth="1.4" /><circle cx="27.5" cy="9.9" r="2" fill="var(--warm)" /></svg> }
