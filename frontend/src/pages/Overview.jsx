import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertTriangle, ArrowRight, Film, RefreshCw } from 'lucide-react'
import { api } from '../services/api'
import { Button, Empty, Loading, Notice, PageHeader, ReleaseRow, Status } from '../components/Interface'
import { Timestamp } from '../components/Timestamp'

export default function Overview() {
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const checkButton = useRef(null)
  const load = useCallback(async signal => {
    try { setData(await api('/dashboard', { signal })); setError('') }
    catch (err) { if (err.name !== 'AbortError') setError(err.message) }
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal)
    const timer = setInterval(() => load(controller.signal), 10000)
    return () => { clearInterval(timer); controller.abort() }
  }, [load])
  useEffect(() => {
    function onKeyDown(event) {
      if (event.key.toLowerCase() !== 'r' || event.defaultPrevented || event.repeat || event.isComposing ||
          event.altKey || event.ctrlKey || event.metaKey) return
      if (event.composedPath().some(node => node.isContentEditable ||
          node.matches?.('input, textarea, select, [role="textbox"]')) || document.querySelector('dialog[open]')) return

      const button = checkButton.current
      if (!button || button.disabled) return
      event.preventDefault()
      button.click()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])
  async function check() {
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await api('/scheduler/check', { method: 'POST' })
      await load()
      setMessage(`Checked ${result.checked} channels. ${result.discovered} uploads discovered, ${result.queued} deliveries created${result.errors ? `, ${result.errors} checks failed` : ''}.`)
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  const metrics = [['delivered', 'Delivered'], ['failed', 'Failed'], ['pending', 'Pending']]
  const scheduler = data?.scheduler
  const checking = busy || scheduler?.running
  const active = scheduler?.automatic && !scheduler.demo_mode
  const monitoring = checking ? 'Checking…' : scheduler?.demo_mode ? 'Demo mode' :
    active ? 'Monitoring active' : scheduler ? 'Monitoring paused' : error ? 'Monitoring unavailable' : 'Loading monitoring…'
  const setup = data && <span className="setup-summary">
    <a href="#/channels"><span className="numeric">{data.channels}</span> active {data.channels === 1 ? 'channel' : 'channels'}</a>
    <span aria-hidden="true">·</span>
    <a href="#/destinations">
      <span className="numeric">{data.destinations}</span> {data.destinations === 1 ? 'destination' : 'destinations'}
      <span> (<span className="numeric">{data.discord_destinations}</span> Discord, <span className="numeric">{data.telegram_destinations}</span> Telegram)</span>
    </a>
  </span>
  return <>
    <PageHeader title="Overview" description={setup} />
    <section className="monitor-bar" aria-label="Release monitoring">
      <div className="monitor-summary">
        <span className={`monitor-state${checking || active ? ' is-active' : ''}`} role="status">{monitoring}</span>
        <div className="monitor-timing">
          <span className="monitor-detail"><span title="Last successful check">Last check</span> <Timestamp value={data?.last_successful_check} /></span>
          <span className="monitor-detail">Next <Timestamp value={scheduler?.next_check_at} /></span>
        </div>
      </div>
      <Button ref={checkButton} icon={RefreshCw} variant="primary" busy={busy} onClick={check} aria-keyshortcuts="R">
        Check now <kbd aria-hidden="true">R</kbd>
      </Button>
    </section>
    <Notice>{error}</Notice><Notice kind="success">{message}</Notice>
    {!data ? !error && <Loading /> : <>
      <dl className="stat-strip" aria-label="Delivery totals">
        {metrics.map(([key, label]) => <div className="stat" key={key}>
          <dt>{label}</dt>
          <dd className={`stat-number ${data[key] === 0 ? 'zero' : key}`}>{data[key].toLocaleString()}</dd>
        </div>)}
      </dl>
      <section className="overview-announcements">
        <div className="section-heading"><h2>Recent announcements</h2><a className="text-link" href="#/activity">View activity <ArrowRight size={15} /></a></div>
        {data.recent_announcements.length ? data.recent_announcements.map(row => <ReleaseRow key={row.id} row={row} />) :
          <Empty icon={Film} title="No announcements yet" detail="New deliveries will appear here after a successful post." />}
      </section>
      <section className="overview-errors">
        <div className="section-heading"><h2>Recent errors</h2></div>
        {data.recent_errors.map(row => <div className="error-row" key={row.id}><Status value={row.status} />
          <div><strong>{row.video.title} · {row.destination_name}</strong><p>{row.error_message}</p></div></div>)}
        {data.channel_errors.map(channel => <div className="error-row" key={channel.id}><AlertTriangle size={17} />
          <div><strong>{channel.channel_name}</strong><p>{channel.last_error}</p></div></div>)}
        {!data.recent_errors.length && !data.channel_errors.length && <p className="panel-note muted">No recent errors.</p>}
      </section>
    </>}
  </>
}
