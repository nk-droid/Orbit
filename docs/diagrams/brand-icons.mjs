import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'

const directory = new URL('./brand-icons/', import.meta.url)
const manifest = JSON.parse(readFileSync(new URL('manifest.json', directory), 'utf8'))
const assets = new Map(Object.entries(manifest).map(([name, asset]) => {
  const bytes = readFileSync(new URL(asset.file, directory))
  if (createHash('sha256').update(bytes).digest('hex') !== asset.sha256) throw new Error('Brand asset changed: ' + name)
  return [name, { ...asset, uri: 'data:' + asset.mime + ';base64,' + bytes.toString('base64') }]
}))
const num = value => Math.round(value * 100) / 100

export function brandIcon(name, x, y, scale = 1) {
  const asset = assets.get(name)
  if (!asset) return ''
  const side = 24 * scale
  const background = asset.background ? '<rect x="' + num(x) + '" y="' + num(y) + '" width="' + num(side) + '" height="' + num(side) + '" rx="' + num(side / 6) + '" fill="' + asset.background + '"/>' : ''
  const image = (ix, iy, width, height) => '<image x="' + num(ix) + '" y="' + num(iy) + '" width="' + num(width) + '" height="' + num(height) + '" href="' + asset.uri + '" preserveAspectRatio="xMidYMid meet"/>'
  // A source viewport isolates a vendor's standalone mark from its wordmark.
  // The embedded asset bytes, paths, gradients and colors remain intact.
  const content = asset.viewport ? '<svg x="' + num(x) + '" y="' + num(y) + '" width="' + num(side) + '" height="' + num(side) + '" viewBox="' + asset.viewport.join(' ') + '" overflow="hidden">' + image(0, 0, ...asset.dimensions) + '</svg>' : image(x, y, side, side)
  return '<g data-icon="' + name + '" data-brand="' + name + '" data-icon-region="' + [x, y, side, side].join(' ') + '" aria-label="' + asset.title + '">' + background + content + '</g>'
}

export function brandFor(value) {
  const s = String(value).toLowerCase()
  if (/\.py\b|^python\b/.test(s)) return 'python'
  if (/\.(?:ts|tsx)\b|^typescript\b/.test(s)) return 'typescript'
  if (/\.kt\b|^kotlin\b/.test(s)) return 'kotlin'
  if (/\.swift\b|swift charts|^swift\b/.test(s)) return 'swift'
  if (/\bnano\b/.test(s) && /\bapple\b/.test(s)) return ['gemini','apple']
  if (/\bnotion\b/.test(s) && /\bgithub\b/.test(s)) return ['notion','github',...(/\bmaps\b/.test(s)?['maps']:[]),...(/\bgoogle\b|\bworkspace\b/.test(s)?['google']:[])]
  if (/^gmail,\s*chat/.test(s)) return 'google'
  if (/\bfirebase\b/.test(s)) return 'firebase'
  if (/\bsqlite\b/.test(s)) return 'sqlite'
  if (/\bfastapi\b|^backend$/.test(s)) return 'fastapi'
  if (/\blitert\b/.test(s)) return 'litert'
  if (/\bplaywright\b/.test(s)) return 'playwright'
  if (/\bgmail\b/.test(s)) return 'gmail'
  if (/google_maps|mapstools\.googleapis|^maps\//.test(s)) return 'maps'
  if (/\bgithub\b|githubcopilot/.test(s)) return 'github'
  if (/\bslack\b/.test(s)) return 'slack'
  if (/\bnotion\b/.test(s)) return 'notion'
  if (/\bgradle\b/.test(s)) return 'gradle'
  if (/\bchrome\b|open_chrome/.test(s)) return 'chrome'
  if (/\bgemini\b|\bnano\b|^live model$/.test(s)) return 'gemini'
  if (/\bkiro\b/.test(s)) return 'kiro'
  if (/\bapple\b|\bmacos\b/.test(s) && !/\bandroid\b/.test(s)) return 'apple'
  if (/\bandroid\b/.test(s) && !/\bmacos\b/.test(s)) return 'android'
  if (/^web\b|\breact\b|recharts/.test(s)) return 'react'
  if (/\bgoogle\b|google_workspace/.test(s)) return 'google'
  if (/\bmcp\b/.test(s)) return 'mcp'
  if (/^(?:your orbit clients|orbit (?:client|server|web|connection)|client$)/.test(s)) return 'orbit'
  return ''
}
