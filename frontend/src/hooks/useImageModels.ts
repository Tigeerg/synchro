import { useCallback, useEffect, useRef, useState } from 'react'
import { imageModelsApi } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import type { ImageModel } from '../api/types'

interface ImageModelsState {
  items: ImageModel[]
  loading: boolean
  error: string | null
}

export interface UseImageModels {
  items: ImageModel[]
  loading: boolean
  error: string | null
  /** Re-fetch the catalog, e.g. from a "retry" button after an error. */
  reload: () => void
}

/**
 * Loads the shared image-model catalog. Fetches when `active` first becomes
 * true (typically when the chat settings modal opens); on success the result is
 * cached and not reloaded until the user retries.
 */
export function useImageModels(active: boolean): UseImageModels {
  const [state, setState] = useState<ImageModelsState>({
    items: [],
    loading: false,
    error: null,
  })
  const loadedRef = useRef(false)

  const load = useCallback((): void => {
    setState((prev) => ({ ...prev, loading: true, error: null }))
    imageModelsApi
      .list()
      .then((result) => {
        loadedRef.current = true
        setState({ items: result.items, loading: false, error: null })
      })
      .catch((error: unknown) => {
        setState((prev) => ({ ...prev, loading: false, error: toUserMessage(error) }))
      })
  }, [])

  useEffect(() => {
    if (active && !loadedRef.current) {
      load()
    }
  }, [active, load])

  return { items: state.items, loading: state.loading, error: state.error, reload: load }
}