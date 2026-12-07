import { useState } from 'react'
import { AudioLines } from 'lucide-react'
import { Button, Notice } from '../components/Interface'
import { api } from '../services/api'

function AuthPanel({ title, children }) {
  return <main className="auth-screen">
    <section className="panel auth-panel" aria-labelledby="auth-title">
      <div className="auth-brand"><AudioLines aria-hidden="true" /> ReleaseRelay</div>
      <h1 id="auth-title">{title}</h1>
      {children}
    </section>
  </main>
}

export function LoginPage({ onLogin }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event) {
    event.preventDefault()
    const form = event.currentTarget
    const { username, password } = Object.fromEntries(new FormData(form))
    setBusy(true)
    setError('')
    try {
      const session = await api('/auth/login', { method: 'POST', data: { username, password } })
      form.reset()
      onLogin(session)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return <AuthPanel title="Sign in">
    <form className="form-stack" method="post" onSubmit={submit}>
      <label>Username <input name="username" autoComplete="username" maxLength={64} required autoFocus /></label>
      <label>Password <input name="password" type="password" autoComplete="current-password" maxLength={1024} required /></label>
      <Notice>{error}</Notice>
      <Button variant="primary" type="submit" busy={busy}>Sign in</Button>
    </form>
  </AuthPanel>
}

export function LogoutPage({ onLogout }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api('/auth/logout', { method: 'POST' })
      onLogout()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return <AuthPanel title="Sign out">
    <form className="form-stack" method="post" onSubmit={submit}>
      <Notice>{error}</Notice>
      <div className="form-actions">
        <a href="#/overview" className="btn">Cancel</a>
        <Button variant="primary" type="submit" busy={busy}>Sign out</Button>
      </div>
    </form>
  </AuthPanel>
}
