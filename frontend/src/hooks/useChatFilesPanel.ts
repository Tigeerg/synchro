import { useCallback, useEffect, useState } from 'react'
import { readChatFilesPanelOpen, writeChatFilesPanelOpen } from '../lib/chatFilesPanel'

export interface ChatFilesPanelState {
  /** Whether the right-side files panel is visible. */
  open: boolean
  toggle: () => void
  close: () => void
}

/**
 * Open/closed state of the right-side chat files panel, tracked PER CHAT in
 * localStorage. Switching between chats restores each chat's own layout; a chat
 * with no files (Flow: `disabled`) is always closed and cannot be opened.
 */
export function useChatFilesPanel(
  conversationId: string | null,
  disabled = false,
): ChatFilesPanelState {
  const [open, setOpen] = useState<boolean>(() =>
    disabled ? false : readChatFilesPanelOpen(conversationId),
  )

  // Re-read this chat's saved state when the chat changes (or force closed).
  useEffect(() => {
    setOpen(disabled ? false : readChatFilesPanelOpen(conversationId))
  }, [conversationId, disabled])

  const close = useCallback(() => setOpen(false), [])
  const toggle = useCallback(() => {
    if (disabled) {
      return
    }
    setOpen((current) => !current)
  }, [disabled])

  useEffect(() => {
    if (disabled) {
      return
    }
    writeChatFilesPanelOpen(conversationId, open)
  }, [conversationId, open, disabled])

  return { open: disabled ? false : open, toggle, close }
}
