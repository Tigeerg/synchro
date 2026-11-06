import { useCallback, useEffect, useRef, useState } from 'react'
import { providerProfilesApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { ProviderProfile } from '../api/types'

export interface ProviderProfilesState {
  items: ProviderProfile[]
  loading: boolean
  error: string | null
  refresh: () => Promise<void>
}

export function useProviderProfiles(): ProviderProfilesState {
  const [items, setItems] = useState<ProviderProfile[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)

  const refresh = useCallback(async (signal?: AbortSignal): Promise<void> => {
    const requestId = requestIdRef.current + 1
    requestIdRef.current = requestId
    setLoading(true)
    setError(null)
    try {
      const data = await providerProfilesApi.list(signal)
      if (requestIdRef.current === requestId) {
        setItems(data.items)
      }
    } catch (caught) {
      if (isAbortError(caught)) {
        return
      }
      if (requestIdRef.current === requestId) {
        setError(toUserMessage(caught))
      }
    } finally {
      if (requestIdRef.current === requestId) {
        setLoading(false)
      }
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void refresh(controller.signal)
    return () => controller.abort()
  }, [refresh])

  return {
    items,
    loading,
    error,
    refresh: useCallback(async () => refresh(), [refresh]),
  }
}
