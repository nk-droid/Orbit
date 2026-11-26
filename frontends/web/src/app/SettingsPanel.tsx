import { MemorySettings } from './MemorySettings'
import { OrbitPanel, PanelRow, PanelSection, PanelSwitch } from './OrbitPanel'
import type { MemoryStore } from '../lib/memory'
import { useEffect, useState } from 'react'
import maps from '../../../../shared/config/maps.json'
import { cloudFallbackAllowed, hybridSettings, setCloudFallback } from '../lib/hybrid-task'
/** Settings you change once. Actions and places stay in the account menu. */
export function SettingsPanel(props: {
  email: string; onClose: () => void; onSetUp: () => void
  interruptions: boolean; onInterruptions: (allowed: boolean) => void
  onEnableAlerts: () => Promise<unknown>; pending: number
  screenOn: boolean
  connections?: { label: string; open: () => void }[]
  memory?: MemoryStore; memoryFilter?: '' | 'learned' | 'suggested'
}) {
  const permission = () => typeof Notification === 'undefined' ? 'in-app only' : Notification.permission
  const [alerts, setAlerts] = useState(permission)
  const [fallback, setFallback] = useState(cloudFallbackAllowed)
  // A setting changed by voice or typing (orbit_settings) while this panel is open.
  useEffect(() => { const sync = () => { setFallback(cloudFallbackAllowed()); setAlerts(permission()) }; window.addEventListener('orbit:settings', sync); return () => window.removeEventListener('orbit:settings', sync) }, [])
  return <OrbitPanel title="Settings" label="Settings" className="settings-panel" onClose={props.onClose}>
    <PanelSection title="Account"><PanelRow label="Signed in as" value={props.email} />
      <div className="task-card-actions"><button onClick={props.onSetUp}>Set up Orbit again</button></div>
      <p className="task-card-meta">Walks through apps, notifications, voice, Chrome, screen and location again.</p></PanelSection>
    {props.connections && <PanelSection title="Connections"><div className="settings-connections">
      {props.connections.map(item => <button key={item.label} onClick={() => { props.onClose(); item.open() }}>{item.label}</button>)}</div></PanelSection>}
    {props.memory && <PanelSection title="Memory"><MemorySettings store={props.memory} initialFilter={props.memoryFilter} /></PanelSection>}
    <PanelSection title="Voice">
      <PanelSwitch voice="voice_interruptions" checked={props.interruptions} onChange={props.onInterruptions}>Allow voice interruptions</PanelSwitch>
      <p className="task-card-meta">{props.interruptions ? 'You can speak over Orbit. Headphones help prevent echo.' : 'Orbit finishes speaking before it listens again.'}</p></PanelSection>
    <PanelSection title="Notifications and sync">
      <PanelRow label="Browser notifications" value={alerts === 'granted' ? 'on' : alerts === 'denied' ? 'blocked in browser settings' : alerts === 'in-app only' ? 'not supported here' : 'off'} />
      <div className="task-card-actions">
        {alerts === 'default' && <button onClick={() => { void props.onEnableAlerts().finally(() => setAlerts(permission())) }}>Enable notifications</button>}
      </div></PanelSection>
    <PanelSection title="Privacy">
      <PanelSwitch voice="hybrid_cloud_fallback" checked={fallback} onChange={allowed => { setCloudFallback(allowed); setFallback(allowed) }}>{hybridSettings.settingLabel}</PanelSwitch>
      <p className="task-card-meta">{hybridSettings.settingHelp} {fallback ? 'Each result says whether it ran on this device or in the cloud.' : 'Off: on this device, these features run only when its own model can, and otherwise don’t run.'}</p></PanelSection>
    <PanelSection title="Screen"><PanelRow label="Screen access" value={props.screenOn ? 'on for this session' : 'off'} />
    </PanelSection>
    <PanelSection title="Google content"><p className="task-card-meta">{maps.disclosure.about}</p></PanelSection>
  </OrbitPanel>
}
