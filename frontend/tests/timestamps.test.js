import assert from 'node:assert/strict'
import test from 'node:test'
import { timestampLabels } from '../src/services/timestamps.js'

const now = new Date(2026, 11, 7, 8, 30, 0).getTime()
const minute = 60_000
const relative = new Intl.RelativeTimeFormat(undefined, { style: 'narrow' })
const dayName = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' })
const time = new Intl.DateTimeFormat(undefined, { hour: 'numeric', minute: '2-digit' })
const capitalize = text => text[0].toLocaleUpperCase() + text.slice(1)

test('recent events and upcoming checks use short relative times', () => {
  assert.equal(timestampLabels(now - 12 * minute, now).label, relative.format(-12, 'minute'))
  assert.equal(timestampLabels(now - 5000, now).label, 'Just now')
  assert.equal(timestampLabels(now + 5000, now).label, relative.format(1, 'minute'))
  assert.equal(timestampLabels(now + 12 * minute + 1000, now).label, relative.format(13, 'minute'))
})

test('calendar labels follow local day boundaries and preserve the original instant', () => {
  const today = new Date(2026, 11, 7, 3, 13, 22)
  const yesterday = new Date(2026, 11, 6, 23, 50)
  const tomorrow = new Date(2026, 11, 8, 5, 0)
  const exact = new Intl.DateTimeFormat(undefined, {
    year: 'numeric', month: 'short', day: 'numeric',
    hour: 'numeric', minute: '2-digit', second: '2-digit', timeZoneName: 'short',
  })
  assert.deepEqual(timestampLabels(today.toISOString(), now), {
    label: `${capitalize(dayName.format(0, 'day'))}, ${time.format(today)}`,
    exact: exact.format(today),
    iso: today.toISOString(),
  })
  assert.equal(timestampLabels(yesterday, now).label, `${capitalize(dayName.format(-1, 'day'))}, ${time.format(yesterday)}`)
  assert.equal(timestampLabels(tomorrow, now).label, `${capitalize(dayName.format(1, 'day'))}, ${time.format(tomorrow)}`)
})

test('older dates include their year when needed and missing values are safe', () => {
  const date = new Date(2025, 11, 7, 3, 13)
  const year = new Intl.DateTimeFormat(undefined, { year: 'numeric' }).format(date)
  assert.ok(timestampLabels(date, now).label.includes(year))
  assert.equal(timestampLabels(null, now), null)
  assert.equal(timestampLabels('invalid', now), null)
})
