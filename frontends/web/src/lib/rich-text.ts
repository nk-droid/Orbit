import config from '../../../../shared/config/rich-text.json'
import { webUrl } from './url'

/**
 * Rich text in cards (spec: .kiro/specs/rich-text). Remote content arrives as a finished tree (`doc`) from the backend;
 * model-written text (notes, replies) is parsed here with the light markdown subset. Renderers only ever see the tree.
 * The same rules exist in RichText.kt and RichText.swift; shared/fixtures/rich-text-light.json pins them.
 */
export type Mark = 'bold' | 'italic' | 'strike' | 'code' | 'underline'
export type Inline = { type: 'text'; t: string; marks?: Mark[] } | { type: 'link'; url: string; inlines: Inline[] } | { type: 'mention'; kind: 'user' | 'page' | 'issue' | 'date'; label: string; url?: string } | { type: 'break' }
export interface ListItem { checked?: boolean; blocks: Block[] }
export type Block =
  | { type: 'heading'; level: 1 | 2 | 3; inlines: Inline[] } | { type: 'paragraph'; inlines: Inline[] }
  | { type: 'list'; ordered: boolean; start?: number; items: ListItem[] } | { type: 'quote'; blocks: Block[] }
  | { type: 'callout'; tone: 'info' | 'warn' | 'alert' | 'ok'; blocks: Block[] } | { type: 'details'; summary: Inline[]; blocks: Block[] }
  | { type: 'code'; language?: string; text: string; lines?: boolean } | { type: 'table'; header: Inline[][]; rows: Inline[][][]; align?: ('left' | 'center' | 'right' | null)[] }
  | { type: 'rule' } | { type: 'columns'; columns: Block[][] } | { type: 'ref'; kind: 'page' | 'database' | 'file' | 'image' | 'embed'; title: string; url?: string }
