import { Fragment, useMemo, useState, type MouseEvent, type ReactNode } from 'react'
import { RICH, linkHost, parseLight, safeUrl, type Block, type Doc, type Inline } from '../lib/rich-text'

/**
 * Renders the rich text tree (spec: .kiro/specs/rich-text §6). Only the tree is rendered: no HTML, styles or attributes
 * from content, nothing loaded from the network. Links open through `open`, which each card wires to its integration's
 * safe-URL check; without one, a link opens in a new tab only if it passes `safeUrl`.
 */
type Open = (url: string) => void
const L = RICH.labels
export const defaultOpen: Open = url => { const safe = safeUrl(url); if (safe) window.open(safe, '_blank', 'noopener,noreferrer') }
const DOMAIN = /^(?:https?:\/\/)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)\/?$/i
function Link({ url, children, label, open }: { url: string; children: ReactNode; label: string; open: Open }) {
  const host = linkHost(url)
  const claimed = DOMAIN.exec(label.trim())?.[1]?.toLowerCase()
  const mismatch = !!claimed && !!host && claimed !== host && !host.endsWith('.' + claimed)
  const click = (event: MouseEvent) => { event.preventDefault(); open(url) }
  return <a className="rt-link" href={url} onClick={click} rel="noopener noreferrer" title={L.opensHost.replace('{host}', host)}>{children}{mismatch && <span className="rt-host"> ({host})</span>}</a>
}
const plain = (items: Inline[]): string => items.map(item => item.type === 'text' ? item.t : item.type === 'link' ? plain(item.inlines) : item.type === 'mention' ? item.label : ' ').join('')
export function Inlines({ items, open }: { items: Inline[]; open: Open }) {
  return <>{items.map((item, index) => {
    if (item.type === 'break') return <br key={index} />
    if (item.type === 'mention') return item.url && safeUrl(item.url)
      ? <Link key={index} url={item.url} label={item.label} open={open}><span className={`rt-mention rt-mention-${item.kind}`}>{item.label}</span></Link>
      : <span key={index} className={`rt-mention rt-mention-${item.kind}`}>{item.label}</span>
    if (item.type === 'link') return safeUrl(item.url) ? <Link key={index} url={item.url} label={plain(item.inlines)} open={open}><Inlines items={item.inlines} open={open} /></Link> : <Inlines key={index} items={item.inlines} open={open} />
    let node: ReactNode = item.t
    for (const mark of item.marks ?? []) node = mark === 'bold' ? <strong>{node}</strong> : mark === 'italic' ? <em>{node}</em> : mark === 'strike' ? <s>{node}</s> : mark === 'underline' ? <u>{node}</u> : <code className="rt-code-inline">{node}</code>
    return <Fragment key={index}>{node}</Fragment>
  })}</>
}
function jsonLine(line: string): ReactNode[] {
  const parts: ReactNode[] = []
  const pattern = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g
  let last = 0, match: RegExpExecArray | null
  while ((match = pattern.exec(line))) {
    if (match.index > last) parts.push(line.slice(last, match.index))
    if (match[1]) parts.push(<span key={match.index} className={match[2] ? 'rt-json-key' : 'rt-json-string'}>{match[1]}</span>, match[2] ?? '')
    else if (match[3]) parts.push(<span key={match.index} className="rt-json-literal">{match[3]}</span>)
    else parts.push(<span key={match.index} className="rt-json-number">{match[4]}</span>)
    last = pattern.lastIndex
  }
  if (last < line.length) parts.push(line.slice(last))
  return parts
}
/** Code, diffs, logs and JSON: mono in an inset, sideways scroll inside the block only, Copy, optional line numbers. */
export function CodeBlock({ text, language, lines = false, more }: { text: string; language?: string; lines?: boolean; more?: number }) {
  const [copied, setCopied] = useState(false)
  const rows = useMemo(() => text.replace(/\n$/, '').split('\n'), [text])
  const kind = language === 'diff' || language === 'patch' ? 'diff' : language === 'json' ? 'json' : language === 'log' ? 'log' : 'code'
  const copy = () => { void navigator.clipboard?.writeText(text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) }).catch(() => {}) }
  return <div className={`rt-code rt-code-${kind}`}>
    <div className="rt-code-bar"><span className="rt-code-lang">{language || ''}</span><button type="button" className="quiet rt-copy" onClick={copy}>{copied ? L.copied : L.copy}</button></div>
    <pre className="rt-code-body"><code>{rows.map((row, index) => <span key={index} className={`rt-line${kind === 'diff' ? row.startsWith('+') && !row.startsWith('+++') ? ' rt-add' : row.startsWith('-') && !row.startsWith('---') ? ' rt-del' : row.startsWith('@@') ? ' rt-hunk' : '' : ''}`}>
      {lines && <span className="rt-line-no" aria-hidden="true">{index + 1}</span>}{kind === 'json' ? jsonLine(row) : row}{'\n'}</span>)}</code></pre>
    {!!more && <p className="rt-more">{L.moreLines.replace('{count}', String(more))}</p>}
  </div>
}
function Blocks({ blocks, open }: { blocks: Block[]; open: Open }) {
  return <>{blocks.map((block, index) => <BlockView key={index} block={block} open={open} />)}</>
}
function BlockView({ block, open }: { block: Block; open: Open }) {
  switch (block.type) {
    case 'heading': { const level = Math.min(3, Math.max(1, Math.trunc(Number(block.level)) || 1)), Tag = (['h3', 'h4', 'h5'] as const)[level - 1]; return <Tag className={`rt-h rt-h${level}`}><Inlines items={block.inlines} open={open} /></Tag> }
    case 'paragraph': return <p className="rt-p"><Inlines items={block.inlines} open={open} /></p>
    case 'list': {
      const tasks = block.items.some(item => item.checked !== undefined)
      const items = block.items.map((item, index) => <li key={index} className={item.checked !== undefined ? 'rt-task' : undefined}>
        {item.checked !== undefined && <input type="checkbox" checked={item.checked} disabled readOnly aria-label={item.checked ? 'Done' : 'Not done'} />}
        <div className="rt-li"><Blocks blocks={item.blocks} open={open} /></div></li>)
      return block.ordered ? <ol className="rt-list" start={block.start}>{items}</ol> : <ul className={`rt-list${tasks ? ' rt-tasks' : ''}`}>{items}</ul>
    }
    case 'quote': return <blockquote className="rt-quote"><Blocks blocks={block.blocks} open={open} /></blockquote>
    case 'callout': return <div className={`rt-callout rt-tone-${block.tone}`} role="note"><span className="rt-callout-icon" aria-hidden="true">{block.tone === 'alert' ? '!' : block.tone === 'warn' ? '△' : block.tone === 'ok' ? '✓' : 'i'}</span><div><Blocks blocks={block.blocks} open={open} /></div></div>
    case 'details': return <details className="rt-details"><summary><Inlines items={block.summary} open={open} /></summary><div className="rt-details-body"><Blocks blocks={block.blocks} open={open} /></div></details>
    case 'code': return <CodeBlock text={block.text} language={block.language} lines={block.lines} />
    case 'table': return <div className="rt-table-wrap"><table className="rt-table">
      {block.header.length > 0 && <thead><tr>{block.header.map((cell, index) => <th key={index} style={{ textAlign: block.align?.[index] ?? undefined }}><Inlines items={cell} open={open} /></th>)}</tr></thead>}
      <tbody>{block.rows.map((row, rowIndex) => <tr key={rowIndex}>{row.map((cell, index) => <td key={index} style={{ textAlign: block.align?.[index] ?? undefined }}><Inlines items={cell} open={open} /></td>)}</tr>)}</tbody></table></div>
    case 'rule': return <hr className="rt-rule" />
    case 'columns': return <div className="rt-columns">{block.columns.map((column, index) => <div key={index} className="rt-column"><Blocks blocks={column} open={open} /></div>)}</div>
    case 'ref': {
      const label = block.kind === 'image' ? `${block.title} · ${L.imageNotLoaded}` : block.title
      const icon = block.kind === 'page' ? '▤' : block.kind === 'database' ? '▦' : block.kind === 'image' ? '▨' : block.kind === 'embed' ? '◫' : '⎙'
      const host = block.url ? linkHost(block.url) : ''
      const body = <><span className="rt-ref-icon" aria-hidden="true">{icon}</span><span className="rt-ref-kind">{L.refKinds[block.kind]}</span><span className="rt-ref-title">{label}</span>{block.kind === 'image' && host && <span className="rt-host">{host}</span>}</>
      return block.url && block.kind !== 'image' && safeUrl(block.url) ? <Link url={block.url} label={block.title} open={open}><span className={`rt-ref rt-ref-${block.kind}`}>{body}</span></Link> : <span className={`rt-ref rt-ref-${block.kind}`}>{body}</span>
    }
  }
}
/** A whole document. `moreHint` names where the rest lives ("Open in Notion") when the backend cut it. */
export function RichText({ doc, open = defaultOpen, moreHint }: { doc: Doc; open?: Open; moreHint?: string }) {
  const cut = (doc.truncated?.blocks ?? 0) + (doc.truncated?.chars ? 1 : 0)
  return <div className="rt">
    <Blocks blocks={doc.blocks} open={open} />
    {cut > 0 && <p className="rt-more">{L.more.replace('{count}', doc.truncated?.blocks ? `${doc.truncated.blocks} blocks` : `${doc.truncated?.chars ?? 0} characters`)}{moreHint ? ` · ${moreHint}` : ''}</p>}
  </div>
}
/** Model-written text (notes, replies) with the light markdown subset. */
export function LightText({ text, open = defaultOpen }: { text: string; open?: Open }) {
  const doc = useMemo(() => parseLight(text), [text])
  return <RichText doc={doc} open={open} />
}
/** Renders `doc` when the backend sent one, otherwise the raw text as before (older backends, plain content). */
export function DocOr({ doc, text, open, moreHint, className = 'notion-body' }: { doc?: Doc | null; text?: string | null; open?: Open; moreHint?: string; className?: string }) {
  if (doc && Array.isArray(doc.blocks)) return <RichText doc={doc} open={open} moreHint={moreHint} />
  return text ? <pre className={className}>{text}</pre> : null
}
