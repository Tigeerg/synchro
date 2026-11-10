/**
 * Pure state machine for the composer's "stop recording, then send" flow.
 *
 * When the user hits Enter / the Send button while the mic is recording, we want
 * to stop recognition (its transcript lands in the draft asynchronously) and then
 * send the message. These helpers keep the decision logic free of timers and DOM so
 * it can be unit-tested; the scheduling lives in `useStopAndSend`.
 */

export interface StopAndSendSession {
  /** True while we are waiting for the transcript to settle before sending. */
  pending: boolean
  /** The draft content from the last observed update. */
  lastDraft: string
  /** Whether we have seen non-empty draft content (typed or from transcription). */
  hasContent: boolean
}

/**
 * Open a stop-and-send session. `currentDraft` is whatever the field holds right
 * now (so already-typed text or interim transcript is still sendable).
 */
export function startStopAndSend(currentDraft: string): StopAndSendSession {
  return {
    pending: true,
    lastDraft: currentDraft,
    hasContent: currentDraft.trim().length > 0,
  }
}

/**
 * Record a draft update while a session is pending. Marks the session as having
 * content once any non-empty text appears (the transcript arriving counts).
 */
export function observeDraft(
  session: StopAndSendSession,
  draft: string,
): StopAndSendSession {
  if (!session.pending || draft === session.lastDraft) {
    return session
  }
  return {
    ...session,
    lastDraft: draft,
    hasContent: session.hasContent || draft.trim().length > 0,
  }
}

export interface StopAndSendResult {
  /** Whether the message should be sent now. */
  sent: boolean
  /** Non-empty only when `sent`; guards against sending an empty message. */
  content: string
}

/**
 * Decide the outcome once the session has settled (transcript delivered, recording
 * stopped). Never sends when the field holds no text — an empty transcription must
 * not produce a message.
 */
export function finalizeStopAndSend(
  session: StopAndSendSession,
  draft: string,
): StopAndSendResult {
  if (!session.pending) {
    return { sent: false, content: '' }
  }
  const content = draft.trim()
  return {
    sent: session.hasContent && content.length > 0,
    content,
  }
}
