import { useCallback, useEffect, useRef, useState } from 'react'
import { attachmentsApi } from '../api/endpoints'
import { ApiError, toUserMessage } from '../api/errors'
import type { AttachmentRead } from '../api/types'
import i18n from '../i18n'
import { ATTACHMENT_POLL_DURATION_MS, ATTACHMENT_POLL_INTERVAL_MS } from '../lib/extract'

export interface ConversationAttachmentsState {
  attachments: AttachmentRead[]
  /** Human-readable, conversation-scoped error for the attach chip row / dialog. */
  error: string | null
  /** Currently attaching file id, or null when idle. */
  attachingId: string | null
  /** Attachment id currently being removed, or null. */
  detachingId: string | null
  /** True while an attachment is still pending and the poll window is open. */
  pending: boolean
  /** True when polling stopped while an attachment was still pending (stuck). */
  pendingStuck: boolean
  attach: (fileId: string) => Promise<boolean>
  upload: (file: File, onError?: (message: string) => void) => Promise<boolean>
  detach: (attachmentId: string) => Promise<boolean>
  retryExtract: (attachmentId: string) => Promise<boolean>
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
  const [pendingStuck, setPendingStuck] = useState(false)
  const requestIdRef = useRef(0)
  const pollDeadlineRef = useRef<number | null>(null)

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

  // Poll the attachment list while any attachment is still pending (extraction
  // in progress). Stops the moment nothing is pending anymore, and stops after
  // a fixed ceiling and flags the list as "stuck" so the UI can offer a retry.
  useEffect(() => {
    const hasPending = attachments.some((a) => a.extract_status === 'pending')
    if (!hasPending) {
      pollDeadlineRef.current = null
      setPendingStuck(false)
      return
    }
    const now = Date.now()
    if (pollDeadlineRef.current === null) {
      pollDeadlineRef.current = now + ATTACHMENT_POLL_DURATION_MS
    }
    if (now >= pollDeadlineRef.current) {
      setPendingStuck(true)
      return
    }
    setPendingStuck(false)
    const timer = window.setTimeout(() => {
      void load()
    }, ATTACHMENT_POLL_INTERVAL_MS)
    return () => window.clearTimeout(timer)
  }, [attachments, load])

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
    async (file: File, onError?: (message: string) => void): Promise<boolean> => {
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
        const message = toUserMessage(caught)
        setError(message)
        onError?.(message)
        return false
      } finally {
        setAttachingId(null)
      }
    },
    [conversationId],
  )

  const retryExtract = useCallback(
    async (attachmentId: string): Promise<boolean> => {
      if (!conversationId) {
        return false
      }
      setError(null)
      setAttachingId(`retry:${attachmentId}`)
      try {
        const updated = await attachmentsApi.retryExtract(conversationId, attachmentId)
        setAttachments((current) =>
          current.map((item) => (item.id === updated.id ? updated : item)),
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
    pending: attachments.some((a) => a.extract_status === 'pending'),
    pendingStuck,
    attach,
    upload,
    detach,
    retryExtract,
    reload,
    clearError,
  }
}
