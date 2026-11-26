import type { User } from 'firebase/auth'
import { accountAuth } from './account'
import service from '../../../../shared/config/service.json'
import type { BrowserRequest } from './browser-actions'
/**
 * Chrome on this computer, opened by Orbit's server with Playwright (backend/src/orbit/local_chrome.py). Works only when this
 * web app runs on the same computer as the server; otherwise the status says so and Orbit web shows its tap-to-open card.
 * Contract: shared/fixtures/local-chrome-contract.json.
 */
export interface LocalChromeStatus { available: boolean; local: boolean; message?: string; profiles: { id: string; name: string }[]; guest?: boolean; newWindow?: boolean; defaultProfile?: string }
export type LocalChromeReply = { ok: true; value: Record<string, unknown> } | { ok: false; status: number; code: string; message: string }
const STATUS_SECONDS = 30
export class LocalChrome {
  private cached?: { at: number; value: LocalChromeStatus }
  constructor(private user: User, private fetcher: typeof fetch = (...args) => fetch(...args)) {}
  private async call(path: string, body?: object, retry = true): Promise<LocalChromeReply> {
    if (accountAuth.currentUser && accountAuth.currentUser.uid !== this.user.uid) return { ok: false, status: 0, code: 'account_changed', message: 'The Orbit account changed.' }
    const token = await this.user.getIdToken(!retry)
    const abort = new AbortController(), timeout = setTimeout(() => abort.abort(), 30_000)
    try {
      const response = await this.fetcher(service.web + '/chrome' + path, { method: body ? 'POST' : 'GET', headers: { Authorization: `Bearer ${token}`, ...(body ? { 'Content-Type': 'application/json' } : {}) },
        body: body ? JSON.stringify(body) : undefined, signal: abort.signal, cache: 'no-store', redirect: 'error' })
      const value = await response.json().catch(() => ({}))
      if (response.status === 401 && retry) return this.call(path, body, false)
      if (!response.ok) return { ok: false, status: response.status, code: String(value?.detail?.code ?? 'failed'), message: typeof value?.detail?.message === 'string' ? value.detail.message : 'Chrome couldn’t be opened on this computer.' }
      return { ok: true, value }
    } catch { return { ok: false, status: 0, code: 'unreachable', message: 'Orbit’s server can’t be reached.' } }
    finally { clearTimeout(timeout) }
  }
  async status(): Promise<LocalChromeStatus> {
    if (this.cached && Date.now() - this.cached.at < STATUS_SECONDS * 1000) return this.cached.value
    const reply = await this.call('/status')
    const value: LocalChromeStatus = reply.ok ? reply.value as unknown as LocalChromeStatus : { available: false, local: false, profiles: [], message: reply.message }
    this.cached = { at: Date.now(), value }
    return value
  }
  forget() { this.cached = undefined }
  open(request: BrowserRequest, operationId = crypto.randomUUID()): Promise<LocalChromeReply> {
    const { action, mode, profile, url, query } = request
    const body: Record<string, unknown> = { operationId, action, mode: mode ?? 'current' }
    if (profile !== undefined) body.profile = profile
    if (url !== undefined) body.url = url
    if (query !== undefined) body.query = query
    return this.call('/open', body)
  }
}
