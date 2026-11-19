import type { User } from 'firebase/auth'
import service from '../../../../shared/config/service.json'
/** This installation's identity with the Orbit backend (spec: cross-device-task-continuation §4). */
const installationKey = 'orbit:installation:v1'
const credentialKey = (uid: string) => `orbit:device:v1:${uid}`
export type Fetcher = (input: string, init?: RequestInit) => Promise<Response>
export function defaultDeviceName(agent = typeof navigator === 'undefined' ? '' : navigator.userAgent): string {
  const browser = /Edg\//.test(agent) ? 'Edge' : /Firefox\//.test(agent) ? 'Firefox' : /Chrome\//.test(agent) ? 'Chrome' : /Safari\//.test(agent) ? 'Safari' : 'Browser'
  const system = /Android/.test(agent) ? 'Android' : /iPhone|iPad/.test(agent) ? 'iOS' : /Mac OS X|Macintosh/.test(agent) ? 'Mac' : /Windows/.test(agent) ? 'Windows' : /Linux/.test(agent) ? 'Linux' : ''
  return (system ? `${browser} on ${system}` : browser).slice(0, 60)
}
/** The random installation ID. It is not secret. */
export function installationId(storage: Storage = localStorage): string {
  let value = storage.getItem(installationKey)
  if (!value) { value = crypto.randomUUID(); storage.setItem(installationKey, value) }
  return value
}
export class DeviceIdentity {
  constructor(private user: Pick<User, 'uid' | 'getIdToken'>, private fetcher: Fetcher = (input, init) => fetch(input, init), private storage: Storage = localStorage, private name = defaultDeviceName()) {}
  stored(): string | null { return this.storage.getItem(credentialKey(this.user.uid)) }
  deviceId(): string | null { return this.stored()?.split('.')[0] ?? null }
  /** The credential for requests, registering this installation first when there is none. */
  async ensure(): Promise<string> { return this.stored() ?? this.register() }
  /** Registers or re-registers; the server keeps the device ID and rotates the secret. */
  async register(): Promise<string> {
    const run = async () => {
      const token = await this.user.getIdToken()
      const response = await this.fetcher(service.web + '/devices/register', { method: 'POST', cache: 'no-store',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ installationId: installationId(this.storage), platform: 'web', displayName: this.name }) })
      const result = await response.json().catch(() => ({}))
      if (!response.ok || typeof result.credential !== 'string') throw Object.assign(new Error('Could not register this device.'), { status: response.status })
      this.storage.setItem(credentialKey(this.user.uid), result.credential)
      return result.credential as string
    }
    // Two tabs registering together would rotate each other's secret, so only one registers at a time.
    if (typeof navigator !== 'undefined' && navigator.locks) return navigator.locks.request(`orbit-device-register:${this.user.uid}`, async () => run())
    return run()
  }
  /** Sign-out: revoke this device on the server (best effort), then forget the credential. */
  async revokeCurrent(): Promise<void> {
    const credential = this.stored()
    if (credential) {
      const abort = new AbortController(), timer = setTimeout(() => abort.abort(), 4000)
      try {
        const token = await this.user.getIdToken()
        await this.fetcher(service.web + '/devices/current/revoke', { method: 'POST', cache: 'no-store', signal: abort.signal, headers: { Authorization: `Bearer ${token}`, 'X-Orbit-Device': credential } })
      } catch { /* The credential is forgotten either way; the server removes it on the next sign-in. */ } finally { clearTimeout(timer) }
    }
    this.forget()
  }
  forget() { this.storage.removeItem(credentialKey(this.user.uid)) }
}
export function forgetDevice(uid: string, storage: Storage = localStorage) { storage.removeItem(credentialKey(uid)) }
