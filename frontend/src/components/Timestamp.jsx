import { createContext, useContext, useEffect, useState } from 'react'
import { timestampLabels } from '../services/timestamps'

const Clock = createContext(null)

export function ClockProvider({ children }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15000)
    return () => clearInterval(timer)
  }, [])
  return <Clock.Provider value={now}>{children}</Clock.Provider>
}

export function Timestamp({ value }) {
  const now = useContext(Clock)
  const labels = timestampLabels(value, Math.max(now ?? 0, Date.now()))
  if (!labels) return <span className="numeric">—</span>

  return <time className="timestamp" dateTime={labels.iso} title={labels.exact} tabIndex={0}
    aria-label={`${labels.label} · ${labels.exact}`} data-exact={labels.exact}>
    {labels.label}
  </time>
}
