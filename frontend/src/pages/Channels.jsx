import { useState } from 'react'
import { Film, Pencil, Plus, RefreshCw, Trash2, Video } from 'lucide-react'
import { Associations, Button, Empty, Loading, Modal, Notice, PageHeader, ReleaseLink, Status, Thumbnail } from '../components/Interface'
import { Timestamp } from '../components/Timestamp'
import { api } from '../services/api'
import { useRecords } from '../services/useRecords'

function ChannelForm({ item, destinations, onClose, onSave }) {
  const [source, setSource] = useState('')
  const [enabled, setEnabled] = useState(item?.enabled ?? true)
  const [associations, setAssociations] = useState(item?.destination_ids ?? [])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event) {
    event.preventDefault()
    setBusy(true); setError('')
    try {
      const data = { enabled, destination_ids: associations }
      await api(item ? `/channels/${item.id}` : '/channels', {
        method: item ? 'PATCH' : 'POST', data: item ? data : { ...data, source },
      })
      onSave(item ? 'Channel updated.' : 'Channel added. Existing uploads were recorded as a baseline.')
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <Modal title={item ? 'Edit YouTube channel' : 'Add YouTube channel'} onClose={onClose}>
    <form onSubmit={submit} className="form-stack">
      {item ? <p className="muted">{item.channel_name} · {item.youtube_channel_id}</p> :
        <label>YouTube channel ID or URL<input autoFocus required maxLength={500} value={source}
          onChange={event => setSource(event.target.value)} placeholder="https://www.youtube.com/@studio" />
          <small>Use a channel ID from YouTube Studio if the handle cannot be resolved.</small></label>}
      <label className="checkbox"><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} /> Monitor this channel</label>
      <Associations label="Send announcements to" items={destinations} selected={associations} onChange={setAssociations} />
      <Notice>{error}</Notice>
      <div className="form-actions"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" busy={busy}>Save channel</Button></div>
    </form>
  </Modal>
}

function Uploads({ channel, onClose }) {
  const { data, error } = useRecords(`/channels/${channel.id}/videos`)
  return <Modal title={`Uploads · ${channel.channel_name}`} onClose={onClose}>
    <Notice>{error}</Notice>
    {!data ? !error && <Loading /> : data[0].length ? data[0].map(video => <div className="release-row" key={video.id}>
      <Thumbnail video={video} /><div className="row-main"><ReleaseLink video={video} /><p><Timestamp value={video.published_at} /></p></div>
      {video.is_baseline && <Status value="Baseline" />}
    </div>) : <Empty title="No uploads found" />}
  </Modal>
}

export default function Channels({ system }) {
  const records = useRecords('/channels', '/destinations')
  const [dialog, setDialog] = useState(null)
  const [busy, setBusy] = useState(null)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  async function run(item, action) {
    setBusy(item.id); setError(''); setMessage('')
    try {
      if (action === 'check') {
        const result = await api(`/channels/${item.id}/check`, { method: 'POST' })
        setMessage(result.errors ? 'Channel check failed. See the channel error below.' : `Check complete. ${result.discovered} uploads discovered.`)
      } else if (action === 'delete') {
        await api(`/channels/${item.id}`, { method: 'DELETE' })
        setDialog(null); setMessage('Channel deleted.')
      } else {
        await api(`/channels/${item.id}`, { method: 'PATCH', data: { enabled: !item.enabled } })
        setMessage(item.enabled ? 'Channel paused.' : 'Channel resumed.')
      }
      await records.load()
    } catch (err) { setError(err.message) }
    finally { setBusy(null) }
  }
  function saved(text) { setDialog(null); setMessage(text); setError(''); records.load() }
  return <>
    <PageHeader title="YouTube Channels" description="Manage the feeds ReleaseRelay monitors for new releases.">
      {!system.demo_mode && <Button icon={Plus} variant="primary" disabled={!records.data} onClick={() => setDialog({ action: 'add' })}>Add channel</Button>}
    </PageHeader>
    <Notice>{records.error || (dialog?.action !== 'delete' && error)}</Notice><Notice kind="success">{message}</Notice>
    {!records.data ? !records.error && <Loading /> : records.data[0].length ? <div className="record-grid">
      {records.data[0].map(channel => <article className="panel record" key={channel.id}>
        <div className="record-header"><div className="record-icon"><Video aria-hidden="true" /></div>
          <div><h2><a href={channel.channel_url} target="_blank" rel="noreferrer">{channel.channel_name}</a></h2>
            <p className="mono">{channel.youtube_channel_id}</p></div>
          <Status value={channel.demo ? 'Demo' : !channel.enabled ? 'Paused' : channel.last_error ? 'Error' : 'Active'} />
        </div>
        <dl className="details"><div><dt>Last checked</dt><dd><Timestamp value={channel.last_checked_at} /></dd></div>
          <div><dt>Destinations</dt><dd>{records.data[1].filter(item => channel.destination_ids.includes(item.id)).map(item => item.name).join(', ') || 'None assigned'}</dd></div>
        </dl>
        <Notice>{channel.last_error}</Notice>
        <div className="record-actions">
          {!system.demo_mode && <Button icon={RefreshCw} busy={busy === channel.id} disabled={busy !== null || !channel.enabled}
            onClick={() => run(channel, 'check')}>Check now</Button>}
          <Button icon={Film} onClick={() => setDialog({ action: 'uploads', item: channel })}>Uploads</Button>
          <Button icon={Pencil} onClick={() => setDialog({ action: 'edit', item: channel })}>Edit</Button>
          <Button disabled={busy !== null} onClick={() => run(channel, 'toggle')}>{channel.enabled ? 'Pause' : 'Resume'}</Button>
          {!system.demo_mode && <Button icon={Trash2} variant="quiet" aria-label={`Delete ${channel.channel_name}`}
            onClick={() => { setError(''); setDialog({ action: 'delete', item: channel }) }} />}
        </div>
      </article>)}
    </div> : <section className="panel"><Empty icon={Video} title="No YouTube channels" detail="Add a channel to initialize its upload history.">
      {!system.demo_mode && <Button icon={Plus} variant="primary" onClick={() => setDialog({ action: 'add' })}>Add channel</Button>}
    </Empty></section>}
    {['add', 'edit'].includes(dialog?.action) && <ChannelForm item={dialog.item} destinations={records.data[1]} onClose={() => setDialog(null)} onSave={saved} />}
    {dialog?.action === 'uploads' && <Uploads channel={dialog.item} onClose={() => setDialog(null)} />}
    {dialog?.action === 'delete' && <Modal title="Delete YouTube channel?" onClose={() => setDialog(null)}>
      <p className="muted">Monitoring and queued announcements for {dialog.item.channel_name} will stop. Delivery history will stay in Activity.</p>
      <Notice>{error}</Notice><div className="form-actions"><Button onClick={() => setDialog(null)}>Cancel</Button>
        <Button variant="danger" busy={busy !== null} onClick={() => run(dialog.item, 'delete')}>Delete channel</Button></div>
    </Modal>}
  </>
}
