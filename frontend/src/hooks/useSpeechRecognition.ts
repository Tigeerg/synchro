import { useCallback, useEffect, useRef, useState } from 'react'
import { speechApi } from '../api/endpoints'
import { startAudioCapture, supportsServerRecording, type AudioCapture } from '../lib/audioPcm'
import { transcriptWithPrefix } from '../lib/speech'

export type SpeechRecognitionErrorCode =
  | 'notAllowed'
  | 'noSpeech'
  | 'audioCapture'
  | 'network'
  | 'failed'

interface SpeechRecognitionResultEventLike extends Event {
  readonly resultIndex: number
  readonly results: SpeechRecognitionResultList
}

interface SpeechRecognitionErrorEventLike extends Event {
  readonly error: string
}

interface SpeechRecognitionLike {
  lang: string
  continuous: boolean
  interimResults: boolean
  start: () => void
  stop: () => void
  abort: () => void
  onstart: (() => void) | null
  onend: (() => void) | null
  onresult: ((event: SpeechRecognitionResultEventLike) => void) | null
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null
}

type SpeechRecognitionConstructor = new () => SpeechRecognitionLike

interface SpeechRecognitionWindow extends Window {
  SpeechRecognition?: SpeechRecognitionConstructor
  webkitSpeechRecognition?: SpeechRecognitionConstructor
}

export interface UseSpeechRecognitionOptions {
  lang: string
  onTranscript: (transcript: string, isFinal: boolean) => void
}

export interface SpeechRecognitionState {
  supported: boolean
  listening: boolean
  interim: string
  errorKey: string | null
  start: () => void
  stop: () => void
  clearError: () => void
}

const ERROR_KEYS: Record<SpeechRecognitionErrorCode, string> = {
  notAllowed: 'flow.voice.errorNotAllowed',
  noSpeech: 'flow.voice.errorNoSpeech',
  audioCapture: 'flow.voice.errorAudioCapture',
  network: 'flow.voice.errorNetwork',
  failed: 'flow.voice.errorFailed',
}

function getSpeechRecognitionConstructor(): SpeechRecognitionConstructor | null {
  if (typeof window === 'undefined') {
    return null
  }
  const speechWindow = window as SpeechRecognitionWindow
  return speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition ?? null
}

/**
 * Whether the browser's native Web Speech recognition is *actually* usable.
 *
 * Opera (Chromium-based) exposes `webkitSpeechRecognition` as a stub but ships no
 * recognition service, so it exists yet never produces events or results. Trusting
 * mere presence would send Opera down a dead native path with no text and no error.
 * Only browsers with a working service (Chrome, Edge, Safari) count as usable.
 */
export function isNativeSpeechUsable(
  constructor: SpeechRecognitionConstructor | null,
  ua?: string,
): boolean {
  if (!constructor || typeof navigator === 'undefined') {
    return false
  }
  const agent = ua ?? navigator.userAgent ?? ''
  // Opera / Opera GX expose the prefixed stub without a working service.
  if (/\b(?:OPR|Opera)\b/i.test(agent)) {
    return false
  }
  return /\b(?:Chrome|Edg|Safari)\b/i.test(agent)
}

function mapSpeechError(error: string): SpeechRecognitionErrorCode | null {
  switch (error) {
    case 'not-allowed':
    case 'service-not-allowed':
      return 'notAllowed'
    case 'no-speech':
      return 'noSpeech'
    case 'audio-capture':
      return 'audioCapture'
    case 'network':
      return 'network'
    case 'aborted':
      return null
    default:
      return 'failed'
  }
}

function mapCaptureError(error: unknown): SpeechRecognitionErrorCode {
  const name =
    typeof error === 'object' && error !== null && 'name' in error
      ? String((error as { name?: unknown }).name)
      : ''
  if (name === 'NotAllowedError' || name === 'SecurityError') {
    return 'notAllowed'
  }
  if (
    name === 'NotFoundError' ||
    name === 'NotReadableError' ||
    name === 'OverconstrainedError'
  ) {
    return 'audioCapture'
  }
  return 'failed'
}

