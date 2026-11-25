import type { ReactNode } from 'react'
/** A small button menu used by cards ("⋯", "Rewrite", "Delete…"). Items close the menu when chosen. */
export function CardMenu({ label, ariaLabel, items, className = '', disabled = false }: {
  label: ReactNode; ariaLabel?: string; className?: string; disabled?: boolean
  items: { label: string; onClick: () => void; destructive?: boolean; disabled?: boolean }[]
}) {
  return <details className={`card-menu ${className}`.trim()} aria-disabled={disabled || undefined}>
    <summary aria-label={ariaLabel} aria-haspopup="menu" role="button" onClick={event => { if (disabled) event.preventDefault() }}>{label}</summary>
    <div role="menu">{items.map(item => <button key={item.label} role="menuitem" disabled={item.disabled} className={item.destructive ? 'destructive' : undefined}
      onClick={event => { event.currentTarget.closest('details')?.removeAttribute('open'); item.onClick() }}>{item.label}</button>)}</div>
  </details>
}
