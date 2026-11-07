import { useCallback, useEffect, useRef, useState } from 'react'
import { attachmentsApi } from '../api/endpoints'
import { ApiError, toUserMessage } from '../api/errors'
import type { AttachmentRead } from '../api/types'
import i18n from '../i18n'

export interface ConversationAttachmentsState {
  attachments: AttachmentRead[]
  /** Human-readable, conversation-scoped error for the attach chip row / dialog. */
  error: string | null
  /** Currently attaching file id, or null when idle. */
  attachingId: string | null
  /** Attachment id currently being removed, or null. */
  detachingId: string | null
  attach: (fileId: string) => Promise<boolean>
  upload: (file: File) => Promise<boolean>
  detach: (attachmentId: string) => Promise<boolean>
  reload: () => Promise<void>
  clearError: () => void
}

/** True when the backend rejected a duplicate (conversation, file) attachment. */
export function isDuplicateError(caught: unknown): boolean {
  return caught instanceof ApiError && caught.status === 409
}

/**
 * Loads and mutates the attachments bound to a conversation. Attachments belong
 * to the conversation (not to a message), so they survive individual sends.
 */
export function useConversationAttachments(
  conversationId: string | null | undefined,
): ConversationAttachmentsState {
  const [attachments, setAttachments] = useState<AttachmentRead[]>([])
  const [error, setError] = useState<string | null>(null)
  const [attachingId, setAttachingId] = useState<string | null>(null)
  const [detachingId, setDetachingId] = useState<string | null>(null)
  const requestIdRef = useRef(0)

  const load = useCallback(async (): Promise<void> => {
    if (!conversationId) {
      return
    }
    const requestId = ++requestIdRef.current
    setError(null)
    try {
      const data = await attachmentsApi.list(conversationId)
      if (requestIdRef.current === requestId) {
        setAttachments(data.items)
      }
    } catch (caught) {
      if (requestIdRef.current === requestId) {
        setError(toUserMessage(caught))
      }
    }
  }, [conversationId])

  useEffect(() => {
    setAttachments([])
    void load()
    return () => {
      requestIdRef.current += 1
    }
  }, [load, conversationId])

  const attach = useCallback(
    async (fileId: string): Promise<boolean> => {
      if (!conversationId) {
        return false
      }
      setError(null)
      setAttachingId(fileId)
      try {
        const created = await attachmentsApi.attach(conversationId, fileId)
        setAttachments((current) =>
          current.some((item) => item.file_id === fileId)
            ? current
            : [...current, created],
        )
        return true
      } catch (caught) {
        setError(isDuplicateError(caught) ? i18n.t('attach.dialog.alreadyAttached') : toUserMessage(caught))
        return false
      } finally {
        setAttachingId(null)
      }
    },
    [conversationId],
  )

  const upload = useCallback(
    async (file: File): Promise<boolean> => {
      if (!conversationId) {
        return false
      }
      setError(null)
      setAttachingId(`upload:${file.name}`)
      try {
        const created = await attachmentsApi.upload(conversationId, file)
        setAttachments((current) =>
          current.some((item) => item.id === created.id) ? current : [...current, created],
        )
        return true
      } catch (caught) {
        setError(toUserMessage(caught))
        return false
      } finally {
        setAttachingId(null)
      }
    },
    [conversationId],
  )

  const detach = useCallback(
    async (attachmentId: string): Promise<boolean> => {
      if (!conversationId) {
        return false
      }
      setError(null)
      setDetachingId(attachmentId)
      try {
        await attachmentsApi.remove(conversationId, attachmentId)
        setAttachments((current) => current.filter((item) => item.id !== attachmentId))
        return true
      } catch (caught) {
        setError(toUserMessage(caught))
        return false
      } finally {
        setDetachingId(null)
      }
    },
    [conversationId],
  )

  const reload = useCallback(async (): Promise<void> => {
    await load()
  }, [load])

  const clearError = useCallback((): void => setError(null), [])

  return {
    attachments,
    error,
    attachingId,
    detachingId,
    attach,
    upload,
    detach,
    reload,
    clearError,
  }
}