export function useSpeechRecognition({
  lang,
  onTranscript,
}: UseSpeechRecognitionOptions): SpeechRecognitionState {
  const constructorRef = useRef<SpeechRecognitionConstructor | null>(
    getSpeechRecognitionConstructor(),
  )
  // Whether the native recognizer is actually usable (not an Opera stub).
  const nativeUsableRef = useRef<boolean>(
    isNativeSpeechUsable(constructorRef.current),
  )
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null)
  const captureRef = useRef<AudioCapture | null>(null)
  const serverModeRef = useRef(false)
  const wantedRef = useRef(false)
  const langRef = useRef(lang)
  const onTranscriptRef = useRef(onTranscript)
  const finalTextRef = useRef('')
  const [serverEnabled, setServerEnabled] = useState(false)
  const [listening, setListening] = useState(false)
  const [interim, setInterim] = useState('')
  const [errorCode, setErrorCode] = useState<SpeechRecognitionErrorCode | null>(null)

  langRef.current = lang
  onTranscriptRef.current = onTranscript

  // Ask the server whether it can transcribe audio (fallback when the native
  // Web Speech API is missing or unusable, e.g. Opera's stub).
  useEffect(() => {
    if (nativeUsableRef.current || !supportsServerRecording()) {
      return
    }
    let alive = true
    speechApi
      .sttCapabilities()
      .then((capabilities) => {
        if (alive) {
          setServerEnabled(capabilities.enabled)
        }
      })
      .catch(() => {
        // Leave disabled; the mic simply stays hidden.
      })
    return () => {
      alive = false
    }
  }, [])

  const clearError = useCallback((): void => {
    setErrorCode(null)
  }, [])

  const stop = useCallback((): void => {
    wantedRef.current = false
    if (serverModeRef.current) {
      const capture = captureRef.current
      captureRef.current = null
      serverModeRef.current = false
      if (!capture) {
        setListening(false)
        return
      }
      capture
        .stop()
        .then(async (pcm) => {
          try {
            const text = await speechApi.stt(pcm, 16000)
            if (text) {
              onTranscriptRef.current(text, true)
            }
          } catch {
            setErrorCode('network')
          }
          setListening(false)
          setInterim('')
        })
        .catch(() => {
          setErrorCode('audioCapture')
          setListening(false)
          setInterim('')
        })
      return
    }
    recognitionRef.current?.stop()
  }, [])

  const startServer = useCallback(async (): Promise<void> => {
    if (!supportsServerRecording() || !serverEnabled) {
      setErrorCode('failed')
      return
    }
    wantedRef.current = true
    setErrorCode(null)
    setInterim('')
    setListening(true)
    try {
      const capture = await startAudioCapture()
      if (!wantedRef.current) {
        capture.cancel()
        return
      }
      captureRef.current = capture
      serverModeRef.current = true
    } catch (error) {
      wantedRef.current = false
      serverModeRef.current = false
      setListening(false)
      setErrorCode(mapCaptureError(error))
    }
  }, [serverEnabled])

  const start = useCallback((): void => {
    if (!nativeUsableRef.current) {
      void startServer()
      return
    }
    const Recognition = constructorRef.current
    if (!Recognition) {
      void startServer()
      return
    }

    recognitionRef.current?.abort()

    const recognition = new Recognition()
    recognition.lang = langRef.current
    recognition.continuous = true
    recognition.interimResults = true
    finalTextRef.current = ''
    setErrorCode(null)
    setInterim('')

    recognition.onstart = (): void => {
      if (recognitionRef.current === recognition) {
        setListening(true)
      }
    }

    recognition.onresult = (event): void => {
      if (recognitionRef.current !== recognition) {
        return
      }
      let finalText = ''
      let interimText = ''
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index]
        const alternative = result?.[0]
        const text = alternative?.transcript ?? ''
        if (result?.isFinal) {
          finalText = transcriptWithPrefix(finalText, text)
        } else {
          interimText = transcriptWithPrefix(interimText, text)
        }
      }

      if (finalText) {
        finalTextRef.current = transcriptWithPrefix(finalTextRef.current, finalText)
      }
      setInterim(interimText)

      if (finalText || interimText) {
        const combined = transcriptWithPrefix(finalTextRef.current, interimText)
        onTranscriptRef.current(combined, interimText.length === 0)
      }
    }

    recognition.onerror = (event): void => {
      if (recognitionRef.current !== recognition) {
        return
      }
      setErrorCode(mapSpeechError(event.error))
      setListening(false)
    }

    recognition.onend = (): void => {
      if (recognitionRef.current !== recognition) {
        return
      }
      setListening(false)
      setInterim('')
      recognitionRef.current = null
    }

    recognitionRef.current = recognition
    try {
      recognition.start()
    } catch {
      recognitionRef.current = null
      setErrorCode('failed')
    }
  }, [startServer])

  useEffect(() => {
    return () => {
      wantedRef.current = false
      recognitionRef.current?.abort()
      recognitionRef.current = null
      captureRef.current?.cancel()
      captureRef.current = null
      serverModeRef.current = false
    }
  }, [])

  return {
    supported: nativeUsableRef.current || serverEnabled,
    listening,
    interim,
    errorKey: errorCode ? ERROR_KEYS[errorCode] : null,
    start,
    stop,
    clearError,
  }
}