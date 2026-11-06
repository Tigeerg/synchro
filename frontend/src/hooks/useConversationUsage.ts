import { useEffect, useState } from 'react'
import { conversationsApi } from '../api/endpoints'
import { isAbortError } from '../api/errors'
import type { ConversationUsage } from '../api/types'

export interface ConversationUsageState {
  usage: ConversationUsage | null
  loading: boolean
}

/**
 * Fetches the token/cost totals for the open chat. `refreshToken` (the chat's
 * message count) makes the fetch re-run after every streamed answer settles.
 */
export function useConversationUsage(
  id: string | undefined,
  refreshToken: number | undefined,
): ConversationUsageState {
  const [usage, setUsage] = useState<ConversationUsage | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    // Wait until both the id and the message_count are known: fetching on the
    // id alone would fire a second, redundant request once the chat loads.
    if (!id || typeof refreshToken !== 'number') {
      setUsage(null)
      setLoading(false)
      return undefined
    }
    const controller = new AbortController()
    setLoading(true)
    void conversationsApi
      .usage(id, controller.signal)
      .then((data) => setUsage(data))
      .catch((caught) => {
        if (!isAbortError(caught)) {
          setUsage(null)
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      })
    return () => controller.abort()
  }, [id, refreshToken])

  return { usage, loading }
}