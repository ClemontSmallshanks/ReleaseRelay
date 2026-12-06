const minute = 60 * 1000
const day = 24 * 60 * minute
const relative = new Intl.RelativeTimeFormat(undefined, { style: 'narrow' })
const relativeDay = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })
const clock = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' })
const shortDate = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' })
const datedYear = new Intl.DateTimeFormat(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
const exactDate = new Intl.DateTimeFormat(undefined, {
  year: 'numeric', month: 'short', day: 'numeric',
  hour: 'numeric', minute: '2-digit', second: '2-digit', timeZoneName: 'short',
})

function localDay(date) {
  return Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / day
}

export function timestampLabels(value, now = Date.now()) {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null

  const difference = date.getTime() - now
  let label
  if (difference <= 0 && difference > -minute) {
    label = 'Just now'
  } else if (Math.abs(difference) < 60 * minute) {
    const minutes = difference > 0 ? Math.ceil(difference / minute) : Math.trunc(difference / minute)
    label = relative.format(minutes, 'minute')
  } else {
    const current = new Date(now)
    const offset = localDay(date) - localDay(current)
    if (Math.abs(offset) <= 1) {
      const name = relativeDay.format(offset, 'day')
      label = `${name[0].toLocaleUpperCase()}${name.slice(1)}, ${clock.format(date)}`
    } else {
      const dateFormat = date.getFullYear() === current.getFullYear() ? shortDate : datedYear
      label = `${dateFormat.format(date)}, ${clock.format(date)}`
    }
  }

  return { label, exact: exactDate.format(date), iso: date.toISOString() }
}
