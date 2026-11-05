import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'

const STICK_THRESHOLD = 96

export interface AutoScrollState {
  atBottom: boolean
  scrollToBottom: (behavior?: ScrollBehavior) => void
}

export function useAutoScroll(
  ref: RefObject<HTMLDivElement>,
  revision: string | number,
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
      const distance = element.scrollHeight - element.scrollTop - element.clientHeight
      const nearBottom = distance < STICK_THRESHOLD
      stickRef.current = nearBottom
      setAtBottom(nearBottom)
    }
    handleScroll()
    element.addEventListener('scroll', handleScroll, { passive: true })
    return () => element.removeEventListener('scroll', handleScroll)
  }, [ref])

  useEffect(() => {
    const element = ref.current
    if (!element || !stickRef.current) {
      return
    }
    element.scrollTop = element.scrollHeight
  }, [ref, revision])

  const scrollToBottom = useCallback(
    (behavior: ScrollBehavior = 'smooth'): void => {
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

  return { atBottom, scrollToBottom }
}
