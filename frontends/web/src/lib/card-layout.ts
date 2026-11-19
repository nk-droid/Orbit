import config from '../../../../shared/config/card-layout.json'

/** Pure card stage layout (spec: .kiro/specs/card-layout/design.md), replayed from shared/fixtures/card-layout.json. */
const C = config
export type LayoutClass = 'XL3' | 'L2' | 'L1' | 'M' | 'S'
export interface Box { x: number; y: number; w: number; h: number }
export interface Orb { x: number; y: number; size: number; mode: 'center' | 'upper' | 'docked' }
export interface Placement { id: string; slot: number; z: number; covered: boolean; hidden: boolean; rect: Box | null }
export interface LayoutState { class: LayoutClass; orb: Orb; zone: Box; contentHeight: number; maximized: string | null; placements: Placement[] }
interface Entry { attention: boolean; recency: number; slot: number }

const rnd = (value: number) => Math.floor(value + 0.5)
const clamp = (low: number, value: number, high: number) => Math.max(low, Math.min(high, value))
const orbSize = (h: number) => clamp(C.orb.min, C.orb.fraction * h, C.orb.max)
const rect = (x: number, y: number, w: number, h: number): Box => ({ x: rnd(x), y: rnd(y), w: rnd(w), h: rnd(h) })

function fits(w: number, h: number, name: 'L1' | 'L2') {
  let d = orbSize(h)
  if (name === 'L2' && w < C.orb.narrowLWidth) d = Math.min(d, C.orb.narrowL)
  return w >= d + 2 * C.zone.side + 2 * (C.card.minWidth[name] + C.card.gap + C.card.margin)
}
export function classify(w: number, h: number): LayoutClass {
  const k = C.classes
  if (h < k.shortHeight && fits(w, h, 'L1')) return 'L1'
  if (w < k.mWidth) return 'S'
  if (w < k.lWidth) return 'M'
  return w >= k.xlWidth && h >= k.xlHeight ? 'XL3' : 'L2'
}

