import type { CSSProperties } from 'react'
import theme from '../../../../shared/design/glass.json'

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
      <g className="orb-bars">{Array.from({ length: theme.orb.bars }, (_, index) => <g key={index} transform={`rotate(${index * 360 / theme.orb.bars} 100 100)`}>
        <rect className="orb-bar" x="99.2" y="42" width="1.6" height="13" rx=".8" style={{ animationDuration: `${.45 + (index * 7 % 11) / 16}s`, animationDelay: `${-(index * 11 % 17) / 14}s` } as CSSProperties} />
      </g>)}</g>
    </svg><span className="orb-center" />
  </>
  return onClick ? <button className={`orbit-orb${small ? ' orb-small' : ''}`} data-phase={phase} onClick={onClick} aria-label={label} title={label}>{geometry}</button>
    : <div className={`orbit-orb${small ? ' orb-small' : ''}`} data-phase={phase} aria-hidden="true">{geometry}</div>
}
export function OrbitLogo() { return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true"><circle cx="12" cy="12" r="3" /><ellipse cx="12" cy="12" rx="10" ry="4.5" transform="rotate(-30 12 12)" /></svg> }
