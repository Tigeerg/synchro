import { useCallback, useEffect, useState } from 'react'
import { readChatFilesPanelOpen, writeChatFilesPanelOpen } from '../lib/chatFilesPanel'

export interface ChatFilesPanelState {
  /** Whether the right-side files panel is visible. */
  open: boolean
  toggle: () => void
  close: () => void
}

/**
 * Open/closed state of the right-side chat files panel. Persisted in
 * localStorage per device (not per chat or per user): the panel stays in the
 * same state across chats and reloads until the user toggles it. Defaults to
 * closed.
 */
export function useChatFilesPanel(): ChatFilesPanelState {
  const [open, setOpen] = useState<boolean>(() => readChatFilesPanelOpen())
  const close = useCallback(() => setOpen(false), [])
  const toggle = useCallback(() => setOpen((current) => !current), [])

  useEffect(() => {
    writeChatFilesPanelOpen(open)
  }, [open])

  return { open, toggle, close }
}