import { useCallback, useEffect, useRef } from 'react'
import {
  finalizeStopAndSend,
  observeDraft,
  startStopAndSend,
} from '../lib/voiceSend'

interface UseStopAndSendOptions {
  /** Current composer draft (updated via props; also changed by the transcript). */
  draft: string
  /** Whether the recognizer is still recording / delivering. */
  listening: boolean
  /** Called to actually send the message (parent owns the real send logic). */
  onSend: () => void
  /** Stops recognition so the pending transcript is finalised into the draft. */
  stopRecognition: () => void
  /** How long to wait after the draft stops changing before sending. */
  settleMs?: number
  /** Max settle re-checks while still listening, before giving up and sending anyway. */
  maxSettleAttempts?: number
}

/**
 * "Stop recording, then send" helper for the composer.
 *
 * The mic transcript arrives asynchronously (native Web Speech on `stop()`, or a
 * server round-trip for the fallback STT), so we cannot send immediately. We stop
 * recognition, then watch the draft: every change re-arms a settle timer and we only
 * finalise once the recognizer is no longer delivering and the text has stabilised.
 * `finalizeStopAndSend` guarantees we never send an empty message.
 */
export function useStopAndSend({
  draft,
  listening,
  onSend,
  stopRecognition,
  settleMs = 250,
  maxSettleAttempts = 40,
}: UseStopAndSendOptions): { requestStopAndSend: () => void } {
  const draftRef = useRef(draft)
  const listeningRef = useRef(listening)
  const onSendRef = useRef(onSend)
  const stopRef = useRef(stopRecognition)
  const sessionRef = useRef<ReturnType<typeof startStopAndSend> | null>(null)
  const attemptsRef = useRef(0)
  const timerRef = useRef<number | null>(null)

  draftRef.current = draft
  listeningRef.current = listening
  onSendRef.current = onSend
  stopRef.current = stopRecognition

  // Each time the draft changes (interim or final transcript landing) re-arm the
  // settle timer so we only send once the transcript has stabilised.
  useEffect(() => {
    const session = sessionRef.current
    if (!session?.pending) {
      return
    }
    sessionRef.current = observeDraft(session, draft)
    schedule()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `schedule` is stable via refs.
  }, [draft])

  useEffect(
    () => () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current)
        timerRef.current = null
      }
    },
    [],
  )

  const schedule = (): void => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current)
    }
    attemptsRef.current += 1
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null
      finalize()
    }, settleMs)
  }

  const finalize = (): void => {
    const session = sessionRef.current
    if (!session?.pending) {
      return
    }
    // Server STT resolves only after a network round-trip, so keep waiting while
    // the recognizer is still delivering — up to a cap so we never loop forever.
    if (listeningRef.current && attemptsRef.current < maxSettleAttempts) {
      schedule()
      return
    }
    const result = finalizeStopAndSend(session, draftRef.current)
    sessionRef.current = { ...session, pending: false }
    if (result.sent) {
      onSendRef.current()
    }
  }

  const requestStopAndSend = useCallback((): void => {
    stopRef.current()
    sessionRef.current = startStopAndSend(draftRef.current)
    attemptsRef.current = 0
    schedule()
  }, [])

  return { requestStopAndSend }
}
