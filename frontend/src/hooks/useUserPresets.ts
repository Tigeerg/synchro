import { useCallback, useEffect, useRef, useState } from 'react'
import { userPresetsApi, userRolesApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { UserPreset, UserRole } from '../api/types'

export interface UserPresetsState {
  userPresets: UserPreset[]
  userRoles: UserRole[]
  loading: boolean
  error: string | null
  refresh: () => Promise<void>
}

/**
 * Loads the current user's own presets and roles (stage 2.3). These carry only
 * the user's own texts — the base system prompts stay on the server.
 */
export function useUserPresets(): UserPresetsState {
  const [userPresets, setUserPresets] = useState<UserPreset[]>([])
  const [userRoles, setUserRoles] = useState<UserRole[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)

  const refresh = useCallback(async (signal?: AbortSignal): Promise<void> => {
    const requestId = requestIdRef.current + 1
    requestIdRef.current = requestId
    setLoading(true)
    setError(null)
    try {
      const [presetList, roleList] = await Promise.all([
        userPresetsApi.list(signal),
        userRolesApi.list(signal),
      ])
      if (requestIdRef.current === requestId) {
        setUserPresets(presetList.items)
        setUserRoles(roleList.items)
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
    userPresets,
    userRoles,
    loading,
    error,
    refresh: useCallback(async () => refresh(), [refresh]),
  }
}
