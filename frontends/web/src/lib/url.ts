/**
 * The one URL check for every link the web client opens or hands over (device commands, Chrome actions, rich-text links, browser cards).
 * http or https only (scheme in any case), written with `//`, a host, a port from 1 to 65535, at most 2048 characters,
 * and no whitespace, control, bidi or zero-width characters. Never throws.
 */
export const MAX_URL_LENGTH = 2048
const FORBIDDEN = /[\s\u0000-\u001f\u007f-\u009f\\\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]/
/** The normalised address, or null when it is not an acceptable web URL. */
export function webUrl(raw: unknown): string | null {
  try {
    if (typeof raw !== 'string' || !raw || raw.length > MAX_URL_LENGTH || FORBIDDEN.test(raw)) return null
    const authority = /^https?:\/\/([^/?#]*)/i.exec(raw)
    if (!authority || !authority[1]) return null
    const port = /:(\d*)$/.exec(authority[1].replace(/^.*@/, '').replace(/^\[[^\]]*\]/, ''))
    if (port && port[1] !== '' && (Number(port[1]) < 1 || Number(port[1]) > 65535)) return null
    const url = new URL(raw)
    if (!['http:', 'https:'].includes(url.protocol) || !url.hostname || url.username || url.password) return null
    if (url.port !== '' && (Number(url.port) < 1 || Number(url.port) > 65535)) return null
    return url.href
  } catch { return null }
}
/** Adds https:// to a plain dotted host ("example.com", "example.com:8080/a"). Anything else, such as "javascript:1", is left for webUrl to refuse. */
export function withHttps(raw: unknown): unknown {
  return typeof raw === 'string' && /^[^:/?#@]+\.[^:/?#@]+(?::\d+)?$/.test(raw.split(/[/?#]/, 1)[0]) ? `https://${raw}` : raw
}
export const isWebUrl = (raw: unknown) => webUrl(raw) !== null
