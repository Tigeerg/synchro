import { useCallback, useEffect, useState } from 'react'
import type { ChatTab } from '../lib/chatTabs'
import {
  availableSplitTabs,
  readSplitIdFromKey,
  resolveSplitId,
  splitPaneStorageKey,
  writeSplitIdToKey,
} from '../lib/splitPane'

export interface SplitPaneState {
  /** Whether the second, read-only panel is visible. */
  open: boolean
  /** The chat id shown in the second panel (null when none is chosen). */
  secondId: string | null
  /** Open tabs that can be shown in the second panel (excludes the active one). */
  available: ChatTab[]
  openSplit: () => void
  closeSplit: () => void
  select: (id: string) => void
}

/**
 * State for the side-by-side chat view (2.6.2): whether it is open and which
 * other open chat it shows. The second-chat choice is persisted per user in
 * localStorage and restored on load only while that chat still exists and is
 * not the active one.
 */
export function useSplitPane(
  userId: string | null,
  tabs: ChatTab[],
  activeId: string | undefined,
): SplitPaneState {
  const [open, setOpen] = useState(false)
  const [secondId, setSecondId] = useState<string | null>(null)

  // Restore the saved second-chat choice once per user on load. It only re-runs
  // when the user changes so switching tabs never re-opens a panel the user
  // had explicitly closed.
  useEffect(() => {
    const key = splitPaneStorageKey(userId)
    if (!key) {
      setOpen(false)
      setSecondId(null)
      return
    }
    const stored = readSplitIdFromKey(key)
    const next = resolveSplitId(stored, tabs, activeId)
    setSecondId(next)
    setOpen(next !== null)
    // Intentional: read on user change only; tab validity is handled below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId])

  // Persist the selection per user so a reload restores the same chat. The
  // choice is stored only while the panel is open: closing it must not make the
  // split reappear after a reload (bug: it reopened every time).
  useEffect(() => {
    const key = splitPaneStorageKey(userId)
    if (!key) {
      return
    }
    writeSplitIdToKey(key, open ? secondId : null)
  }, [userId, open, secondId])

  // Keep the second chat valid: when its tab is closed or it becomes the
  // active chat, reset the selection and close the panel.
  useEffect(() => {
    if (!secondId) {
      return
    }
    if (availableSplitTabs(tabs, activeId).some((tab) => tab.id === secondId)) {
      return
    }
    setSecondId(null)
    setOpen(false)
  }, [tabs, activeId, secondId])

  const openSplit = useCallback(() => {
    const available = availableSplitTabs(tabs, activeId)
    if (!secondId || !available.some((tab) => tab.id === secondId)) {
      const next = available[0]?.id ?? null
      setSecondId(next)
      if (!next) {
        return
      }
    }
    setOpen(true)
  }, [tabs, activeId, secondId])

  const closeSplit = useCallback(() => {
    setOpen(false)
  }, [])

  const select = useCallback((id: string) => {
    setSecondId(id)
    setOpen(true)
  }, [])

  return {
    open,
    secondId,
    available: availableSplitTabs(tabs, activeId),
    openSplit,
    closeSplit,
    select,
  }
}
