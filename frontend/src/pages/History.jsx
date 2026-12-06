import { useCallback, useEffect, useState } from 'react'
import { Activity, ChevronLeft, ChevronRight, Download, RotateCcw, Search } from 'lucide-react'
import { Button, Empty, Loading, Modal, Notice, PageHeader, ReleaseLink, Status, Thumbnail } from '../components/Interface'
import { Timestamp } from '../components/Timestamp'
import { activityCsv, api, queryString } from '../services/api'
import { platformLabel } from '../services/destinations'
import { useRecords } from '../services/useRecords'

const statuses = ['pending', 'processing', 'delivered', 'retrying', 'failed', 'uncertain']
const pageSize = 25

export default function History() {
  const { data: options, error: optionsError } = useRecords('/channels?include_archived=true', '/destinations?include_archived=true')
  const [filters, setFilters] = useState({ search: '', channel_id: '', destination_id: '', status: '', platform: '' })
  const [offset, setOffset] = useState(0)
  const [history, setHistory] = useState(null)
  const [selection, setSelection] = useState(null)
  const [busy, setBusy] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')
  const [message, setMessage] = useState('')
  const query = queryString({ ...filters, offset, limit: pageSize })
  const load = useCallback(async signal => {
    try { setHistory(await api(`/deliveries?${query}`, { signal })); setError('') }
    catch (err) { if (err.name !== 'AbortError') setError(err.message) }
  }, [query])
  useEffect(() => {
    const controller = new AbortController()
    const initial = setTimeout(() => load(controller.signal), 180)
    const timer = setInterval(() => load(controller.signal), 8000)
    return () => { clearTimeout(initial); clearInterval(timer); controller.abort() }
  }, [load])
  function filter(key, value) {
    setOffset(0); setFilters(current => ({ ...current, [key]: value }))
  }
  async function retry(row) {
    setBusy(true); setActionError(''); setMessage('')
    try {
      const updated = await api(`/deliveries/${row.id}/retry`, { method: 'POST',
        data: { acknowledge_uncertain: row.status === 'uncertain' } })
      setSelection(null)
      setMessage(`Retry recorded. Delivery status is ${updated.status}.`)
      await load()
    } catch (err) { setActionError(err.message) }
    finally { setBusy(false) }
  }
  async function downloadCsv() {
    setExporting(true); setActionError('')
    try {
      const csv = await activityCsv(filters)
      const url = URL.createObjectURL(csv)
      const link = document.createElement('a')
      link.href = url
      link.download = 'releaserelay-activity.csv'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (err) { setActionError(err.message) }
    finally { setExporting(false) }
  }
  return <>
    <PageHeader title="Activity" description="Review release deliveries, failures and retry attempts.">
      <Button icon={Download} busy={exporting} onClick={downloadCsv}>Export CSV</Button>
    </PageHeader>
    <Notice>{optionsError || error || (!selection && actionError)}</Notice><Notice kind="success">{message}</Notice>
    <section className="panel">
      <div className="filters">
        <label className="search"><Search aria-hidden="true" /><input aria-label="Search deliveries" placeholder="Search deliveries" maxLength={150} value={filters.search}
          onChange={event => filter('search', event.target.value)} /></label>
        <select aria-label="Filter by YouTube channel" value={filters.channel_id} onChange={event => filter('channel_id', event.target.value)}>
          <option value="">All channels</option>{options?.[0].map(item => <option key={item.id} value={item.id}>{item.channel_name}{item.archived_at ? ' (removed)' : ''}</option>)}</select>
        <select aria-label="Filter by destination" value={filters.destination_id} onChange={event => filter('destination_id', event.target.value)}>
          <option value="">All destinations</option>{options?.[1].map(item => <option key={item.id} value={item.id}>{item.name}{item.archived_at ? ' (removed)' : ''}</option>)}</select>
        <select aria-label="Filter by status" value={filters.status} onChange={event => filter('status', event.target.value)}>
          <option value="">All statuses</option>{statuses.map(status => <option key={status} value={status}>{status[0].toUpperCase() + status.slice(1)}</option>)}</select>
        <select aria-label="Filter by platform" value={filters.platform} onChange={event => filter('platform', event.target.value)}>
          <option value="">All platforms</option><option value="discord">Discord</option><option value="telegram">Telegram</option>
        </select>
      </div>
      {!history ? !error && <Loading /> : !history.items.length ? <Empty icon={Activity} title="No matching deliveries" detail="New announcements or simulated releases will appear here." /> :
        <div className="table-wrap"><table>
          <thead><tr><th>Release</th><th>Destination</th><th>Status</th><th>Attempts</th><th>Timestamp</th><th>Action</th></tr></thead>
          <tbody>{history.items.map(row => <tr key={row.id}>
            <td><div className="table-release"><Thumbnail video={row.video} /><div><ReleaseLink video={row.video} /><p>{row.channel_name}</p></div></div></td>
            <td>{row.destination_name}<p className="muted">{platformLabel(row.platform)}</p></td>
            <td><Status value={row.status} />{row.error_message && <p className="error-detail">{row.error_message}</p>}
              {row.next_retry_at && <p className="error-detail">Next retry <Timestamp value={row.next_retry_at} /></p>}</td>
            <td className="numeric">{row.attempts}</td><td><Timestamp value={row.delivered_at || row.last_attempt_at || row.created_at} /></td>
            <td>{row.can_retry && <Button icon={RotateCcw} disabled={busy} onClick={() => {
              if (row.status === 'uncertain') { setActionError(''); setSelection(row) } else retry(row)
            }}>Retry</Button>}</td>
          </tr>)}</tbody>
        </table></div>}
      {history?.total > 0 && <div className="pagination">
        <span className="numeric">{offset + 1}–{Math.min(offset + pageSize, history.total)} of {history.total}</span>
        <div className="actions"><Button icon={ChevronLeft} aria-label="Previous page" disabled={!offset} onClick={() => setOffset(offset - pageSize)} />
          <Button icon={ChevronRight} aria-label="Next page" disabled={offset + pageSize >= history.total} onClick={() => setOffset(offset + pageSize)} /></div>
      </div>}
    </section>
    {selection && <Modal title="Retry uncertain delivery?" onClose={() => setSelection(null)}>
      <p className="muted">{platformLabel(selection.platform)} may already have posted {selection.video.title}. Check {selection.destination_name} before retrying to avoid a duplicate announcement.</p>
      <Notice>{actionError}</Notice><div className="form-actions"><Button onClick={() => setSelection(null)}>Cancel</Button>
        <Button variant="danger" icon={RotateCcw} busy={busy} onClick={() => retry(selection)}>Retry anyway</Button></div>
    </Modal>}
  </>
}
