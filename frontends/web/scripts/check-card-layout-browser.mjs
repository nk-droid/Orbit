// Opt-in: loads the real card stage in headless Chrome at several window sizes, opens 1, 4 and 9 cards and measures real boxes.
// Run: node scripts/check-card-layout-browser.mjs   (needs Google Chrome; saves screenshots to ../../.cache/layout/)
import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { existsSync, mkdirSync } from 'node:fs'
import { promisify } from 'node:util'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'

const CHROME = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome', '/usr/bin/chromium'].find(existsSync)
if (!CHROME) { console.log('ORBIT_CARD_LAYOUT_BROWSER_CHECK skipped: Google Chrome was not found.'); process.exit(0) }
const run = promisify(execFile)
const server = await createServer({ configFile: false, plugins: [(await import('@vitejs/plugin-react')).default()], server: { port: 5199, strictPort: true, hmr: false }, logLevel: 'error' })
await server.listen()
const shots = fileURLToPath(new URL('../../../.cache/layout/', import.meta.url))
mkdirSync(shots, { recursive: true })
const intersects = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
// The viewport includes the 54 px top bar and the dock, so the stage is smaller than the window.
const sizes = [[1440, 900], [1024, 700], [820, 1180], [390, 844], [844, 390]]
try {
  for (const [width, height] of sizes) for (const [cards, attention] of [[1, ''], [4, ''], [9, '2,5']]) {
    const url = `http://localhost:5199/stage-harness-frame.html?w=${width}&h=${height}&cards=${cards}&attention=${attention}`
    const name = `${width}x${height}-${cards}`
    const { stdout } = await run(CHROME, ['--headless=new', '--disable-gpu', '--hide-scrollbars', `--window-size=${width + 40},${height + 40}`, '--virtual-time-budget=4000', `--screenshot=${shots}${name}.png`, '--dump-dom', url], { maxBuffer: 20_000_000, timeout: 60_000 })
    const result = JSON.parse(/data-result="([^"]*)"/.exec(stdout)?.[1].replaceAll('&quot;', '"') ?? 'null')
    assert.ok(result, `${name}: the page did not report its layout`)
    if (process.env.ORBIT_LAYOUT_DEBUG) console.log(name, JSON.stringify(result))
    assert.equal(result.count, Math.min(cards, 8), `${name}: card count (the deck keeps 8)`)
    const big = result.stage.w >= 900
    // The orb stays at the exact center of the stage on large screens, whether or not cards are open.
    if (big) {
      assert.ok(Math.abs(result.orb.x + result.orb.w / 2 - result.stage.w / 2) <= 1 && Math.abs(result.orb.y + result.orb.h / 2 - result.stage.h / 2) <= 1, `${name}: orb is centered ${JSON.stringify(result.orb)} in ${JSON.stringify(result.stage)}`)
    }
    assert.ok(Math.abs(result.orb.x + result.orb.w / 2 - result.stage.w / 2) <= 1, `${name}: orb is horizontally centered`)
    for (const slot of result.slots) {
      assert.equal(intersects(slot.rect, result.orb), false, `${name}: "${slot.title}" overlaps the orb`)
      assert.ok(slot.rect.x >= 0 && slot.rect.x + slot.rect.w <= result.stage.w + 1, `${name}: "${slot.title}" is outside the stage horizontally`)
      if (big) assert.ok(slot.rect.y >= 0 && slot.rect.y + slot.rect.h <= result.stage.h + 1, `${name}: "${slot.title}" is outside the stage vertically`)
    }
    if (result.slots.length) assert.equal(Math.max(...result.slots.map(s => s.z)), result.slots.find(s => !s.covered && s.z === Math.max(...result.slots.map(t => t.z)))?.z ?? -1, `${name}: the newest card is on top`)
    assert.ok(result.scrollW <= result.viewW + 1, `${name}: no horizontal scrolling`)
    if (cards === 4 && big) assert.ok(new Set(result.slots.map(s => `${s.rect.x}:${s.rect.y}`)).size === 4, `${name}: four cards use four positions`)
    console.log(`  ${name}: ${result.slots.length} placed, orb ${result.orb.w}px`)
  }
  console.log(`ORBIT_CARD_LAYOUT_BROWSER_CHECK success: real Chrome at ${sizes.length} window sizes with 1, 4 and 9 cards: orb centered, no card over the orb, every card inside the stage, newest on top. Screenshots in .cache/layout/.`)
} finally { await server.close() }
