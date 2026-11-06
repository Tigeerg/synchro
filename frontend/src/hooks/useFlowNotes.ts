import { useCallback, useEffect, useRef, useState } from 'react'
import { flowApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { FlowNote } from '../api/types'

export interface FlowNotesState {
  items: FlowNote[]
  loading: boolean
  error: string | null
  removingId: string | null
  refresh: () => Promise<void>
  remove: (noteId: string) => Promise<void>
}

export function useFlowNotes(conversationId: string, open: boolean): FlowNotesState {
  const [items, setItems] = useState<FlowNote[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [removingId, setRemovingId] = useState<string | null>(null)
  const requestIdRef = useRef(0)

  const refresh = useCallback(
    async (signal?: AbortSignal): Promise<void> => {
      const requestId = requestIdRef.current + 1
      requestIdRef.current = requestId
      setLoading(true)
      setError(null)
      try {
        const data = await flowApi.listNotes(conversationId, signal)
        if (requestIdRef.current === requestId) {
          setItems(data.items)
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
    },
    [conversationId],
  )

  useEffect(() => {
    if (!open) {
      return
    }
    const controller = new AbortController()
    void refresh(controller.signal)
    return () => controller.abort()
  }, [open, refresh])

  const remove = useCallback(async (noteId: string): Promise<void> => {
    setRemovingId(noteId)
    setError(null)
    try {
      await flowApi.removeNote(noteId)
      setItems((current) => current.filter((note) => note.id !== noteId))
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setRemovingId(null)
    }
  }, [])

  return {
    items,
    loading,
    error,
    removingId,
    refresh: useCallback(async () => refresh(), [refresh]),
    remove,
  }
}
