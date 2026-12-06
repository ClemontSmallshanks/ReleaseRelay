import { useState } from 'react'
import { FlaskConical, Play, Repeat2, Save } from 'lucide-react'
import { Button, Notice, PageHeader } from '../components/Interface'
import { api } from '../services/api'
import { previewDestination } from '../services/destinations'
import { AnnouncementPreview } from './Destinations'

export default function Settings({ system, setSystem }) {
  const [interval, setIntervalValue] = useState(system.poll_interval)
  const [limit, setLimit] = useState(system.retry_limit)
  const [automatic, setAutomatic] = useState(system.automatic)
  const [demo, setDemo] = useState(system.demo_mode)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [title, setTitle] = useState('The Last Signal — Official Short Film')
  const [outcome, setOutcome] = useState('delivered')
  const [failurePlatform, setFailurePlatform] = useState('telegram')
  const [previews, setPreviews] = useState([])
  async function save(event) {
    event.preventDefault()
    setBusy(true); setError(''); setMessage('')
    try {
      setSystem(await api('/settings', { method: 'PATCH', data: {
        poll_interval: Number(interval), retry_limit: Number(limit), automatic, demo_mode: demo,
      } }))
      setMessage('Settings saved.')
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  async function simulate(repeat) {
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await api('/demo/simulate-upload', { method: 'POST', data: repeat ? { repeat_last: true } : { title, outcome, failure_platform: failurePlatform } })
      const destinations = await api('/destinations')
      setPreviews(await Promise.all(destinations.map(item => previewDestination({
        id: item.id, platform: item.platform, template: item.announcement_template,
        colour: item.embed_colour, includeThumbnail: item.include_thumbnail, videoId: result.video.id,
      }))))
      setMessage(`${result.discovered} uploads discovered and ${result.queued} delivery records created. See Activity for the results.`)
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <>
    <PageHeader title="Settings" description="Configure monitoring, retry policies and demo mode." />
    <Notice>{error}</Notice><Notice kind="success">{message}</Notice>
    <div className="settings-grid">
      <section className="panel">
        <div className="section-heading"><h2>Monitoring settings</h2></div>
        <form className="form-stack panel-form" onSubmit={save}>
          <div className="field-columns">
            <label>Poll interval (seconds)<input type="number" required min={30} max={86400} value={interval}
              onChange={event => setIntervalValue(event.target.value)} /><small>From 30 seconds to 24 hours.</small></label>
            <label>Automatic retries<input type="number" required min={0} max={5} value={limit}
              onChange={event => setLimit(event.target.value)} /><small>Up to 5 retries after the first attempt.</small></label>
          </div>
          <label className="checkbox"><input type="checkbox" checked={automatic} onChange={event => setAutomatic(event.target.checked)} />
            Check YouTube automatically</label>
          <label className="checkbox"><input type="checkbox" checked={demo} onChange={event => setDemo(event.target.checked)} />
            Enable demo mode</label>
          <p className="muted small">Demo mode suspends production checks and deliveries and uses a separate database.</p>
          <div className="form-actions"><Button type="submit" variant="primary" icon={Save} busy={busy}>Save settings</Button></div>
        </form>
      </section>
      <section className="panel">
        <div className="section-heading"><h2>System information</h2></div>
        <dl className="system-list">
          <div><dt>ReleaseRelay</dt><dd>{system.version}</dd></div>
          <div><dt>Python</dt><dd>{system.python}</dd></div>
          <div><dt>Database</dt><dd>{system.database}</dd></div>
          <div><dt>Workspace</dt><dd>{system.demo_mode ? 'Demo' : 'Production'}</dd></div>
        </dl>
      </section>
    </div>
    {system.demo_mode && <section className="panel">
      <div className="section-heading"><h2><FlaskConical size={19} aria-hidden="true" /> Demo workspace</h2>
        <a className="text-link" href="#/activity">View activity</a></div>
      <form className="form-stack panel-form" onSubmit={event => { event.preventDefault(); simulate(false) }}>
        <div className="field-columns">
          <label>Video title<input required maxLength={180} value={title} onChange={event => setTitle(event.target.value)} /></label>
          <label>Simulated result<select value={outcome} onChange={event => setOutcome(event.target.value)}>
            <option value="delivered">Successful delivery</option><option value="retry">Rate limited, then retry</option><option value="failed">Failed delivery</option>
          </select></label>
        </div>
        {outcome !== 'delivered' && <label>Apply simulated failure to
          <select value={failurePlatform} onChange={event => setFailurePlatform(event.target.value)}>
            <option value="telegram">Telegram</option><option value="discord">Discord</option>
          </select>
        </label>}
        <div className="actions"><Button icon={Play} type="submit" variant="primary" busy={busy}>Simulate upload</Button>
          <Button icon={Repeat2} disabled={busy} onClick={() => simulate(true)}>Repeat last upload</Button></div>
        {previews.map(preview => <AnnouncementPreview key={preview.platform} preview={preview} />)}
      </form>
    </section>}
  </>
}
