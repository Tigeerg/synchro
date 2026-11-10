import { useEffect, useState } from 'react'
import { conversationsApi } from '../api/endpoints'
import { isAbortError } from '../api/errors'
import type { ConversationContext } from '../api/types'

export interface ConversationContextState {
  context: ConversationContext | null
}

/**
 * Fetches the context-window fill for the open chat. `refreshToken` (the chat's
 * message count) makes the fetch re-run after every streamed answer settles,
 * and `model` re-fetches when the user switches the model. Any failure (the
 * endpoint is owner-scoped and returns 404 for other users, or it is simply
 * unavailable) hides the indicator silently — callers render nothing on null.
 */
export function useConversationContext(
  id: string | undefined,
  refreshToken: number | undefined,
  model: string | null | undefined,
): ConversationContextState {
  const [context, setContext] = useState<ConversationContext | null>(null)

  useEffect(() => {
    // Wait until both the id and the message_count are known: fetching on the
    // id alone would fire a second, redundant request once the chat loads.
    if (!id || typeof refreshToken !== 'number') {
      setContext(null)
      return undefined
    }
    const controller = new AbortController()
    void conversationsApi
      .context(id, controller.signal)
      .then((data) => setContext(data))
      .catch((caught) => {
        if (!isAbortError(caught)) {
          setContext(null)
        }
      })
    return () => controller.abort()
  }, [id, refreshToken, model])

  return { context }
}
