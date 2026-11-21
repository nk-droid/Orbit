// Opt-in: loads the real card stage in headless Chrome at several window sizes, opens 1, 4 and 9 cards and measures real boxes,
// then drags a card by its header and checks it stays where it was dropped.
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
    assert.equal(result.count, cards, `${name}: card count (no card closes automatically)`)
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
    if (result.slots.length) {
      const newest = result.slots.find(s => s.title.endsWith(` ${cards}`)) // the harness opens cards 1..N in order
      if (newest) assert.equal(newest.z, Math.max(...result.slots.map(s => s.z)), `${name}: the newest card is on top`)
      // Independent cards: every card is full size, never a header strip attached to another card.
      const tallest = Math.max(...result.slots.map(s => s.rect.h))
      if (result.stage.w < 600) assert.ok(result.slots.every(s => s.rect.h * 2 >= tallest - 2), `${name}: on a phone a later card is at most half a box shorter`)
      else assert.equal(new Set(result.slots.map(s => `${s.rect.w}x${s.rect.h}`)).size, 1, `${name}: every card has the same full size`)
      assert.ok(result.slots.every(s => s.rect.h > 120), `${name}: no card is reduced to a strip`)
    }
    if (big && result.slots.length >= 2) {
      assert.ok(result.slots.some(s => Math.abs(s.rect.x - 24) <= 1), `${name}: a card sits at the left edge`)
      assert.ok(result.slots.some(s => Math.abs(s.rect.x + s.rect.w - (result.stage.w - 24)) <= 1), `${name}: a card sits at the right edge`)
    }
    assert.ok(result.scrollW <= result.viewW + 1, `${name}: no horizontal scrolling`)
    if (cards === 4 && big) {
      assert.ok(new Set(result.slots.map(s => `${s.rect.x}:${s.rect.y}`)).size === 4, `${name}: four cards use four positions`)
      for (const a of result.slots) for (const b of result.slots) if (a !== b) assert.equal(intersects(a.rect, b.rect), false, `${name}: four cards fit without overlapping`)
    }
    console.log(`  ${name}: ${result.slots.length} placed, orb ${result.orb.w}px`)
  }
  for (const [width, height] of [[1440, 900], [1024, 700]]) {
    const url = `http://localhost:5199/stage-harness-frame.html?w=${width}&h=${height}&cards=3&drag=1`, name = `${width}x${height}-drag`
    const { stdout } = await run(CHROME, ['--headless=new', '--disable-gpu', '--hide-scrollbars', `--window-size=${width + 40},${height + 40}`, '--virtual-time-budget=5000', `--screenshot=${shots}${name}.png`, '--dump-dom', url], { maxBuffer: 20_000_000, timeout: 60_000 })
    const result = JSON.parse(/data-result="([^"]*)"/.exec(stdout)?.[1].replaceAll('&quot;', '"') ?? 'null')
    assert.ok(result?.drag, `${name}: the page did not report the drag`)
    const { after, expected, moved, top } = result.drag
    assert.ok(Math.abs(after.x - expected.x) <= 2 && Math.abs(after.y - expected.y) <= 2, `${name}: the card stays where it was dropped ${JSON.stringify(result.drag)}`)
    assert.ok(moved && top, `${name}: the dragged card is marked moved and is on top`)
    console.log(`  ${name}: dragged from ${result.drag.before.x},${result.drag.before.y} to ${after.x},${after.y}`)
  }
  console.log(`ORBIT_CARD_LAYOUT_BROWSER_CHECK success: real Chrome at ${sizes.length} window sizes with 1, 4 and 9 cards: orb centered, cards at the screen edges, no card over the orb, every card full size and inside the stage, newest on top, header drag keeps the dropped position. Screenshots in .cache/layout/.`)
} finally { await server.close() }
