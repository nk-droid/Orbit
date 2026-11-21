import config from '../../../../shared/config/card-layout.json'

/** Pure card stage layout (spec: .kiro/specs/card-layout/design.md), replayed from shared/fixtures/card-layout.json. */
const C = config
export type LayoutClass = 'XL3' | 'L2' | 'L1' | 'M' | 'S'
export interface Box { x: number; y: number; w: number; h: number }
export interface Orb { x: number; y: number; size: number; mode: 'center' | 'upper' | 'docked' }
export interface Placement { id: string; slot: number; z: number; level: number; moved: boolean; hidden: boolean; rect: Box | null }
export interface LayoutState { class: LayoutClass; orb: Orb; zone: Box; contentHeight: number; maximized: string | null; placements: Placement[] }
interface Entry { attention: boolean; recency: number; slot: number; level: number; pos: [number, number] | null }
/** Where a cascaded card may sit: [xmin, xmax, ymin, ymax, direction] (direction +1 shifts right). */
type Lane = [number, number, number, number, number]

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

/** Independent cards: each card is a full card. Cards pop out of the orb into slots at the far left and right edges; when every slot is taken a new card is cascaded from a slot; a card dragged by its header keeps its dropped position and gives up its slot. */
export class CardLayout {
  cls: LayoutClass
  private cards = new Map<string, Entry>()
  private counter = 0
  private max: string | null = null
  constructor(public w = 1280, public h = 800) { this.cls = classify(w, h) }
  private slotCount() { return C.slots[this.cls].length }
  private stack(slot: number) { return [...this.cards].filter(([, c]) => c.pos === null && c.slot === slot).sort((a, b) => a[1].recency - b[1].recency).map(([id]) => id) }
  /** A free slot first. Otherwise the slot whose front card is calmest, then oldest, at its lowest free cascade level. */
  private choosePlace(): [number, number] {
    const count = this.slotCount()
    for (let slot = 0; slot < count; slot++) if (!this.stack(slot).length) return [slot, 0]
    const key = (slot: number) => { const top = this.cards.get(this.stack(slot).at(-1)!)!; return [top.attention ? 1 : 0, top.recency, slot] }
    let slot = 0
    for (let s = 1; s < count; s++) { const a = key(s), b = key(slot); if (a[0] < b[0] || (a[0] === b[0] && (a[1] < b[1] || (a[1] === b[1] && a[2] < b[2])))) slot = s }
    const used = new Set(this.stack(slot).map(id => this.cards.get(id)!.level))
    let level = 0
    while (used.has(level)) level++
    return [slot, level]
  }
  private place(id: string) { const card = this.cards.get(id)!; [card.slot, card.level] = this.choosePlace() }
  add(id: string, attention: boolean, explicit = false) {
    const known = this.cards.get(id)
    if (known) { known.attention = attention; if (explicit) this.raise(id); return }
    this.cards.set(id, { attention, recency: ++this.counter, slot: -1, level: 0, pos: null })
    this.place(id)
  }
  has(id: string) { return this.cards.has(id) }
  ids() { return [...this.cards.keys()] }
  remove(id: string) { this.cards.delete(id); if (this.max === id) this.max = null }
  raise(id: string) { const card = this.cards.get(id); if (card) card.recency = ++this.counter }
  /** The user dropped a card dragged by its header: it keeps that top-left corner, leaves its slot and comes to the front. */
  move(id: string, x: number, y: number) { const card = this.cards.get(id); if (!card) return; card.pos = [rnd(x), rnd(y)]; card.slot = -1; card.level = 0; this.raise(id) }
  setAttention(id: string, attention: boolean) { const card = this.cards.get(id); if (card) card.attention = attention }
  maximize(id: string | null) { this.max = id !== null && this.cards.has(id) ? id : null }
  resize(w: number, h: number) {
    this.w = w; this.h = h
    const next = classify(w, h)
    if (next === this.cls) return
    this.cls = next // a new class reassigns every slotted card by recency, oldest first; dragged cards keep their place
    const order = [...this.cards.keys()].filter(id => this.cards.get(id)!.pos === null).sort((a, b) => this.cards.get(a)!.recency - this.cards.get(b)!.recency)
    for (const id of order) this.cards.get(id)!.slot = -1
    for (const id of order) this.place(id)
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
  private slots(zone: Box): { slots: [Box, Lane][]; content: number } {
    const { w, h } = this, k = C.card, cls = this.cls, names = C.slots[cls]
    if (cls === 'S') {
      const top = C.orb.dockedTop + C.orb.docked + C.s.gapBelowOrb, m = C.s.margin
      const box = rect(m, top, w - 2 * m, Math.max(0, h - top - m))
      return { slots: [[box, [box.x, box.x, box.y, box.y, 1]]], content: h }
    }
    if (cls === 'M') {
      const m = C.m.margin, gap = C.m.columnGap, cw = (w - 2 * m - gap) / 2, r = C.rows.M
      const ch = clamp(r.min, r.fraction * h, r.max), y0 = zone.y + zone.h + k.rowGap
      const content = Math.max(h, rnd(y0 + 2 * ch + k.rowGap + m))
      return { slots: names.map(name => {
        const col = name.startsWith('col1') ? 0 : 1, row = name.endsWith('row1') ? 0 : 1
        const box = rect(m + col * (cw + gap), y0 + row * (ch + k.rowGap), cw, ch)
        const ymin = rnd(y0), ymax = Math.max(box.y, content - m - box.h)
        const lane: Lane = col === 0 ? [box.x, Math.max(box.x, w - m - box.w), ymin, ymax, 1] : [Math.min(box.x, m), box.x, ymin, ymax, -1]
        return [box, lane] as [Box, Lane]
      }), content }
    }
    const half = zone.w / 2, avail = w / 2 - half - k.gap - k.margin
    const minWidth = (k.minWidth as Record<string, number>)[cls]
    const cw = rnd(Math.min(clamp(minWidth, k.fraction * w, k.maxWidth), avail)) // whole units, so both edge margins are exact
    const left = k.margin, right = w - k.margin - cw // the far edges of the screen
    let ch: number, ys: Record<string, number>
    if (cls === 'XL3' || cls === 'L2') { // two big cards per side, upper and lower
      const r = C.rows[cls]; ch = Math.min(r.fraction * h, r.max)
      const top = (h - (2 * ch + k.rowGap)) / 2
      ys = { upper: top, lower: top + ch + k.rowGap }
    } else { ch = C.rows.L1.fraction * h; ys = { row: (h - ch) / 2 } }
    return { slots: names.map(name => {
      const [side, row] = name.split('-')
      const box = rect(side === 'left' ? left : right, ys[row ?? 'row'], cw, ch)
      const ymin = Math.min(box.y, k.margin), ymax = Math.max(box.y, h - k.margin - box.h)
      const lane: Lane = side === 'left' ? [box.x, Math.max(box.x, zone.x - k.gap - box.w), ymin, ymax, 1] : [Math.min(box.x, zone.x + zone.w + k.gap), box.x, ymin, ymax, -1]
      return [box, lane] as [Box, Lane]
    }), content: h }
  }
  /** Level n is offset n steps toward the orb and down (up when there is no room below), clamped to the lane. */
  private cascade(box: Box, [xmin, xmax, ymin, ymax, direction]: Lane, level: number): Box {
    if (level === 0) return { ...box }
    if (this.cls === 'S') { const off = Math.min(C.cascade.step * level, Math.floor(box.h / 2)); return { x: box.x, y: box.y + off, w: box.w, h: box.h - off } } // a phone: later cards start lower, every header stays visible
    const step = C.cascade.step * level
    let y = box.y + step
    if (y > ymax) y = box.y - step
    return { x: clamp(xmin, box.x + direction * step, xmax), y: clamp(ymin, y, ymax), w: box.w, h: box.h }
  }
  state(): LayoutState {
    const orb = this.orb(), zone = this.zone(orb), { slots, content } = this.slots(zone)
    const order = [...this.cards.keys()].sort((a, b) => this.cards.get(a)!.recency - this.cards.get(b)!.recency)
    const z = new Map(order.map((id, n) => [id, n + 1]))
    const entry = (id: string, hidden: boolean, box: Box | null): Placement => { const c = this.cards.get(id)!; return { id, slot: c.slot, z: z.get(id)!, level: c.level, moved: c.pos !== null, hidden, rect: box } }
    let placements: Placement[]
    if (this.max !== null) {
      const top = C.orb.dockedTop + C.orb.docked + C.s.gapBelowOrb, m = this.cls === 'S' ? C.s.margin : C.card.margin
      const full = rect(m, top, this.w - 2 * m, Math.max(0, this.h - top - m))
      placements = order.map(id => entry(id, id !== this.max, id === this.max ? full : null))
    } else {
      const size = slots[0][0]
      placements = order.map(id => {
        const c = this.cards.get(id)!
        if (c.pos) return entry(id, false, { x: clamp(0, c.pos[0], Math.max(0, this.w - size.w)), y: clamp(0, c.pos[1], Math.max(0, content - size.h)), w: size.w, h: size.h })
        const [box, lane] = slots[c.slot]
        return entry(id, false, this.cascade(box, lane, c.level))
      })
    }
    return { class: this.cls, orb, zone, contentHeight: content, maximized: this.max, placements }
  }
}
