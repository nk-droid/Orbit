/** Coarse device location for "near me" (spec: google-workspace-and-maps §7.4). Asked for only when the user asks for something nearby, rounded before it leaves this module, and never stored. */
export type LocationResult = { status: 'ok'; lat: number; lng: number } | { status: 'denied' | 'unavailable' | 'timeout'; message: string }
export const roundCoarse = (value: number) => Math.round(value * 100) / 100
let recent: { at: number; lat: number; lng: number } | null = null
export function forgetLocation() { recent = null }
export async function coarseLocation(geolocation: Pick<Geolocation, 'getCurrentPosition'> | undefined = typeof navigator === 'undefined' ? undefined : navigator.geolocation, now = Date.now()): Promise<LocationResult> {
  if (recent && now - recent.at < 300_000) return { status: 'ok', lat: recent.lat, lng: recent.lng }
  if (!geolocation) return { status: 'unavailable', message: 'This browser can’t share a location. Ask the user for a city or area.' }
  return new Promise<LocationResult>(resolve => {
    geolocation.getCurrentPosition(position => {
      const lat = roundCoarse(position.coords.latitude), lng = roundCoarse(position.coords.longitude)
      if (!Number.isFinite(lat) || !Number.isFinite(lng) || Math.abs(lat) > 90 || Math.abs(lng) > 180) { resolve({ status: 'unavailable', message: 'The location was unreadable. Ask the user for a city or area.' }); return }
      recent = { at: now, lat, lng }; resolve({ status: 'ok', lat, lng })
    }, error => resolve(error.code === 1 ? { status: 'denied', message: 'Location access is off. Ask the user for a city or area instead.' } : error.code === 3 ? { status: 'timeout', message: 'Finding the location took too long. Ask the user for a city or area.' } : { status: 'unavailable', message: 'The location is unavailable. Ask the user for a city or area.' }),
    { enableHighAccuracy: false, maximumAge: 300_000, timeout: 10_000 })
  })
}
