import { useCallback, useEffect, useState } from 'react'
import { modelsApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { Model } from '../api/types'

export interface ModelsState {
  models: Model[]
  defaultModel: string
  provider: string
  autoRouting: boolean
  loading: boolean
  error: string | null
  refresh: () => Promise<void>
}

export function useModels(): ModelsState {
  const [models, setModels] = useState<Model[]>([])
  const [defaultModel, setDefaultModel] = useState('')
  const [provider, setProvider] = useState('')
  const [autoRouting, setAutoRouting] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true)
    setError(null)
    setAutoRouting(false)
    try {
      const data = await modelsApi.list(undefined, signal)
      setModels(data.models)
      setDefaultModel(data.default_model)
      setProvider(data.provider)
      setAutoRouting(Boolean(data.auto_routing))
    } catch (caught) {
      if (isAbortError(caught)) {
        return
      }
      setAutoRouting(false)
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void refresh(controller.signal)
    return () => controller.abort()
  }, [refresh])

  return {
    models,
    defaultModel,
    provider,
    autoRouting,
    loading,
    error,
    refresh: useCallback(async () => refresh(), [refresh]),
  }
}
