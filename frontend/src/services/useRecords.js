import { useCallback, useEffect, useState } from 'react'
import { api } from './api'

export function useRecords(...paths) {
  const key = JSON.stringify(paths)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const load = useCallback(async signal => {
    try {
      const result = await Promise.all(JSON.parse(key).map(path => api(path, { signal })))
      if (!signal?.aborted) { setData(result); setError('') }
    } catch (err) { if (err.name !== 'AbortError') setError(err.message) }
  }, [key])
  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal)
    return () => controller.abort()
  }, [load])
  return { data, error, load }
}
