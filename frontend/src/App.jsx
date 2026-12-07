import { useCallback, useEffect, useRef, useState } from 'react'
import { Activity, AudioLines, FlaskConical, LayoutGrid, Menu, RadioTower, Settings as SettingsIcon, Webhook, X, Video } from 'lucide-react'
import { api, sessionExpired } from './services/api'
import { Button, Loading, Notice } from './components/Interface'
import { LoginPage, LogoutPage } from './pages/Authentication'
import Overview from './pages/Overview'
import Channels from './pages/Channels'
import Destinations from './pages/Destinations'
import History from './pages/History'
import Settings from './pages/Settings'

const pages = [
  ['overview', 'Overview', LayoutGrid, Overview],
  ['channels', 'YouTube Channels', Video, Channels],
  ['destinations', 'Destinations', Webhook, Destinations],
  ['activity', 'Activity', Activity, History],
  ['settings', 'Settings', SettingsIcon, Settings],
]

function currentPage() {
  const segment = window.location.hash.replace(/^#\/?/, '').split('?')[0]
  return segment === 'login' || segment === 'logout' || pages.some(([id]) => id === segment) ? segment : 'overview'
}

export default function App() {
  const [page, setPage] = useState(currentPage)
  const [menu, setMenu] = useState(false)
  const [session, setSession] = useState(null)
  const [system, setSystem] = useState(null)
  const [error, setError] = useState('')
  const menuButton = useRef(null)
  const refresh = useCallback(async () => {
    try {
      const data = await api('/settings')
      setSystem(data)
      setError('')
    } catch (err) { setError(err.message) }
  }, [])
  const checkSession = useCallback(async () => {
    try {
      setSession(await api('/auth/session'))
      setError('')
    } catch (err) { setError(err.message) }
  }, [])

  const signedIn = session?.authenticated === true
  useEffect(() => {
    if (signedIn) refresh()
  }, [signedIn, refresh])
  useEffect(() => {
    checkSession()
    const expire = () => {
      setSession({ required: true, authenticated: false })
      setSystem(null)
      setMenu(false)
    }
    window.addEventListener(sessionExpired, expire)
    return () => window.removeEventListener(sessionExpired, expire)
  }, [checkSession])
  useEffect(() => {
    const handleHash = () => {
      setPage(currentPage())
      setMenu(false)
      document.getElementById('main')?.focus({ preventScroll: true })
    }
    window.addEventListener('hashchange', handleHash)
    return () => window.removeEventListener('hashchange', handleHash)
  }, [])
  const [activePage, title, , View] = pages.find(([id]) => id === page) || pages[0]

  function closeMenu() {
    setMenu(false)
    menuButton.current?.focus({ preventScroll: true })
  }

  function closeOnEscape(event) {
    if (!menu || event.defaultPrevented || event.key !== 'Escape') return
    event.preventDefault()
    closeMenu()
  }

  if (!session) {
    return <main className="auth-screen">{error ? <>
      <Notice>{error}</Notice><Button onClick={checkSession}>Reconnect</Button>
    </> : <Loading />}</main>
  }
  function finishLogout() {
    setSession({ required: true, authenticated: false })
    setSystem(null)
    setMenu(false)
    window.location.hash = '#/login'
  }
  if (session.required && !signedIn) {
    return <LoginPage onLogin={value => {
      setError('')
      setSession(value)
      if (page === 'login' || page === 'logout') window.location.hash = '#/overview'
    }} />
  }
  if (session.required && page === 'logout') return <LogoutPage onLogout={finishLogout} />

  return <div className={`shell${menu ? ' navigation-open' : ''}`}>
    <a className="skip-link" href="#main" onClick={event => { event.preventDefault(); document.getElementById('main').focus() }}>Skip to content</a>
    <header className="topbar" onKeyDown={closeOnEscape}>
      <div className="topbar-menu">
        <Button ref={menuButton} icon={menu ? X : Menu} variant="quiet" aria-label={menu ? 'Close menu' : 'Open menu'}
          aria-expanded={menu} aria-controls="workspace-navigation" onClick={() => setMenu(open => !open)} />
        <span>{title}</span>
      </div>
      <div className="workspace-actions">
        {system?.demo_mode && <span className="demo-indicator"><FlaskConical aria-hidden="true" /> Demo mode</span>}
        {session.required && <a className="btn quiet" href="#/logout">Sign out</a>}
      </div>
    </header>
    <aside id="workspace-navigation" className="sidebar" hidden={!menu} onKeyDown={closeOnEscape}>
      <div className="brand">
        <a href="#/overview" onClick={closeMenu}><span className="brand-icon"><AudioLines aria-hidden="true" /></span><span>ReleaseRelay</span></a>
      </div>
      <nav aria-label="Main navigation">
        {pages.map(([id, label, Icon]) => <a key={id} href={`#/${id}`} onClick={closeMenu} aria-current={activePage === id ? 'page' : undefined}>
          <Icon aria-hidden="true" /><span>{label}</span>
        </a>)}
      </nav>
      <div className="sidebar-footer"><RadioTower aria-hidden="true" /><span>Studio workspace</span></div>
    </aside>
    <main id="main" tabIndex={-1}>
      {error && <><Notice>{error}</Notice><Button onClick={refresh}>Reconnect</Button></>}
      {system ? <View key={`${activePage}-${system.demo_mode}`} system={system} setSystem={setSystem} /> : !error && <Loading />}
    </main>
  </div>
}
