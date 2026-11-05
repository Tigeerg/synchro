import { useCallback, useEffect, useRef, useState } from 'react'
import { catalogApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { Agent, Preset } from '../api/types'

export interface CatalogState {
  presets: Preset[]
  agents: Agent[]
  loading: boolean
  error: string | null
  refresh: () => Promise<void>
}

export function useCatalog(): CatalogState {
  const [presets, setPresets] = useState<Preset[]>([])
  const [agents, setAgents] = useState<Agent[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)

  const refresh = useCallback(async (signal?: AbortSignal): Promise<void> => {
    const requestId = requestIdRef.current + 1
    requestIdRef.current = requestId
    setLoading(true)
    setError(null)
    try {
      const [presetList, agentList] = await Promise.all([
        catalogApi.presets(signal),
        catalogApi.agents(signal),
      ])
      if (requestIdRef.current === requestId) {
        setPresets(presetList.items)
        setAgents(agentList.items)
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
    presets,
    agents,
    loading,
    error,
    refresh: useCallback(async () => refresh(), [refresh]),
  }
}
