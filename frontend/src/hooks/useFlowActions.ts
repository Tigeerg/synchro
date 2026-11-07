import { useCallback, useEffect, useState } from 'react'
import { flowApi } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import type { Conversation } from '../api/types'

interface UseFlowActionsParams {
  conversation: Conversation | null
  apply: (conversation: Conversation) => void
  resetStream: () => void
  reloadConversation: () => Promise<void>
  reloadMessages: () => Promise<void>
  onReset?: () => void
}

export interface FlowActions {
  notesOpen: boolean
  openNotes: () => void
  closeNotes: () => void
  promoteOpen: boolean
  /** The message to move (a specific exchange), or null for the last exchange. */
  promoteMessageId: string | null
  openPromote: (messageId?: string) => void
  closePromote: () => void
  resetOpen: boolean
  requestReset: () => void
  closeReset: () => void
  resetting: boolean
  error: string | null
  clearError: () => void
  confirmReset: () => Promise<void>
}

export function useFlowActions({
  conversation,
  apply,
  resetStream,
  reloadConversation,
  reloadMessages,
  onReset,
}: UseFlowActionsParams): FlowActions {
  const [notesOpen, setNotesOpen] = useState(false)
  const [promoteOpen, setPromoteOpen] = useState(false)
  const [promoteMessageId, setPromoteMessageId] = useState<string | null>(null)
  const [resetOpen, setResetOpen] = useState(false)
  const [resetting, setResetting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const conversationId = conversation?.id ?? null

  useEffect(() => {
    setNotesOpen(false)
    setPromoteOpen(false)
    setPromoteMessageId(null)
    setResetOpen(false)
    setResetting(false)
    setError(null)
  }, [conversationId])

  const closeReset = useCallback((): void => {
    if (!resetting) {
      setResetOpen(false)
    }
  }, [resetting])

  const confirmReset = useCallback(async (): Promise<void> => {
    if (!conversation || resetting) {
      return
    }
    setResetting(true)
    setError(null)
    onReset?.()
    resetStream()
    try {
      const updated = await flowApi.reset()
      apply(updated)
      setResetOpen(false)
      setResetting(false)
      await Promise.allSettled([reloadConversation(), reloadMessages()])
    } catch (caught) {
      setError(toUserMessage(caught))
      setResetting(false)
      setResetOpen(false)
    }
  }, [apply, conversation, onReset, reloadConversation, reloadMessages, resetStream, resetting])

  const openPromote = useCallback((messageId?: string): void => {
    setPromoteMessageId(messageId ?? null)
    setPromoteOpen(true)
  }, [])

  return {
    notesOpen,
    openNotes: () => setNotesOpen(true),
    closeNotes: () => setNotesOpen(false),
    promoteOpen,
    promoteMessageId,
    openPromote,
    closePromote: () => setPromoteOpen(false),
    resetOpen,
    requestReset: () => setResetOpen(true),
    closeReset,
    resetting,
    error,
    clearError: () => setError(null),
    confirmReset,
  }
}
