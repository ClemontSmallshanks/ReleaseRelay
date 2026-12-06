import { useEffect, useRef } from 'react'
import { AlertCircle, ExternalLink, Film, LoaderCircle, X } from 'lucide-react'
import { Timestamp } from './Timestamp'

export function PageHeader({ title, description, children }) {
  return <header className="page-header">
    <div><h1>{title}</h1>{description && <p>{description}</p>}</div>
    {children && <div className="actions">{children}</div>}
  </header>
}

export function Button({ icon: Icon, variant = 'secondary', busy = false, children, ...props }) {
  return <button type="button" {...props} disabled={busy || props.disabled} className={`btn ${variant}`}>
    {busy ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : Icon && <Icon aria-hidden="true" />}
    {children}
  </button>
}

export function Notice({ children, kind = 'error' }) {
  return children ? <div className={`notice ${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
    <AlertCircle aria-hidden="true" /> <span>{children}</span>
  </div> : null
}

export function Empty({ icon: Icon = Film, title, detail, children }) {
  return <div className="empty"><div className="empty-icon"><Icon aria-hidden="true" /></div>
    <strong>{title}</strong>{detail && <p>{detail}</p>}{children}
  </div>
}

export function Loading() {
  return <div className="loading" role="status"><LoaderCircle className="animate-spin" aria-hidden="true" /> Loading records…</div>
}

export function Status({ value }) {
  return <span className={`status ${value.toLowerCase()}`}><span />{value}</span>
}

export function Modal({ title, onClose, children }) {
  const dialog = useRef(null)
  useEffect(() => {
    const element = dialog.current
    if (!element.open) element.showModal()
    return () => { if (element.open) element.close() }
  }, [])
  return <dialog ref={dialog} onCancel={event => { event.preventDefault(); onClose() }} aria-labelledby="dialog-title">
    <div className="dialog-heading"><h2 id="dialog-title">{title}</h2>
      <Button icon={X} variant="quiet" onClick={onClose} aria-label="Close dialog" />
    </div>
    {children}
  </dialog>
}

export function Associations({ label, items, selected, onChange }) {
  return <fieldset>
    <legend>{label}</legend>
    {items.length === 0 ? <p className="muted small">No records available yet.</p> :
      <div className="associations">
        {items.map(item => <label className="checkbox" key={item.id}>
          <input type="checkbox" checked={selected.includes(item.id)}
            onChange={event => onChange(event.target.checked ? [...selected, item.id] : selected.filter(id => id !== item.id))} />
          <span>{item.name || item.channel_name}</span>
        </label>)}
      </div>}
  </fieldset>
}

export function Thumbnail({ video }) {
  return <div className="thumb">
    {video.thumbnail_url ? <img src={video.thumbnail_url} alt="" loading="lazy" onError={event => { event.currentTarget.hidden = true }} /> : null}
    <Film aria-hidden="true" />
  </div>
}

export function ReleaseLink({ video }) {
  return <a href={video.url} target="_blank" rel="noreferrer" className="release-link">
    <span>{video.title}</span><ExternalLink size={13} aria-hidden="true" />
  </a>
}

export function ReleaseRow({ row }) {
  return <div className="release-row">
    <Thumbnail video={row.video} />
    <div className="row-main"><ReleaseLink video={row.video} /><p>{row.destination_name} · <Timestamp value={row.delivered_at || row.created_at} /></p></div>
    <Status value={row.status} />
  </div>
}
