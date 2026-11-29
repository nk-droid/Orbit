// The orb morphs: the shared model gives the same values as on Android and Mac, and no frame jumps on any change of state.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { createServer } from 'vite'
const fixture = JSON.parse(await readFile('../../shared/fixtures/orb-motion.json'))
const server = await createServer({ configFile: false, server: { middlewareMode: true, hmr: false, ws: false }, optimizeDeps: { noDiscovery: true, include: [] }, logLevel: 'error' })
try {
  const { OrbMotion } = await server.ssrLoadModule('/src/lib/orb-motion.ts'), near = (a, b, label) => assert.ok(Math.abs(a - b) < 2e-6, `${label}: ${a}, expected ${b}`)
  const view = o => ({ outer: o.outer, inner: o.inner, comet: o.comet, cometOpacity: o.cometOpacity, ring: o.ring, pulse: o.pulse, warm: o.warm, alert: o.alert, core: o.core, bars: [0, 11, 29, 47].map(index => o.bar(index)) })
  for (const run of fixture.runs) {
    const orb = new OrbMotion(run.start)
    run.steps.forEach((step, at) => { for (let i = 0; i < step.count; i++) orb.step(step.phase, step.dt); const seen = view(orb), want = run.expect[at]
      for (const key of Object.keys(want)) if (key === 'bars') want.bars.forEach((bar, i) => bar.forEach((value, j) => near(seen.bars[i][j], value, `${run.name} ${at} bar ${i}`))); else near(seen[key], want[key], `${run.name} ${at} ${key}`) })
  }
  const phases = ['idle', 'standby', 'connecting', 'listening', 'working', 'speaking', 'approval', 'error'], limit = fixture.perFrame
  const turn = (a, b) => { const d = Math.abs(a - b) % 360; return Math.min(d, 360 - d) }, most = { degrees: 0, opacity: 0, length: 0, pulse: 0 }, worst = (key, value) => { most[key] = Math.max(most[key], value) }
  const all = o => ({ ...view(o), every: Array.from({ length: 48 }, (_, index) => o.bar(index)) })
  for (const from of phases) for (const to of phases) for (const after of [0, 3, 40]) {
    const orb = new OrbMotion(from); for (let i = 0; i < 30; i++) orb.step(from, 1 / 60)
    for (let i = 0; i < after; i++) orb.step(to, 1 / 60)
    const next = after === 3 ? from : to; let last = all(orb)
    for (let i = 0; i < 120; i++) { orb.step(next, 1 / 60); const now = all(orb)
      worst('degrees', turn(now.outer, last.outer)); worst('degrees', turn(now.inner, last.inner)); worst('pulse', Math.abs(now.pulse - last.pulse))
      for (const key of ['cometOpacity', 'ring', 'warm', 'alert', 'core']) worst('opacity', Math.abs(now[key] - last[key]))
      now.every.forEach(([length, opacity], index) => { worst('length', Math.abs(length - last.every[index][0])); worst('opacity', Math.abs(opacity - last.every[index][1])) }); last = now }
  }
  for (const key of Object.keys(limit)) assert.ok(most[key] <= limit[key], `${key} moves ${most[key]} in one frame, at most ${limit[key]}`)
  assert.equal(new OrbMotion('approval').color, 'rgb(255 180 84)'); assert.equal(new OrbMotion('error').color, 'rgb(255 106 92)'); assert.equal(new OrbMotion('idle').color, 'rgb(95 220 255)')
  const still = new OrbMotion('idle'); still.settle('working'); assert.equal(still.cometOpacity, 1); assert.equal(still.outer, 0)
  // The drawing: the first frame is in the markup, and nothing in the stylesheet animates the orb behind the model's back.
  const { default: React } = await import('react'), { renderToStaticMarkup } = await import('react-dom/server'), { default: OrbitOrb } = await server.ssrLoadModule('/src/components/OrbitOrb.tsx')
  const html = renderToStaticMarkup(React.createElement(OrbitOrb, { phase: 'approval', onClick() {}, label: 'Talk to Orbit' })); assert.ok(html.includes('--energy:rgb(255 180 84)') && html.includes('data-phase="approval"') && html.match(/class="orb-bar"/g).length === 48)
  const css = await readFile('src/styles/global.css', 'utf8'); assert.ok(!/orb-(spin|breathe|bar-soft|scan)/.test(css)); assert.ok(!/\.orb(it-orb\[data-phase[^{]*| *-(arc|bar|comet|center|ring)[^{]*)\{[^}]*animation/.test(css))
  assert.match(css, /\.orbit-orb-anchor \{[^}]*transition-property:left,top,width,height/)
  console.log(`ORBIT_ORB_MOTION_CHECK success: ${fixture.runs.length} shared runs match, and across all ${phases.length ** 2} state changes at 60 frames a second no frame turns more than ${most.degrees.toFixed(2)}°, fades more than ${most.opacity.toFixed(3)} or stretches a bar more than ${most.length.toFixed(3)}.`)
} finally { await server.close() }
