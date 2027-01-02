import { useEffect } from 'react'
import { startClientSearchWorkers } from '../lib/clientSearchBridge'

/**
 * Keeps the client-side search fallback connected only while a reply streams.
 * The server delegates to it only when its own search chain failed; otherwise
 * the workers just idle on a cheap long-poll.
 */
export function useClientSearchBridge(active: boolean, userId: string | null): void {
  useEffect(() => {
    if (!active || !userId) {
      return
    }
    return startClientSearchWorkers()
  }, [active, userId])
}
