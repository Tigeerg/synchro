import { useCallback, useEffect, useState } from 'react'
import { modelsApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { Model } from '../api/types'

export interface ModelsState {
  models: Model[]
  defaultModel: string
  provider: string
  loading: boolean
  error: string | null
  refresh: () => Promise<void>
}

export function useModels(): ModelsState {
  const [models, setModels] = useState<Model[]>([])
  const [defaultModel, setDefaultModel] = useState('')
  const [provider, setProvider] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true)
    setError(null)
    try {
      const data = await modelsApi.list(undefined, signal)
      setModels(data.models)
      setDefaultModel(data.default_model)
      setProvider(data.provider)
    } catch (caught) {
      if (isAbortError(caught)) {
        return
      }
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
    loading,
    error,
    refresh: useCallback(async () => refresh(), [refresh]),
  }
}
