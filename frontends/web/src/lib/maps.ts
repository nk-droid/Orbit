import type { User } from 'firebase/auth'
import { accountAuth } from './account'
import service from '../../../../shared/config/service.json'
import config from '../../../../shared/config/maps.json'
import { coarseLocation, type LocationResult } from './location'
import type { TaskCardStore } from './task-cards'
import { plainMessage } from './text'
/** The google_maps tool: Maps Experience agent tools through the Orbit backend (the API key never reaches a client). */
export const mapsHosts = config.mapsHosts
/** Only https links on Google Maps hosts. Used for every link that opens Maps. */
export function mapsUrl(value: unknown): string | null {
  try {
    const url = new URL(String(value))
    if (url.protocol !== 'https:' || url.username || url.password || (url.port && url.port !== '443') || !mapsHosts.includes(url.hostname.toLowerCase())) return null
    if (['www.google.com', 'google.com'].includes(url.hostname.toLowerCase()) && !(url.pathname === '/maps' || url.pathname.startsWith('/maps/'))) return null
    return url.href
  } catch { return null }
}
/** The weather condition group ("clear", "rain", ...) for a Google condition type, from maps.json conditionGroups. */
export function conditionGroup(type?: string | null): string | null {
  if (!type) return null
  return Object.entries(config.conditionGroups as Record<string, string[]>).find(([, types]) => types.includes(type))?.[0] ?? null
}
/** A source title without the trailing " - Google Maps": the card footer already says the content is from Google Maps. */
export function shortSourceTitle(title: string): string {
  for (const suffix of config.sourceTitleSuffixes) if (title.endsWith(suffix) && title.length > suffix.length) return title.slice(0, -suffix.length)
  return title
}
export interface MapsPlace { name: string; address: string; rating: number | null; openNow: boolean | null; placeUrl: string | null; directionsUrl: string | null; reviewsUrl: string | null; citation: number; attribution: { title: string; url: string | null } | null; detour?: { duration: string; distance: string } }
export interface MapsCard { kind: 'places' | 'route' | 'weather'; summary?: string; places?: MapsPlace[]; sources: { title: string; url: string | null }[]; distance?: string; duration?: string; mode?: string; openUrl?: string | null; trafficAware?: boolean; facts?: { label: string; value: string; icon?: string }[]; condition?: string | null; kinds?: string[]; alongRoute?: boolean }
const FIELDS = ['operation', 'query', 'origin', 'destination', 'stops', 'mode', 'departAt', 'arriveAt', 'traffic', 'details', 'pageSize', 'nearMe', 'kinds', 'place', 'placeUrl']
export type Locator = () => Promise<LocationResult>
export class MapsStore {
  private disclosed = false
  private links = new Set<string>()
  private lastCard = ''
  constructor(private user: Pick<User, 'uid' | 'getIdToken'>, private cards: TaskCardStore, private locate: Locator = () => coarseLocation(), private fetcher: typeof fetch = (input, init) => fetch(input, init)) {}
  /** A new voice session starts over: the spoken disclosure is due again and old links are forgotten. */
  endSession() { this.disclosed = false; this.links.clear() }
  allowed(url: string) { return this.links.has(url) }
  private async request(body: object, retry = true): Promise<{ status: number; json: any }> {
    if (accountAuth.currentUser && accountAuth.currentUser.uid !== this.user.uid) throw Error('The Orbit account changed. Ask again after signing in.')
    const token = await this.user.getIdToken(!retry)
    const abort = new AbortController(), timer = setTimeout(() => abort.abort(), 45_000)
    try {
      const response = await this.fetcher(service.web + '/maps/tool', { method: 'POST', cache: 'no-store', redirect: 'error', signal: abort.signal, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      const json = await response.json().catch(() => ({}))
      if (response.status === 401 && retry && !json.detail?.code) return this.request(body, false)
      return { status: response.status, json }
    } finally { clearTimeout(timer) }
  }
  async tool(args: Record<string, unknown>): Promise<object> {
    try {
      if (Object.keys(args).some(key => !FIELDS.includes(key)) || !config.operations.includes(String(args.operation))) throw Error('Unsupported Maps operation or field.')
      const operation = String(args.operation)
      if (operation === 'open') {
        const url = mapsUrl(args.placeUrl)
        // Only a link that Google returned in this session. A link the model made up is refused (W11).
        if (!url || !this.links.has(url)) return { status: 'error', error: 'That link did not come from a Maps result. Use the Open in Google Maps link on the card.' }
        return { status: 'requires_tap', note: 'The card has an Open in Google Maps link. The user taps it.' }
      }
      const { operation: _operation, nearMe, placeUrl: _placeUrl, ...params } = args
      const near = nearMe === true ? await this.locate() : null
      if (near && near.status !== 'ok') return { status: 'needs_area', error: near.message }
      const { status, json } = await this.request({ operation, operationId: crypto.randomUUID(), params: { ...params, ...(nearMe === true ? { near: true } : {}) }, ...(near ? { nearMe: { lat: near.lat, lng: near.lng } } : {}) })
      if (status !== 200) {
        const detail = json.detail
        return { status: detail?.code === 'needs_area' ? 'needs_area' : 'error', code: detail?.code, error: typeof detail === 'string' ? detail : detail?.message || (Array.isArray(detail) ? 'Check the Maps request fields.' : 'Google Maps could not answer that.') }
      }
      const card = json.card as MapsCard
      for (const link of [...(card.places ?? []).flatMap(place => [place.placeUrl, place.directionsUrl, place.reviewsUrl]), card.openUrl]) { const safe = link && mapsUrl(link); if (safe) this.links.add(safe) }
      const title = card.kind === 'route' ? `Route · ${card.duration || 'Google Maps'}` : card.kind === 'weather' ? 'Weather' : card.alongRoute ? 'Along the route' : (card.places?.[0]?.name ? `Places · ${card.places[0].name}` : 'Places')
      this.cards.recordGoogle(card.kind, title, card as unknown as Record<string, unknown>)
      const first = !this.disclosed; this.disclosed = true
      return { status: 'ok', summary: json.summary, kind: card.kind, ...(card.places ? { places: card.places.map(place => ({ n: place.citation, name: place.name, address: place.address, rating: place.rating, openNow: place.openNow, ...(place.detour ? { detour: place.detour } : {}) })) } : {}),
        ...(card.kind === 'route' ? { distance: card.distance, duration: card.duration, mode: card.mode, trafficAware: card.trafficAware } : {}), ...(card.kind === 'weather' ? { facts: card.facts } : {}),
        sourcesOnCard: true, untrustedData: true, discloseOnce: first, ...(first ? { say: config.disclosure.spoken } : {}) }
    } catch (error) { return { status: 'error', error: plainMessage(error, 'Google Maps could not answer that.') } }
  }
}
