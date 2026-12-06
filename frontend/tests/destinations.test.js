import assert from 'node:assert/strict'
import test from 'node:test'
import { destinationInput, previewDestination } from '../src/services/destinations.js'
import { api, activityCsv } from '../src/services/api.js'

const form = {
  platform: 'telegram', name: 'Studio', template: '{description}', enabled: true, associations: [7],
  credential: ' fake-token ', chat: ' @studio ', includeThumbnail: false, silentNotifications: true, colour: 12,
}

test('Telegram creation sends its own fields and trims credentials', () => {
  assert.deepEqual(destinationInput(form, null, false), {
    platform: 'telegram', name: 'Studio', announcement_template: '{description}', enabled: true, channel_ids: [7],
    include_thumbnail: false, silent_notifications: true, telegram_bot_token: 'fake-token', telegram_chat_id: '@studio',
  })
})

test('Editing a masked Telegram destination leaves saved credentials alone', () => {
  const saved = { platform: 'telegram', telegram_chat_id: '@studio' }
  const edited = destinationInput({ ...form, credential: '' }, saved, false)
  assert.equal(edited.telegram_bot_token, undefined)
  assert.equal(edited.telegram_chat_id, undefined)
  assert.equal(edited.include_thumbnail, false)
  assert.equal(destinationInput(form, saved, true).telegram_bot_token, undefined)
  assert.equal(destinationInput({ ...form, chat: '-1001234567890' }, saved, false).telegram_chat_id, '-1001234567890')
})

test('Discord creation preserves webhook and colour fields', () => {
  const data = destinationInput({ ...form, platform: 'discord' }, null, false)
  assert.equal(data.webhook_url, 'fake-token')
  assert.equal(data.embed_colour, 12)
  assert.equal(data.telegram_bot_token, undefined)
})

test('Telegram previews and platform exports keep the active workspace and omit credentials', async t => {
  const calls = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (url === '/api/settings') return Response.json({ demo_mode: true })
    calls.push({ url, headers: options.headers, data: options.body ? JSON.parse(options.body) : undefined })
    if (url.includes('/export')) return new Response('Platform\ntelegram\n', { headers: { 'Content-Type': 'text/csv' } })
    return Response.json({ platform: 'telegram', thumbnail: null, bot_name: 'Studio Bot' })
  })
  await api('/settings')
  const preview = await previewDestination({
    id: 5, platform: 'telegram', template: form.template, includeThumbnail: false, videoId: 42,
  })
  assert.equal(preview.bot_name, 'Studio Bot')
  assert.match(await (await activityCsv({ platform: 'telegram', status: 'delivered' })).text(), /telegram/)
  assert.deepEqual(calls, [
    { url: '/api/destinations/5/preview',
      headers: { 'Content-Type': 'application/json', 'X-ReleaseRelay-Workspace': 'demo' },
      data: { platform: 'telegram', announcement_template: '{description}', include_thumbnail: false, video_id: 42 } },
    { url: '/api/deliveries/export?platform=telegram&status=delivered',
      headers: { 'X-ReleaseRelay-Workspace': 'demo' }, data: undefined },
  ])
})
