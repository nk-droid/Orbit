import theme from '../../../../shared/design/glass.json'
/**
 * How the orb moves. Nothing jumps: what a phase asks for is approached on a critically damped spring, and every angle is accumulated
 * from its current speed, so a change of state or speed morphs from wherever the orb is. The same model runs in OrbMotion.kt and
 * OrbitMotion.swift; all three replay shared/fixtures/orb-motion.json (scripts/generate-orb-motion-fixture.py).
 */
const WEIGHTS = ['work', 'speak', 'listen', 'approval', 'error', 'calm'] as const
const RATES = ['outerRate', 'innerRate', 'waveRate', 'breathRate'] as const
type Key = typeof WEIGHTS[number] | typeof RATES[number]
const KEYS: Key[] = [...WEIGHTS, ...RATES]
const MORPH = 8, SPIN = 5, MAX_STEP = .1, COMET_RATE = 225, TURN = 2 * Math.PI
/** Where the comet's head starts (degrees clockwise from 3 o'clock). */
export const HEAD = 52
const clamp = (value: number, low = 0, high = 1) => Math.min(high, Math.max(low, value))
const smooth = (x: number) => x * x * (3 - 2 * x)
const wrap = (value: number, turn: number) => ((value % turn) + turn) % turn
function target(phase: string): Record<Key, number> {
  const busy = phase === 'connecting' || phase === 'working', is = (...names: string[]) => names.includes(phase) ? 1 : 0
  return { work: is('working'), speak: is('speaking'), listen: is('listening'), approval: is('approval'), error: is('error'), calm: is('idle', 'standby'),
    outerRate: busy ? 150 : 360 / 26, innerRate: busy ? -100 : -360 / 38, waveRate: is('speaking') ? 8 : 3,
    breathRate: phase === 'speaking' ? 5.7 : phase === 'approval' ? 2.85 : phase === 'working' ? TURN / 1.6 : 1.35 }
}
const rgb = (hex: string) => [1, 3, 5].map(at => parseInt(hex.slice(at, at + 2), 16))
const palette = theme.palette.dark, ACCENT = rgb(palette.accent), WARM = rgb(palette.warm), ALERT = rgb(palette.alert)
export class OrbMotion {
  private x: Record<Key, number>
  private v = Object.fromEntries(KEYS.map(key => [key, 0])) as Record<Key, number>
  outer = 0; inner = 0; comet = 0; private wave = 0; private breath = 0
  constructor(phase: string) { this.x = target(phase) }
  /** Reduced motion: the phase's look at once, nothing turning. */
  settle(phase: string) { this.x = target(phase); for (const key of KEYS) this.v[key] = 0 }
  step(phase: string, seconds: number) {
    const dt = clamp(seconds, 0, MAX_STEP), want = target(phase)
    for (const key of KEYS) {
      const omega = (WEIGHTS as readonly string[]).includes(key) ? MORPH : SPIN
      const away = this.x[key] - want[key], pull = this.v[key] + omega * away, fade = Math.exp(-omega * dt)
      this.x[key] = want[key] + (away + pull * dt) * fade
      this.v[key] = (this.v[key] - pull * omega * dt) * fade
    }
    this.outer = wrap(this.outer + this.x.outerRate * dt, 360); this.inner = wrap(this.inner + this.x.innerRate * dt, 360)
    this.comet = wrap(this.comet + COMET_RATE * dt, 360)
    this.wave = wrap(this.wave + this.x.waveRate * dt, TURN); this.breath = wrap(this.breath + this.x.breathRate * dt, TURN)
  }
  /** 1 as the comet's head passes a bar, fading over the next 108°, with a rise in the 48° before it. */
  private sweep(index: number) {
    const behind = wrap(HEAD + this.comet - (index * 360 / theme.orb.bars - 90), 360)
    return behind <= 108 ? smooth(1 - behind / 108) : behind >= 312 ? smooth(1 - (360 - behind) / 48) : 0
  }
  /** A bar's length (0 to 1) and opacity. */
  bar(index: number): [number, number] {
    const wave = (Math.sin(this.wave + index * 1.7) + 1) / 2, sweep = this.sweep(index), { speak, listen, work } = this.x
    return [clamp(.14 + speak * .86 * wave + listen * (.36 * wave - .04) + work * .48 * sweep, .05), clamp(.3 + speak * .65 + listen * .4 + work * .65 * sweep)]
  }
  get cometOpacity() { return clamp(this.x.work) }
  get ring() { return clamp(.22 + .48 * this.x.approval + .12 * this.x.work) }
  get pulse() { return .98 + Math.sin(this.breath) * .08 }
  get warm() { return clamp(this.x.approval) }
  get alert() { return clamp(this.x.error) }
  get core() { return 1 - .3 * clamp(this.x.calm) }
  get color() { return `rgb(${ACCENT.map((value, i) => { const warm = value + (WARM[i] - value) * this.warm; return Math.round(warm + (ALERT[i] - warm) * this.alert) }).join(' ')})` }
}
