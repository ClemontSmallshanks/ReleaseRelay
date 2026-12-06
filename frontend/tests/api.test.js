import assert from 'node:assert/strict'
import test from 'node:test'
import { activityCsv, api } from '../src/services/api.js'

test('CSV requests use the selected workspace and keep activity filters', async t => {
  let activeWorkspace = 'production'
  const requests = []
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (url === '/api/settings') return Response.json({ demo_mode: activeWorkspace === 'demo' })
    const requestedWorkspace = options.headers['X-ReleaseRelay-Workspace']
    requests.push([url, requestedWorkspace])
    if (activeWorkspace !== requestedWorkspace) {
      return Response.json({ message: 'The workspace changed. Reload the dashboard before continuing.' }, { status: 409 })
    }
    return new Response(`Video\n${activeWorkspace} release\n`, { headers: { 'Content-Type': 'text/csv' } })
  })

  await api('/settings')
  const filters = { status: 'delivered', search: 'new release', channel_id: '' }
  assert.match(await (await activityCsv(filters)).text(), /production release/)
  activeWorkspace = 'demo'
  await assert.rejects(activityCsv(filters), /workspace changed/)
  await api('/settings')
  assert.match(await (await activityCsv(filters)).text(), /demo release/)
  assert.deepEqual(requests, [
    ['/api/deliveries/export?status=delivered&search=new+release', 'production'],
    ['/api/deliveries/export?status=delivered&search=new+release', 'production'],
    ['/api/deliveries/export?status=delivered&search=new+release', 'demo'],
  ])
})
