import { useEffect, useState } from 'react'
import { Eye, Pencil, Plug, Plus, Send, Trash2, Webhook } from 'lucide-react'
import { Associations, Button, Empty, Loading, Modal, Notice, PageHeader, Status } from '../components/Interface'
import { Timestamp } from '../components/Timestamp'
import { defaultTemplates, destinationInput, platformLabel, previewDestination } from '../services/destinations'
import { api } from '../services/api'
import { useRecords } from '../services/useRecords'

const tokens = ['video_title', 'video_url', 'channel_name', 'published_at', 'description']
const colourHex = number => '#' + number.toString(16).padStart(6, '0')

function textWithLinks(text) {
  return text.split(/(https:\/\/www\.youtube\.com\/[^\s]*)/g).map((part, index) =>
    part.startsWith('https://www.youtube.com/') ? <a key={index} href={part} target="_blank" rel="noreferrer">{part}</a> : part)
}

function DiscordPreview({ preview }) {
  if (!preview) return null
  const embed = preview.embeds[0]
  const [heading, ...rest] = preview.content.split('\n')
  return <div className="discord-preview">
    <div className="discord-meta"><div className="discord-avatar"><Webhook aria-hidden="true" /></div><strong>ReleaseRelay</strong></div>
    <div className="discord-copy"><b>{heading.replace(/^\*\*|\*\*$/g, '')}</b>{textWithLinks(rest.join('\n') ? '\n' + rest.join('\n') : '')}</div>
    <div className="embed" style={{ borderLeftColor: colourHex(embed.color) }}>
      <strong>{embed.author.name}</strong><a href={embed.url} target="_blank" rel="noreferrer">{embed.title}</a>
      {embed.description && <p>{embed.description}</p>}
      {embed.image && <img src={embed.image.url} alt="" onError={event => { event.currentTarget.hidden = true }} />}
      <small><Timestamp value={embed.timestamp} /></small>
    </div>
  </div>
}

export function AnnouncementPreview({ preview }) {
  if (!preview) return null
  if (preview.platform !== 'telegram') return <DiscordPreview preview={preview} />
  return <div className="discord-preview telegram-preview">
    <div className="discord-meta"><div className="discord-avatar"><Send aria-hidden="true" /></div><strong>{preview.bot_name}</strong></div>
    <div className="embed telegram-message">
      {preview.thumbnail && <img src={preview.thumbnail} alt="" onError={event => { event.currentTarget.hidden = true }} />}
      <strong>{preview.heading}</strong>
      <b>{preview.title}</b>
      <p>Channel: {preview.channel}</p>
      {preview.body && <p className="discord-copy">{textWithLinks(preview.body)}</p>}
      <small className="numeric">{preview.timestamp}</small>
    </div>
    <a href={preview.url} target="_blank" rel="noreferrer" className="btn secondary">Watch on YouTube</a>
  </div>
}

function usePreview(id, platform, template, colour, includeThumbnail) {
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    const timer = setTimeout(async () => {
      try {
        const draft = await previewDestination({ id, platform, template, colour, includeThumbnail, signal: controller.signal })
        if (!controller.signal.aborted) {
          setPreview(draft)
          setError('')
        }
      } catch (err) {
        if (err.name !== 'AbortError') { setError(err.message); setPreview(null) }
      }
    }, 250)
    return () => { clearTimeout(timer); controller.abort() }
  }, [id, platform, template, colour, includeThumbnail])
  return { preview, error }
}

