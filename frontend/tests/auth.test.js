import assert from 'node:assert/strict'
import test from 'node:test'
import { api, sessionExpired } from '../src/services/api.js'

test('login bootstraps CSRF, attaches it to writes and clears it on logout or expiration', async t => {
  const requests = []
  const browser = new EventTarget()
  const previousWindow = globalThis.window
  globalThis.window = browser
  t.after(() => {
    if (previousWindow === undefined) delete globalThis.window
    else globalThis.window = previousWindow
  })
  let expired = 0
  browser.addEventListener(sessionExpired, () => expired++)
  t.mock.method(globalThis, 'fetch', async (url, { method, headers, body }) => {
    requests.push({ url, method, csrf: headers['X-CSRF-Token'], workspace: headers['X-ReleaseRelay-Workspace'] })
    if (url === '/api/auth/session') {
      return Response.json({ required: true, authenticated: true, csrf_token: 'restored-csrf' })
    }
    if (url === '/api/auth/login') {
      if (JSON.parse(body).password === 'incorrect') return Response.json({ message: 'Invalid credentials' }, { status: 401 })
      return Response.json({ required: true, authenticated: true, csrf_token: 'fresh-csrf' })
    }
    if (url === '/api/auth/logout') return new Response(null, { status: 204 })
    if (url === '/api/settings') return Response.json({ demo_mode: true })
    if (url === '/api/dashboard') return Response.json({ message: 'Session expired' }, { status: 401 })
    return Response.json({})
  })

  await api('/auth/session')
  await api('/channels/1', { method: 'PATCH', data: { enabled: false } })
  assert.equal(requests.at(-1).csrf, 'restored-csrf')
  await assert.rejects(api('/auth/login', { method: 'POST', data: { password: 'incorrect' } }), /Invalid credentials/)
  assert.equal(expired, 0)
  assert.equal(requests.at(-1).csrf, undefined)
  await api('/auth/login', { method: 'POST', data: { password: 'matching' } })
  assert.equal(requests.at(-1).csrf, undefined)
  await api('/settings')
  await api('/channels')
  assert.equal(requests.at(-1).csrf, undefined)
  assert.equal(requests.at(-1).workspace, 'demo')
  await api('/channels/1', { method: 'DELETE' })
  assert.equal(requests.at(-1).csrf, 'fresh-csrf')
  await api('/auth/logout', { method: 'POST' })
  assert.equal(requests.at(-1).csrf, 'fresh-csrf')
  await api('/channels/1', { method: 'POST' })
  assert.equal(requests.at(-1).csrf, undefined)
  assert.equal(requests.at(-1).workspace, undefined)
  await api('/auth/session')
  await assert.rejects(api('/dashboard'), /Session expired/)
  assert.equal(expired, 1)
  await api('/channels/1', { method: 'POST' })
  assert.equal(requests.at(-1).csrf, undefined)
})
