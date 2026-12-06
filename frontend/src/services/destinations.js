import { api } from './api.js'

export const platformLabel = platform => platform === 'telegram' ? 'Telegram' : 'Discord'

export const defaultTemplates = {
  discord: 'A new release from {channel_name} is here!\n\n{video_title}\n\nWatch now: {video_url}',
  telegram: '{description}',
}

export function destinationInput(form, item, demo) {
  const data = {
    name: form.name, announcement_template: form.template,
    enabled: form.enabled, channel_ids: form.associations,
  }
  if (!item) data.platform = form.platform
  if (form.platform === 'telegram') {
    data.include_thumbnail = form.includeThumbnail
    data.silent_notifications = form.silentNotifications
    if (!demo) {
      const chat = form.chat.trim()
      if (!item || chat !== item.telegram_chat_id) data.telegram_chat_id = chat
      if (!item || form.credential.trim()) data.telegram_bot_token = form.credential.trim()
    }
  } else {
    data.embed_colour = form.colour
    if (!demo && (!item || form.credential.trim())) data.webhook_url = form.credential.trim()
  }
  return data
}

export function previewDestination({ id, platform, template, colour, includeThumbnail, videoId, signal }) {
  const path = id ? `/destinations/${id}/preview` : '/destinations/preview'
  const data = { platform, announcement_template: template }
  if (platform === 'telegram') data.include_thumbnail = includeThumbnail
  else data.embed_colour = colour
  if (videoId) data.video_id = videoId
  return api(path, { method: 'POST', data, signal })
}
