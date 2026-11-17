import type { ReactNode } from 'react'
import OrbitOrb from '../components/OrbitOrb'

export default function WelcomePresence({phase = 'idle', caption, onOrbit, label = 'Read prompt aloud', children}: {
  phase?: string; caption?: string; onOrbit?: () => void; label?: string; children?: ReactNode
}) {
  return <aside className="welcome-presence" aria-label="Orbit">
    <OrbitOrb phase={phase} onClick={onOrbit} label={label} />
    <div className="welcome-identity"><h2>Orbit</h2>{caption && <p>{caption}</p>}</div>
    <div className="welcome-assistant-controls">{children}</div>
  </aside>
}
