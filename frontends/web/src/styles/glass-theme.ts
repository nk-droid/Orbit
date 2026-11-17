import type { CSSProperties } from 'react'
import theme from '../../../../shared/design/glass.json'

export const glassVariables = Object.fromEntries([
  ...Object.entries(theme.palette).flatMap(([scheme, colors]) =>
    Object.entries(colors).map(([role, value]) => [`--glass-${scheme}-${role}`, value])),
  ...Object.entries(theme.shape).map(([role, value]) => [`--glass-radius-${role}`, `${value}px`]),
  ...Object.entries(theme.spacing).map(([role, value]) => [`--glass-space-${role}`, `${value}px`]),
]) as CSSProperties
