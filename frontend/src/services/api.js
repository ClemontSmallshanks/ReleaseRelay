let workspace
let csrfToken
export const sessionExpired = 'releaserelay:session-expired'

async function request(path, { method = 'GET', data, signal } = {}) {
  const headers = {}
  if (data !== undefined) headers['Content-Type'] = 'application/json'
  if (workspace && path !== '/settings' && !path.startsWith('/auth/')) headers['X-ReleaseRelay-Workspace'] = workspace
  if (csrfToken && !['GET', 'HEAD', 'OPTIONS'].includes(method) && path !== '/auth/login') headers['X-CSRF-Token'] = csrfToken
  const response = await fetch('/api' + path, {
    method, signal, headers,
    body: data !== undefined ? JSON.stringify(data) : undefined,
  })
  if (!response.ok) {
    if (response.status === 401 && path !== '/auth/login') {
      csrfToken = undefined
      workspace = undefined
      if (typeof window !== 'undefined') window.dispatchEvent(new Event(sessionExpired))
    }
    const result = await response.json().catch(() => null)
    const fields = result?.errors?.map(({ field, message }) => `${field.split('.').at(-1)}: ${message}`).join(' ')
    throw new Error(fields || result?.message || `ReleaseRelay is unavailable (HTTP ${response.status}).`)
  }
  return response
}

export async function api(path, options) {
  const response = await request(path, options)
  if (response.status === 204) {
    if (path === '/auth/logout') {
      workspace = undefined
      csrfToken = undefined
    }
    return null
  }
  const result = await response.json().catch(() => null)
  if (result === null) throw new Error('ReleaseRelay returned an invalid response.')
  if (path === '/settings') workspace = result.demo_mode ? 'demo' : 'production'
  if (path === '/auth/login' || path === '/auth/session') csrfToken = result.csrf_token
  return result
}

export async function activityCsv(filters) {
  const response = await request(`/deliveries/export?${queryString(filters)}`)
  return response.blob()
}

export function queryString(filters) {
  return new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== '' && value != null)).toString()
}
