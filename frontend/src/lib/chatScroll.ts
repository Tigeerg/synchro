/**
 * Per-user, per-chat scroll-position memory kept in localStorage so a chat
 * reopens where the user left off instead of jumping to the bottom. The pure
 * helpers in this file are unit-tested; the DOM work lives in the chat page.
 */

export const CHAT_SCROLL_PREFIX = 'synchro.chatScroll'

export interface ChatScrollPosition {
  /** Sequence of the topmost fully visible message, or null when none fits. */
  anchorSequence: number | null
  /**
   * Vertical offset (px) of the anchor message's top edge relative to the
   * scroll container's top edge at save time. Negative when the message starts
   * above the viewport. Used to restore the exact position instead of snapping
   * the anchor to the top edge (which shifts by up to one message height).
   */
  anchorOffset?: number | null
  /** Raw scrollTop fallback for when the anchor message is not on the page. */
  scrollTop: number
  /** When the position was last saved, milliseconds since epoch. */
  savedAt: number
}

/** Per-user storage key. A null user (anonymous) maps to null so nothing leaks. */
export function chatScrollStorageKey(userId: string | null, chatId: string): string | null {
  if (!userId) {
    return null
  }
  return `${CHAT_SCROLL_PREFIX}:${chatId}:${userId}`
}

export type RestorePlan =
  | { kind: 'bottom' }
  | { kind: 'scrollTop'; scrollTop: number }
  | { kind: 'anchor'; sequence: number; offset: number | null }

/**
 * Decide how to restore the scroll position for a freshly opened chat.
 *
 * The anchor (sequence of the previously topmost visible message) is the most
 * precise target and wins when that message is present in the currently loaded
 * page. Its saved offset lets us reproduce the exact position, preserving the
 * sub-message alignment instead of snapping the message to the top edge.
 * Otherwise we fall back to the raw scrollTop. When neither is usable the caller
 * keeps the default bottom behaviour.
 */
export function restorePlan(
  position: ChatScrollPosition | null,
  loadedAnchors: ReadonlySet<number>,
): RestorePlan {
  if (!position) {
    return { kind: 'bottom' }
  }
  if (position.anchorSequence !== null && loadedAnchors.has(position.anchorSequence)) {
    return {
      kind: 'anchor',
      sequence: position.anchorSequence,
      offset: typeof position.anchorOffset === 'number' ? position.anchorOffset : null,
    }
  }
  if (typeof position.scrollTop === 'number' && position.scrollTop > 0) {
    return { kind: 'scrollTop', scrollTop: position.scrollTop }
  }
  return { kind: 'bottom' }
}

/**
 * Compute the target scrollTop so the anchor message keeps the saved offset.
 * `elementTop` is the element's top relative to the scroll container's top at
 * the current scrollTop; `offset` is the saved relative top. The result places
 * the message at the same relative position it had when the chat was left.
 */
export function anchorScrollTop(
  elementTop: number,
  currentScrollTop: number,
  offset: number,
): number {
  return Math.max(0, elementTop + currentScrollTop - offset)
}

/**
 * Compute the target scrollTop so a message whose top sits at `elementTop`
 * (relative to the scroll container) is brought into view in the lower portion
 * of the viewport. The message stays fully visible with room below to keep
 * scrolling into the growing reply, instead of being glued to the very bottom.
 */
export function softRevealScrollTop(containerClientHeight: number, elementTop: number): number {
  return Math.max(0, elementTop - containerClientHeight * 0.4)
}

/**
 * Whether a just-sent message may re-engage bottom-following once the reply
 * streams in. Sending never pins to the absolute bottom (that pushes the
 * message off-screen), but when autoscroll is enabled and the sent message is
 * already visible near the bottom it is fine for the proximity logic in
 * useAutoScroll to take over again. When autoscroll is disabled the view must
 * never be dragged again after a draft send.
 */
export function shouldStickOnDraftSend(autoscroll: boolean): boolean {
  return autoscroll
}
