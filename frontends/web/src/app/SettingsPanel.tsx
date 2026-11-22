import { MemorySettings } from './MemorySettings'
import type { MemoryStore } from '../lib/memory'
import { useState } from 'react'
import maps from '../../../../shared/config/maps.json'
import { cloudFallbackAllowed, hybridSettings, setCloudFallback } from '../lib/hybrid-task'
/** Settings you change once. Actions and places stay in the account menu. */
export function SettingsPanel(props: {
  email: string; onClose: () => void; onSetUp: () => void
  interruptions: boolean; onInterruptions: (allowed: boolean) => void
  onEnableAlerts: () => Promise<unknown>; pending: number; onSync: () => void
  screenOn: boolean; onStopScreen: () => void
  memory?: MemoryStore; memoryFilter?: '' | 'learned' | 'suggested'
}) {
  const permission = () => typeof Notification === 'undefined' ? 'in-app only' : Notification.permission
  const [alerts, setAlerts] = useState(permission)
  const [fallback, setFallback] = useState(cloudFallbackAllowed)
  return <aside className="conversation-panel settings-panel" role="dialog" aria-label="Settings">
    <header><h2>Settings</h2><button className="icon-button sm" aria-label="Close settings" onClick={props.onClose}>×</button></header>
    <section><h3>Account</h3><p>Signed in as {props.email}</p>
      <button onClick={props.onSetUp}>Set up Orbit again</button>
      <p className="task-card-meta">Walks through apps, notifications, voice, Chrome, screen and location again.</p></section>
    {props.memory && <section><h3>Memory</h3><MemorySettings store={props.memory} initialFilter={props.memoryFilter} /></section>}
    <section><h3>Voice</h3>
      <label><input type="checkbox" checked={props.interruptions} onChange={event => props.onInterruptions(event.target.checked)} /> Allow voice interruptions</label>
      <p className="task-card-meta">{props.interruptions ? 'You can speak over Orbit. Headphones help prevent echo.' : 'Orbit finishes speaking before it listens again.'}</p></section>
    <section><h3>Notifications and sync</h3>
      <p>Browser notifications: {alerts === 'granted' ? 'on' : alerts === 'denied' ? 'blocked in browser settings' : alerts === 'in-app only' ? 'not supported here' : 'off'}</p>
      {alerts === 'default' && <button onClick={() => { void props.onEnableAlerts().finally(() => setAlerts(permission())) }}>Enable notifications</button>}
      <button onClick={props.onSync}>Sync saved changes{props.pending ? ` (${props.pending})` : ''}</button></section>
    <section><h3>Privacy</h3>
      <label><input type="checkbox" checked={fallback} onChange={event => { setCloudFallback(event.target.checked); setFallback(event.target.checked) }} /> {hybridSettings.settingLabel}</label>
      <p className="task-card-meta">{hybridSettings.settingHelp} {fallback ? 'Each result says whether it ran on this device or in the cloud.' : 'Off: on this device, these features run only when its own model can, and otherwise don’t run.'}</p></section>
    <section><h3>Screen</h3><p>Screen access: {props.screenOn ? 'on for this session' : 'off'}</p>
      {props.screenOn && <button className="destructive" onClick={props.onStopScreen}>Stop screen access</button>}</section>
    <section><h3>Google content</h3><p className="task-card-meta">{maps.disclosure.about}</p></section>
  </aside>
}
