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
 * Loads the image-model catalog for the chat's currently selected provider.
 * Fetches when `active` first becomes true (typically when the chat settings
 * modal opens). The catalog is per-provider: whenever `providerProfileId`
 * changes the cache is reset and the list is reloaded for the new provider
 * (`null` → the global catalog). On success the result is cached per provider
 * and not reloaded until the provider changes or the user retries.
 */
export function useImageModels(
  active: boolean,
  providerProfileId: string | null = null,
): UseImageModels {
  const [state, setState] = useState<ImageModelsState>({
    items: [],
    loading: false,
    error: null,
  })
  const loadedRef = useRef(false)

  const load = useCallback((): void => {
    setState((prev) => ({ ...prev, loading: true, error: null }))
    imageModelsApi
      .list(providerProfileId)
      .then((result) => {
        loadedRef.current = true
        setState({ items: result.items, loading: false, error: null })
      })
      .catch((error: unknown) => {
        setState((prev) => ({ ...prev, loading: false, error: toUserMessage(error) }))
      })
  }, [providerProfileId])

  // The catalog is per-provider: when the provider changes, drop the cache and
  // reload (if active) or allow a fresh load the next time the modal opens.
  useEffect(() => {
    loadedRef.current = false
  }, [providerProfileId])

  useEffect(() => {
    if (active && !loadedRef.current) {
      load()
    }
  }, [active, load])

  return { items: state.items, loading: state.loading, error: state.error, reload: load }
}
