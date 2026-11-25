import { useEffect, useState } from 'react'
import { fileDetail, safeViewURL, type FileContent, type FilePreview as Preview, type WorkspaceStore } from '../lib/workspace'
import { DocOr } from './RichText'
import { plainMessage } from '../lib/text'
const typeIcon = (preview: Pick<Preview, 'kind'>) => preview.kind === 'image' ? '🖼' : preview.kind === 'pdf' ? '📄' : preview.kind === 'doc' ? '📝' : '📎'
/** File chip header: icon, name (two lines at most) and a muted type and size. */
export function FileHeader({ preview }: { preview: Preview }) {
  return <div className="file-header"><span aria-hidden="true" className="file-icon">{typeIcon(preview)}</span>
    <div className="file-title"><span className="file-name">{preview.name}</span><span className="task-card-meta">{fileDetail(preview)}</span></div></div>
}
/** A card-only preview. Bytes, text and tree are rendered here and nowhere else: no log, storage, model, memory or sync. */
export function FilePreview({ preview, store, onClose }: { preview: Preview; store?: WorkspaceStore; onClose?: () => void }) {
  const [content, setContent] = useState<FileContent | null>(null)
  const [error, setError] = useState('')
  const [url, setUrl] = useState('')
  const open = safeViewURL(preview.openUrl)
  const needsContent = preview.kind !== 'other'
  useEffect(() => {
    let live = true, made = ''
    setContent(null); setError(''); setUrl('')
    if (!needsContent || !store) return
    store.previewContent(preview.previewId).then(value => {
      if (!live) return
      if (value.kind !== 'doc') { made = URL.createObjectURL(value.blob); setUrl(made) }
      setContent(value)
    }, err => { if (live) setError(plainMessage(err, 'Orbit could not show this preview.')) })
    return () => { live = false; if (made) URL.revokeObjectURL(made) }
  }, [preview.previewId, needsContent, store])
  const loading = needsContent && !content && !error
  return <div className="file-preview" data-kind={preview.kind}>
    <FileHeader preview={preview} />
    {onClose && <button className="file-close" aria-label={`Close preview of ${preview.name}`} onClick={onClose}>Close preview</button>}
    {loading && <progress aria-label={`Loading ${preview.name}`} />}
    {error && <p className="orbit-error" role="alert">{error}</p>}
    {content?.kind === 'image' && url && <img className="file-image" src={url} alt={preview.name} />}
    {content?.kind === 'pdf' && url && <object className="file-pdf" data={url} type="application/pdf" aria-label={preview.name}><p className="task-card-meta">This browser can’t show PDFs here.{open ? ' Use the link below to open it in Google.' : ''}</p></object>}
    {content?.kind === 'doc' && <div className="file-doc"><p className="task-card-meta">Untrusted file content, shown as text.</p><DocOr doc={content.doc} text={null} className="mail-body" />{content.truncated && <p className="task-card-meta">Showing the start of the file.</p>}</div>}
    {preview.kind === 'other' && <p className="task-card-meta">Orbit can’t show this type of file here.</p>}
    {open && <a className="file-open" href={open} target="_blank" rel="noopener noreferrer">{preview.source === 'gmail' ? 'Open in Gmail' : 'Open in Google Drive'} ↗</a>}
  </div>
}
