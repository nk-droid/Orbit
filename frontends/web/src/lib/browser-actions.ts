import type { TaskCardStore } from './task-cards'
import { isBlank, codePointLength } from './text'
import { webUrl } from './url'
import { plainMessage } from './text'
import type { LocalChrome } from './local-chrome'

export interface BrowserRequest { action: 'capabilities' | 'profiles' | 'open' | 'search' | 'new_tab' | 'new_window' | 'navigate'; mode?: 'current' | 'default' | 'profile' | 'guest'; profile?: string; url?: string; query?: string }
export type BrowserPlatform = 'macos' | 'android' | 'other'
export function browserPlatform(): BrowserPlatform {
  return /Android/i.test(navigator.userAgent) ? 'android' : /Macintosh|Mac OS X/i.test(navigator.userAgent) && !/iPhone|iPad/i.test(navigator.userAgent) ? 'macos' : 'other'
}
export function browserRequest(args: Record<string, unknown>): BrowserRequest {
  if (Object.keys(args).some(key => !['action', 'mode', 'profile', 'url', 'query'].includes(key)) || Object.values(args).some(value => typeof value !== 'string')) throw Error('Unsupported Chrome arguments.')
  const request = { ...args } as unknown as BrowserRequest
  if (!['capabilities', 'profiles', 'open', 'search', 'new_tab', 'new_window', 'navigate'].includes(request.action)) throw Error('Choose a supported Chrome action.')
  if (request.action === 'navigate' && (request.url === undefined || isBlank(request.url))) throw Error('navigate needs the address to load.')
  request.mode ??= request.profile === undefined ? 'current' : 'profile'
  if (!['current', 'default', 'profile', 'guest'].includes(request.mode) || (request.mode === 'profile' ? isBlank(request.profile) || codePointLength(request.profile!) > 120 : request.profile !== undefined)) throw Error('Choose a profile name with mode=profile, or current, default, or guest without a profile.')
  if (['capabilities', 'profiles'].includes(request.action)) {
    if (request.url !== undefined || request.query !== undefined || request.mode !== 'current') throw Error('Capability/profile queries take only action.')
  } else if (request.action === 'search') {
    if (request.url !== undefined || isBlank(request.query) || codePointLength(request.query!) > 512) throw Error('Use a search query of 1–512 characters without a URL.')
  } else {
    if (request.query !== undefined) throw Error('Use action=search for a search query.')
    if (request.url !== undefined) {
      const text = request.url
      // A scheme with no host after it ("https:evil.com", "https:/evil.com") is refused rather than guessed at.
      const href = /^https?:/i.test(text) || text.includes('://') ? webUrl(text) : webUrl(`https://${text}`)
      if (!href) throw Error('Use a valid HTTP/HTTPS address.')
      request.url = href
    }
  }
  return request
}
export function browserHandoff(request: BrowserRequest) { return `orbit-browser://chrome?request=${encodeURIComponent(JSON.stringify(request))}` }
export class BrowserActions {
  constructor(private cards: TaskCardStore, private platform = browserPlatform(), private chrome?: LocalChrome) {}
  /**
   * When this web app runs on the same computer as Orbit's server, Chrome opens right away through the server (a new tab in the
   * current window by default, a new window when asked, Orbit's own Chrome profiles). Otherwise the tap-to-open card below.
   */
  async tool(args: Record<string, unknown>): Promise<object> {
    let request: BrowserRequest
    try { request = browserRequest(args) } catch (error) { if (args.action !== 'capabilities') this.cards.cancelBrowser(); return { status: 'error', error: plainMessage(error, 'Invalid Chrome request.') } }
    const local = this.chrome ? await this.chrome.status().catch(() => null) : null
    if (local?.available) {
      const profiles = local.profiles.map(item => item.name)
      if (request.action === 'capabilities') return { status: 'ok', platform: 'web', device: this.platform, localChrome: true, requiresTap: false, profiles, guest: true, newWindow: true, newTab: true, pageAccess: false,
        message: 'Chrome on this computer opens right away: a new tab in the current window unless a new window is asked for. Profiles are Orbit’s own Chrome profiles on this computer; a new name creates one, which the user signs in to once.' }
      if (request.action === 'profiles') return { status: 'ok', profiles, message: 'These are Orbit’s own Chrome profiles on this computer. Asking for another name creates it.' }
      this.cards.cancelBrowser()
      const reply = await this.chrome!.open(request)
      if (reply.ok) return reply.value
      if (reply.status === 422 || reply.status === 409) return { status: 'error', error: reply.message }
      this.chrome!.forget() // fall back to the card below, saying why
      const fallback = this.card(request) as Record<string, unknown>
      return { ...fallback, message: `${reply.message} ${String(fallback.message ?? '')}`.trim() }
    }
    return this.card(request, args)
  }
  private card(request: BrowserRequest, args: Record<string, unknown> = request as unknown as Record<string, unknown>): object {
    if (args.action !== 'capabilities') this.cards.cancelBrowser()
    try {
      if (request.action === 'capabilities') return { status: 'ok', platform: 'web', device: this.platform, requiresTap: true, nativeHandoff: this.platform !== 'other', profiles: this.platform === 'macos' ? 'Available through installed Mac Orbit app; list appears there, not in this web session.' : false, guest: this.platform === 'macos', newWindow: this.platform === 'macos', newTab: true, pageAccess: false }
      if (this.platform === 'android' && (request.mode === 'guest' || request.mode === 'profile' || request.action === 'new_window' || request.action === 'profiles')) return { status: 'unsupported', error: 'Chrome on Android has one profile and no Guest mode or selectable desktop window. Ask to open a normal Chrome tab instead.' }
      if (this.platform === 'other' && (request.mode === 'guest' || request.mode === 'profile' || request.action === 'profiles' || request.action === 'new_window')) return { status: 'unsupported', error: 'Profile, Guest, and window selection from Orbit web require the installed macOS Orbit app on a Mac. This device can open a link in its current browser.' }
      const native = this.platform !== 'other'
      const target = request.mode === 'guest' ? 'Guest' : request.mode === 'profile' ? `Profile: ${request.profile}` : request.mode === 'default' ? 'Normal Chrome profile' : 'Last Orbit Chrome target (normal profile initially)'
      const url = request.action === 'search' ? `https://www.google.com/search?q=${encodeURIComponent(request.query!.trim())}` : request.url ?? 'https://www.google.com/'
      const body = request.action === 'profiles' ? 'Open the installed Mac Orbit app to view local Chrome profile names and IDs. They are not available to this web page.' : `${target}\n${request.action.replaceAll('_', ' ')} · ${url}\n${native ? 'Tap to hand this request to the installed Orbit app on this device. The browser may ask permission to open Orbit.' : 'Tap to open a new tab in this browser.'}`
      this.cards.recordBrowser({ request, href: native ? browserHandoff(request) : undefined, fallback: !['new_window', 'profiles'].includes(request.action) && (request.mode === 'default' || (request.mode === 'current' && this.platform !== 'macos')) ? url : undefined, label: request.action === 'profiles' ? 'View Chrome profiles in Orbit' : 'Open Chrome', body })
      return { status: 'requires_tap', target, message: native ? 'Tap the browser card to open the installed Orbit app. No browser has been opened yet; this web session cannot verify native launch or page loading.' : 'Tap Open in this browser on the card. The selected browser is controlled by the user; Chrome is not guaranteed.' }
    } catch (error) { return { status: 'error', error: plainMessage(error, 'Invalid Chrome request.') } }
  }
}