function DestinationForm({ item, channels, demo, onClose, onSave }) {
  const [name, setName] = useState(item?.name ?? '')
  const [platform, setPlatform] = useState(item?.platform ?? 'discord')
  const [credential, setCredential] = useState('')
  const [chat, setChat] = useState(item?.telegram_chat_id ?? '')
  const [includeThumbnail, setIncludeThumbnail] = useState(item?.include_thumbnail ?? true)
  const [silentNotifications, setSilentNotifications] = useState(item?.silent_notifications ?? false)
  const [template, setTemplate] = useState(item?.announcement_template ?? defaultTemplates[platform])
  const [colour, setColour] = useState(item?.embed_colour ?? 0xa3a3a3)
  const [enabled, setEnabled] = useState(item?.enabled ?? true)
  const [associations, setAssociations] = useState(item?.channel_ids ?? [])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const preview = usePreview(item?.id, platform, template, colour, includeThumbnail)
  const isTelegram = platform === 'telegram'
  function changePlatform(value) {
    setPlatform(value)
    setCredential('')
    setTemplate(defaultTemplates[value])
  }
  async function submit(event) {
    event.preventDefault()
    setError(''); setBusy(true)
    try {
      const data = destinationInput({ platform, name, template, colour, enabled, associations, credential,
        chat, includeThumbnail, silentNotifications }, item, demo)
      await api(item ? `/destinations/${item.id}` : '/destinations', { method: item ? 'PATCH' : 'POST', data })
      onSave(item ? 'Destination updated.' : 'Destination added.')
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <Modal title={item ? 'Edit destination' : 'Add destination'} onClose={onClose}>
    <form onSubmit={submit} className="form-stack">
      <label>Destination name<input autoFocus required maxLength={100} value={name} onChange={event => setName(event.target.value)} placeholder="Studio releases" /></label>
      {!item && <label>Platform<select value={platform} onChange={event => changePlatform(event.target.value)}>
        <option value="discord">Discord webhook</option><option value="telegram">Telegram bot</option>
      </select></label>}
      {!demo && <label>{isTelegram ? (item ? 'Replace Telegram bot token' : 'Telegram bot token') :
        (item ? 'Replace Discord webhook URL' : 'Discord webhook URL')}
        <input type="password" required={!item} autoComplete="off" maxLength={isTelegram ? 160 : 500} value={credential}
          onChange={event => setCredential(event.target.value)}
          placeholder={item?.webhook_mask || (isTelegram ? 'Token from BotFather' : 'https://discord.com/api/webhooks/…')} />
        <small>{item ? 'Leave empty to keep the saved credential.' : isTelegram ? 'Create a bot in @BotFather and paste its token.' :
          'Copy the webhook URL from Discord’s Server Settings → Integrations.'}</small></label>}
      {isTelegram && !demo && <label>Telegram chat ID or @username
        <input required maxLength={40} value={chat} onChange={event => setChat(event.target.value)} placeholder="@studio_releases" />
        <small>Use the numeric ID for private channels, groups and direct chats.</small></label>}
      <Associations label="Announce uploads from" items={channels} selected={associations} onChange={setAssociations} />
      <label>Announcement template<textarea required rows={5} maxLength={4000} value={template} onChange={event => setTemplate(event.target.value)} /></label>
      <div className="tokens" aria-label="Insert a template placeholder">{tokens.map(token =>
        <button type="button" key={token} onClick={() => setTemplate(value => `${value}{${token}}`.slice(0, 4000))}>{`{${token}}`}</button>)}</div>
      <div className="inline-fields">
        {isTelegram ? <>
          <label className="checkbox"><input type="checkbox" checked={includeThumbnail}
            onChange={event => setIncludeThumbnail(event.target.checked)} /> Include video thumbnail</label>
          <label className="checkbox"><input type="checkbox" checked={silentNotifications}
            onChange={event => setSilentNotifications(event.target.checked)} /> Silent notifications</label>
        </> : <label>Accent colour <input type="color" value={colourHex(colour)}
          onChange={event => setColour(parseInt(event.target.value.slice(1), 16))} /></label>}
        <label className="checkbox"><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} /> Enable destination</label></div>
      <h3>{platformLabel(platform)} preview</h3><Notice>{preview.error}</Notice>
      {preview.preview?.platform === platform && <AnnouncementPreview preview={preview.preview} />}
      <Notice>{error}</Notice>
      <div className="form-actions"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" busy={busy}>Save destination</Button></div>
    </form>
  </Modal>
}

function SavedPreview({ item, onClose }) {
  const result = usePreview(item.id, item.platform, item.announcement_template, item.embed_colour, item.include_thumbnail)
  return <Modal title="Announcement preview" onClose={onClose}>
    <Notice>{result.error}</Notice>{result.preview ? <AnnouncementPreview preview={result.preview} /> : !result.error && <Loading />}
  </Modal>
}

export default function Destinations({ system }) {
  const records = useRecords('/destinations', '/channels')
  const [dialog, setDialog] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  async function run(item, action) {
    setError(''); setMessage(''); setBusy(action)
    try {
      if (action === 'delete') {
        await api(`/destinations/${item.id}`, { method: 'DELETE' })
        setMessage('Destination deleted.')
      } else if (action === 'toggle') {
        const updated = await api(`/destinations/${item.id}`, { method: 'PATCH', data: { enabled: !item.enabled } })
        setMessage(updated.enabled ? 'Destination enabled.' : 'Destination disabled.')
      } else {
        const result = await api(`/destinations/${item.id}/${action}`, { method: 'POST' })
        setMessage(result.message)
      }
      setDialog(null)
    } catch (err) { setError(err.message) }
    finally { setBusy(''); records.load() }
  }
  const confirm = ['delete', 'test-announcement'].includes(dialog?.action)
  return <>
    <PageHeader title="Destinations" description="Route release announcements to Discord and Telegram.">
      {!system.demo_mode && <Button icon={Plus} variant="primary" disabled={!records.data} onClick={() => setDialog({ action: 'add' })}>Add destination</Button>}
    </PageHeader>
    <Notice>{records.error || (!confirm && error)}</Notice><Notice kind="success">{message}</Notice>
    {!records.data ? !records.error && <Loading /> : records.data[0].length ? <div className="record-grid">
      {records.data[0].map(item => <article className="panel record" key={item.id}>
        <div className="record-header"><div className="record-icon">{item.platform === 'telegram' ? <Send aria-hidden="true" /> : <Webhook aria-hidden="true" />}</div>
          <div><h2>{item.name}</h2><p className="mono">{platformLabel(item.platform)} · {item.webhook_mask}</p></div>
          <Status value={!item.enabled ? 'Disabled' : item.demo ? 'Demo' : item.blocked_reason ? 'Error' : 'Enabled'} />
        </div>
        <dl className="details"><div><dt>YouTube channels</dt><dd>{records.data[1].filter(channel => item.channel_ids.includes(channel.id)).map(channel => channel.channel_name).join(', ') || 'None assigned'}</dd></div>
          {item.telegram_chat_id && <div><dt>Telegram chat</dt><dd>{item.telegram_chat_name || item.telegram_chat_id}</dd></div>}
          {item.verified_at && !item.blocked_reason && <div><dt>Connection verified</dt><dd><Timestamp value={item.verified_at} /></dd></div>}
          <div><dt>Deliveries</dt><dd><span className="numeric">{item.delivered}</span> successful · <span className="numeric">{item.failed}</span> failed</dd></div></dl>
        <Notice>{item.blocked_reason}</Notice>
        <div className="record-actions">
          <Button icon={Plug} disabled={Boolean(busy)} onClick={() => run(item, 'test')}>Test connection</Button>
          <Button icon={Send} disabled={Boolean(busy)} onClick={() => { setError(''); setDialog({ action: 'test-announcement', item }) }}>Send test announcement</Button>
          <Button icon={Eye} onClick={() => setDialog({ action: 'preview', item })}>Preview</Button>
          <Button icon={Pencil} onClick={() => setDialog({ action: 'edit', item })}>Edit</Button>
          <Button disabled={Boolean(busy)} onClick={() => run(item, 'toggle')}>{item.enabled ? 'Disable' : 'Enable'}</Button>
          {!system.demo_mode && <Button icon={Trash2} variant="quiet" aria-label={`Delete ${item.name}`}
            onClick={() => { setError(''); setDialog({ action: 'delete', item }) }} />}
        </div>
      </article>)}
    </div> : <section className="panel"><Empty icon={Webhook} title="No destinations" detail="Add a Discord webhook or Telegram bot and link your YouTube channels.">
      {!system.demo_mode && <Button icon={Plus} variant="primary" onClick={() => setDialog({ action: 'add' })}>Add destination</Button>}
    </Empty></section>}
    {['add', 'edit'].includes(dialog?.action) && <DestinationForm item={dialog.item} demo={system.demo_mode} channels={records.data[1]} onClose={() => setDialog(null)}
      onSave={text => { setDialog(null); setMessage(text); setError(''); records.load() }} />}
    {dialog?.action === 'preview' && <SavedPreview item={dialog.item} onClose={() => setDialog(null)} />}
    {confirm && <Modal title={dialog.action === 'delete' ? 'Delete destination?' : 'Send test announcement?'} onClose={() => setDialog(null)}>
      <p className="muted">{dialog.action === 'delete' ? `ReleaseRelay will clear the saved credential and stop queued announcements for ${dialog.item.name}. Delivery history will stay in Activity.` :
        system.demo_mode ? 'This action simulates a test message.' : `This posts a labelled test message to ${dialog.item.name} on ${platformLabel(dialog.item.platform)}.`}</p>
      <Notice>{error}</Notice><div className="form-actions"><Button onClick={() => setDialog(null)}>Cancel</Button>
        <Button variant={dialog.action === 'delete' ? 'danger' : 'primary'} busy={Boolean(busy)}
          onClick={() => run(dialog.item, dialog.action)}>{dialog.action === 'delete' ? 'Delete destination' : 'Send test'}</Button></div>
    </Modal>}
  </>
}