export class CardLayout {
  cls: LayoutClass
  private cards = new Map<string, Entry>()
  private counter = 0
  private max: string | null = null
  constructor(public w = 1280, public h = 800) { this.cls = classify(w, h) }
  private slotCount() { return C.slots[this.cls].length }
  private peekMax() { return this.cls === 'S' ? C.peek.sMax : C.peek.max }
  private stack(slot: number) { return [...this.cards].filter(([, c]) => c.slot === slot).sort((a, b) => a[1].recency - b[1].recency).map(([id]) => id) }
  private chooseSlot() {
    const count = this.slotCount()
    for (let slot = 0; slot < count; slot++) if (!this.stack(slot).length) return slot
    const stacks = Array.from({ length: count }, (_, slot) => ({ slot, ids: this.stack(slot) }))
    const eligible = stacks.filter(s => s.ids.filter(id => this.cards.get(id)!.attention).length < this.peekMax())
    const pool = eligible.length ? eligible : stacks
    const key = (s: { slot: number; ids: string[] }) => { const top = this.cards.get(s.ids.at(-1)!)!; return [top.attention ? 1 : 0, top.recency, s.slot] }
    return pool.reduce((best, s) => { const a = key(s), b = key(best); return a[0] < b[0] || (a[0] === b[0] && (a[1] < b[1] || (a[1] === b[1] && a[2] < b[2]))) ? s : best }).slot
  }
  add(id: string, attention: boolean, explicit = false) {
    const known = this.cards.get(id)
    if (known) { known.attention = attention; if (explicit) this.raise(id); return }
    this.cards.set(id, { attention, recency: ++this.counter, slot: -1 })
    this.cards.get(id)!.slot = this.chooseSlot()
  }
  has(id: string) { return this.cards.has(id) }
  ids() { return [...this.cards.keys()] }
  remove(id: string) { this.cards.delete(id); if (this.max === id) this.max = null }
  raise(id: string) { const card = this.cards.get(id); if (card) card.recency = ++this.counter }
  setAttention(id: string, attention: boolean) { const card = this.cards.get(id); if (card) card.attention = attention }
  maximize(id: string | null) { this.max = id !== null && this.cards.has(id) ? id : null }
  resize(w: number, h: number) {
    this.w = w; this.h = h
    const next = classify(w, h)
    if (next === this.cls) return
    this.cls = next // a new class reassigns every card by recency, oldest first
    const order = [...this.cards.keys()].sort((a, b) => this.cards.get(a)!.recency - this.cards.get(b)!.recency)
    for (const id of order) this.cards.get(id)!.slot = -1
    for (const id of order) this.cards.get(id)!.slot = this.chooseSlot()
  }
  private orb(): Orb {
    const { w, h } = this, o = C.orb
    if (this.max !== null || (this.cls === 'S' && this.cards.size > 0)) return { x: rnd(w / 2), y: rnd(o.dockedTop + o.docked / 2), size: o.docked, mode: 'docked' }
    let d = orbSize(h)
    if (this.cls === 'M') { d = Math.min(d, o.mMax); return { x: rnd(w / 2), y: rnd(o.mTop + d / 2), size: rnd(d), mode: 'upper' } }
    if (this.cls === 'L2' && w < o.narrowLWidth) d = Math.min(d, o.narrowL)
    return { x: rnd(w / 2), y: rnd(h / 2), size: rnd(d), mode: 'center' }
  }
  private zone(orb: Orb): Box {
    const side = C.zone.side, d = orb.size
    if (orb.mode === 'docked') return { x: rnd(this.w / 2 - d / 2 - side), y: C.orb.dockedTop, w: rnd(d + 2 * side), h: d }
    const text = orb.mode === 'upper' ? C.zone.mTextHeight : C.zone.textHeight
    return { x: rnd(this.w / 2 - d / 2 - side), y: rnd(orb.y - d / 2), w: rnd(d + 2 * side), h: rnd(d + text) }
  }
  private boxes(zone: Box): { boxes: Box[]; content: number } {
    const { w, h } = this, k = C.card, cls = this.cls, names = C.slots[cls]
    if (cls === 'S') {
      const top = C.orb.dockedTop + C.orb.docked + C.s.gapBelowOrb, m = C.s.margin
      return { boxes: [rect(m, top, w - 2 * m, Math.max(0, h - top - m))], content: h }
    }
    if (cls === 'M') {
      const m = C.m.margin, gap = C.m.columnGap, cw = (w - 2 * m - gap) / 2, r = C.rows.M
      const ch = clamp(r.min, r.fraction * h, r.max), y0 = zone.y + zone.h + k.rowGap
      return { boxes: names.map(name => { const col = name.startsWith('col1') ? 0 : 1, row = name.endsWith('row1') ? 0 : 1; return rect(m + col * (cw + gap), y0 + row * (ch + k.rowGap), cw, ch) }), content: Math.max(h, rnd(y0 + 2 * ch + k.rowGap + m)) }
    }
    const half = zone.w / 2, avail = w / 2 - half - k.gap - k.margin
    const minWidth = (k.minWidth as Record<string, number>)[cls]
    const cw = Math.min(clamp(minWidth, k.fraction * w, k.maxWidth), avail)
    const left = w / 2 - half - k.gap - cw, right = w / 2 + half + k.gap
    let ch: number, ys: Record<string, number>
    if (cls === 'XL3') {
      const r = C.rows.XL3; ch = clamp(r.min, r.fraction * h, r.max)
      const top = (h - (3 * ch + 2 * k.rowGap)) / 2
      ys = { upper: top, middle: top + ch + k.rowGap, lower: top + 2 * (ch + k.rowGap) }
    } else if (cls === 'L2') {
      const r = C.rows.L2; ch = Math.min(r.fraction * h, r.max)
      const top = (h - (2 * ch + k.rowGap)) / 2
      ys = { upper: top, lower: top + ch + k.rowGap }
    } else { ch = C.rows.L1.fraction * h; ys = { row: (h - ch) / 2 } }
    return { boxes: names.map(name => { const [side, row] = name.split('-'); return rect(side === 'left' ? left : right, ys[row ?? 'row'], cw, ch) }), content: h }
  }
  state(): LayoutState {
    const orb = this.orb(), zone = this.zone(orb), { boxes, content } = this.boxes(zone)
    const order = [...this.cards.keys()].sort((a, b) => this.cards.get(a)!.recency - this.cards.get(b)!.recency)
    const z = new Map(order.map((id, n) => [id, n + 1]))
    const placements: Placement[] = []
    if (this.max !== null) {
      const top = C.orb.dockedTop + C.orb.docked + C.s.gapBelowOrb, m = this.cls === 'S' ? C.s.margin : C.card.margin
      const full = rect(m, top, this.w - 2 * m, Math.max(0, this.h - top - m))
      for (const id of order) { const shown = id === this.max; placements.push({ id, slot: this.cards.get(id)!.slot, z: z.get(id)!, covered: false, hidden: !shown, rect: shown ? full : null }) }
    } else {
      const strip = this.cls === 'S' ? C.peek.sStrip : C.peek.strip
      boxes.forEach((box, slot) => {
        const ids = this.stack(slot); if (!ids.length) return
        const covered = ids.slice(0, -1), recency = (id: string) => this.cards.get(id)!.recency
        const attention = covered.filter(id => this.cards.get(id)!.attention).sort((a, b) => recency(b) - recency(a))
        const others = covered.filter(id => !this.cards.get(id)!.attention).sort((a, b) => recency(b) - recency(a))
        const chosen = [...attention, ...others].slice(0, this.peekMax())
        const shown = [...chosen].sort((a, b) => recency(a) - recency(b))
        shown.forEach((id, n) => placements.push({ id, slot, z: z.get(id)!, covered: true, hidden: false, rect: { x: box.x, y: box.y + strip * n, w: box.w, h: strip } }))
        for (const id of covered) if (!chosen.includes(id)) placements.push({ id, slot, z: z.get(id)!, covered: true, hidden: true, rect: null })
        const top = ids.at(-1)!, p = shown.length
        placements.push({ id: top, slot, z: z.get(top)!, covered: false, hidden: false, rect: { x: box.x, y: box.y + strip * p, w: box.w, h: Math.max(0, box.h - strip * p) } })
      })
    }
    placements.sort((a, b) => a.z - b.z)
    return { class: this.cls, orb, zone, contentHeight: content, maximized: this.max, placements }
  }
}