export interface Doc { v: 1; blocks: Block[]; truncated?: { blocks?: number; chars?: number } }
export const RICH = config
const SCHEMES = new Set(config.linkSchemes)
const HIDDEN = /[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]/g
/** https, http or mailto with no credentials, controls or spaces; anything else is null and renders as text. */
export function safeUrl(raw: unknown): string | null {
  if (typeof raw !== 'string') return null
  const value = raw.trim()
  if (!value || value.length > 2000 || /[\s\u0000-\u001f\u007f]/.test(value) || new RegExp(HIDDEN.source).test(value)) return null
  if (/^mailto:/i.test(value)) {
    try { return SCHEMES.has('mailto') && new URL(value).protocol === 'mailto:' && value.includes('@') ? value : null } catch { return null }
  }
  return webUrl(value) ? value : null
}
/** The host a link really opens, decoded from punycode for display. */
export function linkHost(url: string): string {
  try { const parsed = new URL(url); return parsed.protocol === 'mailto:' ? parsed.pathname : decodeHost(parsed.hostname) } catch { return '' }
}
function decodeHost(host: string) {
  return host.split('.').map(label => label.startsWith('xn--') ? punycodeDecode(label.slice(4)) ?? label : label).join('.')
}
function punycodeDecode(input: string): string | null {
  const base = 36, tMin = 1, tMax = 26, skew = 38, damp = 700
  let n = 128, i = 0, bias = 72
  const basic = input.lastIndexOf('-'), output: number[] = []
  for (let j = 0; j < Math.max(basic, 0); j++) output.push(input.charCodeAt(j))
  for (let index = basic > 0 ? basic + 1 : 0; index < input.length;) {
    const oldi = i
    for (let w = 1, k = base; ; k += base) {
      if (index >= input.length) return null
      const code = input.charCodeAt(index++)
      const digit = code - 48 < 10 ? code - 22 : code - 65 < 26 ? code - 65 : code - 97 < 26 ? code - 97 : base
      if (digit >= base) return null
      i += digit * w
      const t = k <= bias ? tMin : k >= bias + tMax ? tMax : k - bias
      if (digit < t) break
      w *= base - t
    }
    const length = output.length + 1
    let delta = oldi === 0 ? Math.floor((i - oldi) / damp) : (i - oldi) >> 1
    delta += Math.floor(delta / length)
    let k = 0
    for (; delta > ((base - tMin) * tMax) >> 1; k += base) delta = Math.floor(delta / (base - tMin))
    bias = Math.floor(k + ((base - tMin + 1) * delta) / (delta + skew))
    n += Math.floor(i / length); i %= length
    output.splice(i++, 0, n)
  }
  return String.fromCodePoint(...output)
}
/** The model's copy of a tool result never carries render trees (spec §5.2). */
export function withoutDocs<T>(value: T): T {
  const visit = (item: unknown): unknown => {
    if (Array.isArray(item)) return item.map(visit)
    if (item && typeof item === 'object') return Object.fromEntries(Object.entries(item as Record<string, unknown>).filter(([key]) => key !== 'doc' && key !== 'bodyDoc').map(([key, entry]) => [key, visit(entry)]))
    return item
  }
  return visit(value) as T
}
// ---------------------------------------------------------------- light markdown (model-written text)
const ESCAPABLE = '\\`*_~[]()#>-+.!|{}'
const MARK_ORDER: Mark[] = ['bold', 'code', 'italic', 'strike', 'underline']
const sortMarks = (marks: Mark[]) => MARK_ORDER.filter(mark => marks.includes(mark))
const isSpace = (char: string | undefined) => char === undefined || /\s/.test(char)
const isWord = (char: string | undefined) => char !== undefined && /[\p{L}\p{N}]/u.test(char)
const DELIMITERS: [string, Mark[]][] = [['***', ['bold', 'italic']], ['**', ['bold']], ['__', ['bold']], ['~~', ['strike']], ['*', ['italic']], ['_', ['italic']]]
const TRAILING = '.,;:!?\'")]}'
const URL_STOP = /[\s<>()[\]]/
function push(out: Inline[], node: Inline) {
  const last = out[out.length - 1]
  if (node.type === 'text') {
    if (!node.t) return
    if (last?.type === 'text' && (last.marks ?? []).join() === (node.marks ?? []).join()) { last.t += node.t; return }
  }
  out.push(node)
}
function text(t: string, marks: Mark[]): Inline { const sorted = sortMarks(marks); return sorted.length ? { type: 'text', t, marks: sorted } : { type: 'text', t } }
/** Inline rules, scanned left to right; the first rule that matches at a position wins. */
export function parseInline(source: string, marks: Mark[] = [], links = true): Inline[] {
  const out: Inline[] = []
  let buffer = '', i = 0
  // Closer candidates per delimiter are computed once per call (lazily), so an opener that never closes costs a lookup, not a rescan.
  const closers = new Map<string, number[]>()
  const candidates = (delimiter: string) => {
    let list = closers.get(delimiter)
    if (list) return list
    list = []
    const mark = delimiter[0]
    for (let k = 1; k <= source.length - delimiter.length; k++) {
      if (!source.startsWith(delimiter, k) || isSpace(source[k - 1])) continue
      if (delimiter.length === 1 && mark !== '~' && (source[k + 1] === mark || source[k - 1] === mark)) continue
      if (mark === '_' && isWord(source[k + delimiter.length])) continue
      list.push(k)
    }
    closers.set(delimiter, list)
    return list
  }
  let newline = -2, newlineFrom = 0 // first '\n' at or after newlineFrom (Infinity when none), so it is searched for once per stretch
  const newlineAfter = (from: number) => {
    if (newline === -2 || from < newlineFrom || newline < from) { const found = source.indexOf('\n', from); newline = found < 0 ? Infinity : found; newlineFrom = from }
    return newline
  }
  let urlFrom = 0, urlEnd = -1, urlTrimmed = 0 // the run of URL characters around the last scanned start, and its end after trailing punctuation
  const flush = () => { if (buffer) { push(out, text(buffer, marks)); buffer = '' } }
  scan: while (i < source.length) {
    const char = source[i]
    if (char === '\\' && i + 1 < source.length && ESCAPABLE.includes(source[i + 1])) { buffer += source[i + 1]; i += 2; continue }
    if (char === '\n') { flush(); out.push({ type: 'break' }); i++; continue }
    if (char === '`') {
      const close = source.indexOf('`', i + 1)
      if (close > i + 1 && !source.slice(i + 1, close).includes('\n')) { flush(); push(out, text(source.slice(i + 1, close), [...marks, 'code'])); i = close + 1; continue }
    }
    if (links && char === '[') {
      const match = /^\[([^[\]\n]+)\]\(([^()\s]+)\)/.exec(source.slice(i))
      if (match) {
        flush()
        const url = safeUrl(match[2]), inner = parseInline(match[1], marks, false)
        if (url) out.push({ type: 'link', url, inlines: inner.map(node => node.type === 'text' ? { ...node, t: node.t.replace(HIDDEN, '') } : node) })
        else inner.forEach(node => push(out, node))
        i += match[0].length; continue
      }
    }
    if (links && (source.startsWith('https://', i) || source.startsWith('http://', i)) && !isWord(source[i - 1])) {
      const start = i + (source.startsWith('https://', i) ? 8 : 7)
      if (start < source.length) {
        if (!(start >= urlFrom && start < urlEnd)) {
          let end = start
          while (end < source.length && !URL_STOP.test(source[end])) end++
          urlFrom = start; urlEnd = end; urlTrimmed = end
          while (urlTrimmed > start && TRAILING.includes(source[urlTrimmed - 1])) urlTrimmed--
        }
        if (urlEnd > start) {
          const stop = Math.max(urlTrimmed, start)
          // safeUrl refuses anything over 2000 characters, so longer candidates are skipped without copying them.
          const url = stop - i <= 2000 ? source.slice(i, stop) : ''
          const safe = url ? safeUrl(url) : null
          if (safe) { flush(); out.push({ type: 'link', url: safe, inlines: [text(url, marks)] }); i += url.length; continue }
        }
      }
    }
    for (const [delimiter, added] of DELIMITERS) {
      if (!source.startsWith(delimiter, i)) continue
      const underscore = delimiter[0] === '_', after = source[i + delimiter.length]
      if (isSpace(after) || (underscore && isWord(source[i - 1]))) break
      const list = candidates(delimiter), from = i + delimiter.length + 1
      let low = 0, high = list.length
      while (low < high) { const mid = (low + high) >> 1; if (list[mid] < from) low = mid + 1; else high = mid }
      // The first valid closer wins; a line break before it means no emphasis.
      let close = low < list.length ? list[low] : -1
      if (close >= 0 && newlineAfter(i + delimiter.length) < close) close = -1
      if (close < 0) break
      flush()
      parseInline(source.slice(i + delimiter.length, close), [...marks, ...added], links).forEach(node => push(out, node))
      i = close + delimiter.length
      continue scan
    }
    buffer += char; i++
  }
  flush()
  return out
}
function trimInlines(items: Inline[]): Inline[] {
  const out = [...items]
  while (out.length && (out[out.length - 1].type === 'break' || (out[out.length - 1].type === 'text' && !(out[out.length - 1] as { t: string }).t.trim()))) out.pop()
  while (out.length && (out[0].type === 'break' || (out[0].type === 'text' && !(out[0] as { t: string }).t.trim()))) out.shift()
  if (out[0]?.type === 'text') out[0] = { ...out[0], t: out[0].t.trimStart() }
  const last = out.length - 1
  if (out[last]?.type === 'text') out[last] = { ...(out[last] as { type: 'text'; t: string; marks?: Mark[] }), t: (out[last] as { t: string }).t.trimEnd() }
  return out
}
const LIST = /^( *)([-*+]|\d{1,9}[.)])[ \t]+(.*)$/
const TASK = /^\[([ xX])\][ \t]+(.*)$/
/** One to six `#`, a space or tab, the content, then optional closing `#`s. A single left-to-right scan; the regex it replaces backtracked quadratically. */
function atxHeading(line: string): { level: number; content: string } | null {
  let level = 0
  while (level < 7 && line[level] === '#') level++
  if (level === 0 || level > 6) return null
  let start = level
  while (line[start] === ' ' || line[start] === '\t') start++
  if (start === level) return null
  for (let k = start; k < line.length; k++) if (line[k] === '\u2028' || line[k] === '\u2029') return null // `.` never matched these
  let end = line.length
  while (end > start && (line[end - 1] === ' ' || line[end - 1] === '\t')) end--
  while (end > start && line[end - 1] === '#') end--
  while (end > start && (line[end - 1] === ' ' || line[end - 1] === '\t')) end--
  if (end > start) return { level, content: line.slice(start, end) }
  // Only closing marks follow: the content is the first remaining character, or one blank when two or more follow the #s.
  if (start < line.length) return { level, content: line[start] }
  return start - level >= 2 ? { level, content: ' ' } : null
}
/** A line of ``` (up to three spaces of indent) with an optional language word and nothing else. Same groups the regex returned. */
function openingFence(line: string): [string, string] | null {
  let k = 0
  while (k < 3 && line[k] === ' ') k++
  if (!line.startsWith('```', k)) return null
  k += 3
  while (k < line.length && /\s/.test(line[k])) k++
  const from = k
  while (k < line.length && /[\w+#.-]/.test(line[k])) k++
  const language = line.slice(from, k)
  while (k < line.length && /\s/.test(line[k])) k++
  return k === line.length ? [line, language] : null
}
/** The light subset (spec §5.3): paragraphs, breaks, emphasis, code, lists (one nesting level), quotes, fences, headings, links. */
export function parseLight(source: string, depth = 0): Doc {
  const lines = (source ?? '').replace(/\r\n?/g, '\n').split('\n')
  const blocks: Block[] = []
  let i = 0
  const paragraph = (text: string) => { const inlines = trimInlines(parseInline(text)); if (inlines.length) blocks.push({ type: 'paragraph', inlines }) }
  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) { i++; continue }
    const fence = openingFence(line)
    if (fence) {
      const body: string[] = []; i++
      while (i < lines.length && !/^ {0,3}```\s*$/.test(lines[i])) body.push(lines[i++])
      i++
      const text = body.join('\n').replace(/\n+$/, '')
      if (text.trim()) blocks.push(fence[1] ? { type: 'code', language: fence[1].toLowerCase(), text } : { type: 'code', text })
      continue
    }
    const heading = atxHeading(line)
    if (heading) { const inlines = trimInlines(parseInline(heading.content)); if (inlines.length) blocks.push({ type: 'heading', level: Math.min(heading.level, 3) as 1 | 2 | 3, inlines }); i++; continue }
    if (/^ {0,3}([-*_])( *\1){2,} *$/.test(line)) { if (blocks.length && blocks[blocks.length - 1].type !== 'rule') blocks.push({ type: 'rule' }); i++; continue }
    if (/^ {0,3}>/.test(line)) {
      const body: string[] = []
      while (i < lines.length && /^ {0,3}>/.test(lines[i])) body.push(lines[i++].replace(/^ {0,3}> ?/, ''))
      const inner = depth < 4 ? parseLight(body.join('\n'), depth + 1).blocks : [{ type: 'paragraph', inlines: trimInlines(parseInline(body.join('\n'))) } as Block]
      if (inner.length) blocks.push({ type: 'quote', blocks: inner })
      continue
    }
    const marker = LIST.exec(line)
    if (marker && marker[1].length < 2) {
      const ordered = /\d/.test(marker[2]), items: ListItem[] = []
      const start = ordered ? parseInt(marker[2], 10) : 1
      while (i < lines.length) {
        const current = LIST.exec(lines[i])
        if (!current || current[1].length >= 2 || /\d/.test(current[2]) !== ordered) break
        const item = itemOf(current[3])
        i++
        const nested: ListItem[] = []
        let nestedOrdered: boolean | null = null
        while (i < lines.length) {
          const child = LIST.exec(lines[i])
          if (!child || child[1].length < 2) break
          const childOrdered = /\d/.test(child[2])
          if (nestedOrdered === null) nestedOrdered = childOrdered
          if (childOrdered !== nestedOrdered) break
          nested.push(itemOf(child[3])); i++
        }
        if (nested.length) item.blocks.push({ type: 'list', ordered: !!nestedOrdered, items: nested })
        items.push(item)
      }
      blocks.push(ordered && start !== 1 ? { type: 'list', ordered, start, items } : { type: 'list', ordered, items })
      continue
    }
    const body: string[] = []
    while (i < lines.length && lines[i].trim() && !/^ {0,3}```/.test(lines[i]) && !/^#{1,6}[ \t]/.test(lines[i]) && !/^ {0,3}>/.test(lines[i]) && !(LIST.exec(lines[i]) && LIST.exec(lines[i])![1].length < 2) && !/^ {0,3}([-*_])( *\1){2,} *$/.test(lines[i])) body.push(lines[i++])
    // A line that only looks like an opener ("# ", "```a b") is ordinary text, so the scan always moves forward.
    if (!body.length) body.push(lines[i++])
    paragraph(body.join('\n'))
  }
  while (blocks.length && blocks[blocks.length - 1].type === 'rule') blocks.pop()
  return { v: 1, blocks }
}
function itemOf(content: string): ListItem {
  const task = TASK.exec(content)
  const inlines = trimInlines(parseInline(task ? task[2] : content))
  const blocks: Block[] = inlines.length ? [{ type: 'paragraph', inlines }] : []
  return task ? { checked: task[1] !== ' ', blocks } : { blocks }
}
/** True when text uses any light markdown worth rendering (plain sentences stay a plain paragraph either way). */
export const hasMarkdown = (value: string) => /[*_~`#>[\]|]|^\s*([-+]|\d+[.)])\s/m.test(value)
