import type { ReactNode } from 'react'
/** The glass-card shell shared by Settings, Conversation and About Google: eyebrow, title, hairline, scrolling body, close button. */
export function OrbitPanel({ title, label, eyebrow = 'Orbit', closeLabel = 'Done', onClose, className = '', children }: {
  title: string; label?: string; eyebrow?: string; closeLabel?: string; onClose: () => void; className?: string; children: ReactNode
}) {
  return <aside className={`orbit-panel ${className}`.trim()} role="dialog" aria-label={label ?? title} data-voice-scope="panel">
    <header><div><p className="orbit-panel-eyebrow">{eyebrow}</p><h2>{title}</h2></div><button type="button" onClick={onClose}>{closeLabel}</button></header>
    <div className="orbit-panel-body">{children}</div>
  </aside>
}
/** A small mono label above an inset group holding the section's rows. */
export function PanelSection({ title, children }: { title: string; children: ReactNode }) {
  return <section className="orbit-panel-section"><h3>{title}</h3><div className="orbit-panel-inset">{children}</div></section>
}
/** A read-only row: label on the left, value right-aligned and muted. */
export function PanelRow({ label, value }: { label: string; value: string }) {
  return <div className="orbit-panel-row"><span>{label}</span><span>{value}</span></div>
}
/** A settings switch: label on the left, accent capsule switch on the right. */
export function PanelSwitch({ checked, onChange, voice, children }: { checked: boolean; onChange: (checked: boolean) => void; /** The settings.json id this switch stands for, so a spoken alias finds it. */ voice?: string; children: ReactNode }) {
  return <label className="orbit-switch-row"><span>{children}</span><input type="checkbox" role="switch" data-voice-setting={voice} className="orbit-switch" checked={checked} onChange={event => onChange(event.target.checked)} /></label>
}
