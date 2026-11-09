import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'

const STICK_THRESHOLD = 96

export interface AutoScrollState {
  atBottom: boolean
  scrollToBottom: (behavior?: ScrollBehavior) => void
  scrollOnce: (behavior?: ScrollBehavior) => void
  /** Scroll to an absolute offset without sticking to the bottom. */
  scrollToPosition: (top: number, behavior?: ScrollBehavior) => void
}

function nearBottom(element: HTMLElement): boolean {
  const distance = element.scrollHeight - element.scrollTop - element.clientHeight
  return distance < STICK_THRESHOLD
}

/**
 * Scroll management for the message list.
 *
 * - `enabled` (the autoscroll setting): when true the list follows new content
 *   while the user stays near the bottom; when false it never drags the scroll
 *   position during a stream, so the user can read undisturbed.
 * - `scrollToBottom` jumps and keeps following until the next manual scroll.
 * - `scrollOnce` jumps but does not follow (used to reveal the user's own
 *   message on send when autoscroll is off).
 * - `atBottom` is recomputed on scroll and on every revision, so the
 *   "scroll to latest" button appears exactly when fresh content is off-screen.
 */
export function useAutoScroll(
  ref: RefObject<HTMLDivElement>,
  revision: string | number,
  enabled = true,
): AutoScrollState {
  const [atBottom, setAtBottom] = useState(true)
  const stickRef = useRef(true)

  useEffect(() => {
    const element = ref.current
    if (!element) {
      return
    }
    function handleScroll(): void {
      if (!element) {
        return
      }
      const isNear = nearBottom(element)
      stickRef.current = enabled && isNear
      setAtBottom(isNear)
    }
    handleScroll()
    element.addEventListener('scroll', handleScroll, { passive: true })
    return () => element.removeEventListener('scroll', handleScroll)
    // `revision` is a dependency on purpose: the scroll container can be
    // remounted (chat switch), and the listener must re-bind to the new node
    // or the "scroll to latest" button stops updating after the first remount.
  }, [ref, enabled, revision])

  useEffect(() => {
    const element = ref.current
    if (!element) {
      return
    }
    if (enabled && stickRef.current) {
      element.scrollTop = element.scrollHeight
      setAtBottom(true)
      return
    }
    // Fresh content while not following: surface whether the user is still near
    // the bottom so the "scroll to latest" button shows once they scrolled up.
    setAtBottom(nearBottom(element))
  }, [ref, revision, enabled])

  const scrollToBottom = useCallback(    (behavior: ScrollBehavior = 'smooth'): void => {
      const element = ref.current
      if (!element) {
        return
      }
      stickRef.current = true
      setAtBottom(true)
      element.scrollTo({ top: element.scrollHeight, behavior })
    },
    [ref],
  )

  const scrollOnce = useCallback(
    (behavior: ScrollBehavior = 'smooth'): void => {
      const element = ref.current
      if (!element) {
        return
      }
      stickRef.current = false
      setAtBottom(true)
      element.scrollTo({ top: element.scrollHeight, behavior })
    },
    [ref],
  )

  const scrollToPosition = useCallback(
    (top: number, behavior: ScrollBehavior = 'smooth'): void => {
      const element = ref.current
      if (!element) {
        return
      }
      // Reveal a position without following subsequent streamed content.
      stickRef.current = false
      setAtBottom(nearBottom(element))
      element.scrollTo({ top, behavior })
    },
    [ref],
  )

  return { atBottom, scrollToBottom, scrollOnce, scrollToPosition }
}
