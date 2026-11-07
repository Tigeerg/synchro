import { useCallback, useEffect, useState } from 'react'
import { persistSidebarCollapsed, readSidebarCollapsed } from '../lib/sidebarPrefs'

export interface SidebarCollapsedState {
  /** True when the desktop sidebar is collapsed into a narrow rail. */
  collapsed: boolean
  /** Flip the desktop collapse state and persist it per-user. */
  toggleCollapsed: () => void
}

/**
 * Reads and persists the desktop sidebar collapse preference for the active
 * user. Reads on mount and re-reads whenever the user changes (login, switch,
 * logout) so one account's choice never leaks into another's.
 */
export function useSidebarCollapsed(userId: string | null): SidebarCollapsedState {
  const [collapsed, setCollapsed] = useState<boolean>(() => readSidebarCollapsed(userId))

  useEffect(() => {
    setCollapsed(readSidebarCollapsed(userId))
  }, [userId])

  const toggleCollapsed = useCallback((): void => {
    setCollapsed((current) => {
      const next = !current
      persistSidebarCollapsed(userId, next)
      return next
    })
  }, [userId])

  return { collapsed, toggleCollapsed }
}