import { useCallback, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { conversationsApi } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import type { Conversation, UpdateConversationRequest } from '../api/types'
import { useWorkspace } from '../workspace/WorkspaceContext'

interface UseConversationActionsParams {
  conversation: Conversation | null
  apply: (conversation: Conversation) => void
  resetStream: () => void
  onDeleted?: (id: string) => void
}

export interface ConversationActions {
  actionError: string | null
  clearActionError: () => void
  patchConversation: (patch: UpdateConversationRequest) => Promise<boolean>
  saveSummary: (summary: string | null) => Promise<boolean>
  compress: () => Promise<Conversation | null>
  handleTagUpdated: (conversation: Conversation) => void
  deleteOpen: boolean
  requestDelete: () => void
  closeDelete: () => void
  deleting: boolean
  confirmDelete: () => Promise<void>
}

export function useConversationActions({
  conversation,
  apply,
  resetStream,
  onDeleted,
}: UseConversationActionsParams): ConversationActions {
  const { refreshConversations, replaceConversation, removeConversation } = useWorkspace()
  const navigate = useNavigate()
  const [actionError, setActionError] = useState<string | null>(null)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)

  const patchConversation = useCallback(
    async (patch: UpdateConversationRequest): Promise<boolean> => {
      if (!conversation) {
        return false
      }
      try {
        const updated = await conversationsApi.update(conversation.id, patch)
        apply(updated)
        replaceConversation(updated)
        if ('pinned' in patch || 'archived' in patch || 'project_id' in patch) {
          void refreshConversations()
        }
        return true
      } catch (caught) {
        setActionError(toUserMessage(caught))
        return false
      }
    },
    [apply, conversation, refreshConversations, replaceConversation],
  )

  const saveSummary = useCallback(
    async (summary: string | null): Promise<boolean> => {
      if (!conversation) {
        return false
      }
      try {
        const updated = await conversationsApi.putSummary(conversation.id, summary)
        apply(updated)
        replaceConversation(updated)
        return true
      } catch (caught) {
        setActionError(toUserMessage(caught))
        return false
      }
    },
    [apply, conversation, replaceConversation],
  )

  const compress = useCallback(async (): Promise<Conversation | null> => {
    if (!conversation) {
      return null
    }
    try {
      const updated = await conversationsApi.compress(conversation.id)
      apply(updated)
      replaceConversation(updated)
      return updated
    } catch (caught) {
      setActionError(toUserMessage(caught))
      return null
    }
  }, [apply, conversation, replaceConversation])

  const handleTagUpdated = useCallback(
    (updated: Conversation): void => {
      apply(updated)
      replaceConversation(updated)
      void refreshConversations()
    },
    [apply, refreshConversations, replaceConversation],
  )

  const confirmDelete = useCallback(async (): Promise<void> => {
    if (!conversation || deleting) {
      return
    }
    setDeleting(true)
    resetStream()
    try {
      await conversationsApi.remove(conversation.id)
      removeConversation(conversation.id)
      setDeleteOpen(false)
      setDeleting(false)
      if (onDeleted) {
        // The page decides navigation (usually the adjacent tab) so the tab bar
        // stays mounted instead of dropping to the empty welcome screen.
        onDeleted(conversation.id)
      } else {
        navigate('/', { replace: true })
      }
    } catch (caught) {
      setActionError(toUserMessage(caught))
      setDeleting(false)
    }
  }, [conversation, deleting, navigate, onDeleted, removeConversation, resetStream])

  return {
    actionError,
    clearActionError: () => setActionError(null),
    patchConversation,
    saveSummary,
    compress,
    handleTagUpdated,
    deleteOpen,
    requestDelete: () => setDeleteOpen(true),
    closeDelete: () => setDeleteOpen(false),
    deleting,
    confirmDelete,
  }
}
