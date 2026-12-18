import { useCallback, useState } from 'react'
import type { Conversation, UpdateConversationRequest } from '../api/types'

export const PLAN_APPROVED_MESSAGE = 'План утверждён — выполняй'

interface UsePlanApprovalParams {
  conversation: Conversation | null
  patchConversation: (patch: UpdateConversationRequest) => Promise<boolean>
  sendMessage: (content: string) => void
}

export interface PlanApproval {
  approving: boolean
  approve: () => Promise<boolean>
}

/**
 * Approves the chat's plan: turns plan_mode off first, then sends the fixed
 * continuation message through the regular send path. If the PATCH fails the
 * message is not sent and `approve` resolves false so the caller can show an
 * error.
 */
export function usePlanApproval({
  conversation,
  patchConversation,
  sendMessage,
}: UsePlanApprovalParams): PlanApproval {
  const [approving, setApproving] = useState(false)

  const approve = useCallback(async (): Promise<boolean> => {
    if (!conversation || approving) {
      return false
    }
    setApproving(true)
    try {
      const ok = await patchConversation({ plan_mode: false })
      if (!ok) {
        return false
      }
      sendMessage(PLAN_APPROVED_MESSAGE)
      return true
    } catch {
      return false
    } finally {
      setApproving(false)
    }
  }, [approving, conversation, patchConversation, sendMessage])

  return { approving, approve }
}
