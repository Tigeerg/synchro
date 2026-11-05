import { useCallback, useEffect, useRef, useState } from 'react'
import { tagsApi } from '../api/endpoints'
import { isAbortError, toUserMessage } from '../api/errors'
import type { Tag } from '../api/types'

export interface TagsState {
  tags: Tag[]
  loading: boolean
  error: string | null
  refresh: () => Promise<void>
  createTag: (name: string, color: string) => Promise<Tag>
}

export function useTags(): TagsState {
  const [tags, setTags] = useState<Tag[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const requestIdRef = useRef(0)

  const refresh = useCallback(async (signal?: AbortSignal): Promise<void> => {
    const requestId = requestIdRef.current + 1
    requestIdRef.current = requestId
    setLoading(true)
    setError(null)
    try {
      const data = await tagsApi.list(signal)
      if (requestIdRef.current === requestId) {
        setTags(data.items)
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

  const createTag = useCallback(async (name: string, color: string): Promise<Tag> => {
    const tag = await tagsApi.create(name, color)
    setTags((current) => (current.some((item) => item.id === tag.id) ? current : [...current, tag]))
    return tag
  }, [])

  return {
    tags,
    loading,
    error,
    refresh: useCallback(async () => refresh(), [refresh]),
    createTag,
  }
}
