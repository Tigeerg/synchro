import { useCallback, useEffect, useRef, useState } from 'react'
import { speechApi } from '../api/endpoints'
import type { SpeechVoice } from '../api/types'
import { stripMarkdownForSpeech, truncateForSpeech } from '../lib/speech'
import {
  pickBestVoice,
  readVoiceSettings,
  type VoiceEngine,
} from '../lib/voiceSettings'

export interface SpeechSynthesisState {
  /** Browser Web Speech synthesis is available in this environment. */
  supported: boolean
  speaking: boolean
  /** Browser (Web Speech) voices, for the browser engine voice picker. */
  voices: SpeechSynthesisVoice[]
  activeVoiceName: string | null
  speak: (text: string) => void
  stop: () => void
  /** Currently configured voice engine (browser or server). */
  engine: VoiceEngine
  /** Server-side neural (Piper) voices, for the server engine voice picker. */
  serverVoices: SpeechVoice[]
  serverVoicesLoading: boolean
  /** A short i18n key to surface to the user (e.g. a server→browser fallback), or null. */
  noticeKey: string | null
  clearNotice: () => void
  /** Force a fresh server voice catalogue fetch (e.g. after a transient error). */
  reloadServerVoices: () => void
}

function isSpeechSynthesisSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    'speechSynthesis' in window &&
    typeof SpeechSynthesisUtterance !== 'undefined'
  )
}

function readVoices(): SpeechSynthesisVoice[] {
  try {
    return window.speechSynthesis.getVoices()
  } catch {
    return []
  }
}

// The server voice catalogue is the same for every hook instance, so we share a
// single fetch across all mounted components (message bubbles, settings section).
let serverVoicesCache: SpeechVoice[] = []
let serverVoicesLoad: Promise<SpeechVoice[]> | null = null

function loadServerVoices(): Promise<SpeechVoice[]> {
  if (!serverVoicesLoad) {
    // Some test suites stub api/endpoints without speechApi; degrade gracefully.
    if (!speechApi) {
      serverVoicesCache = []
      return Promise.resolve([])
    }
    serverVoicesLoad = speechApi
      .voices()
      .then((result) => {
        serverVoicesCache = result.items
        return result.items
      })
      .catch((error) => {
        serverVoicesLoad = null
        throw error
      })
  }
  return serverVoicesLoad
}

export function useSpeechSynthesis(lang: string): SpeechSynthesisState {
  const supported = isSpeechSynthesisSupported()
  const [speaking, setSpeaking] = useState(false)
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>(() =>
    supported ? readVoices() : [],
  )
  const [activeVoiceName, setActiveVoiceName] = useState<string | null>(null)
  const [engine, setEngine] = useState<VoiceEngine>(() => readVoiceSettings().engine)
  const [serverVoices, setServerVoices] = useState<SpeechVoice[]>(serverVoicesCache)
  const [serverVoicesLoading, setServerVoicesLoading] = useState(false)
  const [noticeKey, setNoticeKey] = useState<string | null>(null)
  const utteranceRef = useRef<SpeechSynthesisUtterance | null>(null)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const objectUrlRef = useRef<string | null>(null)
  const noticeTimerRef = useRef<number | null>(null)

  useEffect(() => {
    if (!supported) {
      return
    }
    // Chrome populates the voice list asynchronously.
    const load = (): void => {
      const available = readVoices()
      if (available.length > 0) {
        setVoices(available)
      }
    }
    load()
    window.speechSynthesis.addEventListener('voiceschanged', load)
    return () => {
      window.speechSynthesis.removeEventListener('voiceschanged', load)
      window.speechSynthesis.cancel()
    }
  }, [supported])

  // Fetch the server voice catalogue once; hook instances share the result.
  useEffect(() => {
    let cancelled = false
    setServerVoicesLoading(true)
    loadServerVoices()
      .then((items) => {
        if (!cancelled) {
          setServerVoices(items)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setServerVoices([])
        }
      })
      .finally(() => {
        if (!cancelled) {
          setServerVoicesLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  const reloadServerVoices = useCallback((): void => {
    serverVoicesLoad = null
    setServerVoicesLoading(true)
    loadServerVoices()
      .then((items) => setServerVoices(items))
      .catch(() => setServerVoices([]))
      .finally(() => setServerVoicesLoading(false))
  }, [])

  useEffect(
    () => () => {
      if (noticeTimerRef.current) {
        window.clearTimeout(noticeTimerRef.current)
      }
    },
    [],
  )

  const clearNotice = useCallback((): void => {
    if (noticeTimerRef.current) {
      window.clearTimeout(noticeTimerRef.current)
      noticeTimerRef.current = null
    }
    setNoticeKey(null)
  }, [])

  const showNotice = useCallback((key: string): void => {
    setNoticeKey(key)
    if (noticeTimerRef.current) {
      window.clearTimeout(noticeTimerRef.current)
    }
    noticeTimerRef.current = window.setTimeout(() => setNoticeKey(null), 5000)
  }, [])

  const stopServer = useCallback((): void => {
    if (audioRef.current) {
      audioRef.current.pause()
      audioRef.current.onended = null
      audioRef.current.onerror = null
      audioRef.current.src = ''
      audioRef.current = null
    }
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current)
      objectUrlRef.current = null
    }
    setSpeaking(false)
  }, [])

  const stop = useCallback((): void => {
    if (audioRef.current) {
      stopServer()
      return
    }
    if (!supported) {
      return
    }
    window.speechSynthesis.cancel()
    utteranceRef.current = null
    setSpeaking(false)
    setActiveVoiceName(null)
  }, [stopServer, supported])

  const speakBrowser = useCallback(
    (cleanText: string): void => {
      if (!supported) {
        return
      }
      window.speechSynthesis.cancel()

      const settings = readVoiceSettings()
      const available = readVoices()
      const voice = pickBestVoice(available, lang, settings.voiceURI)
      const utterance = new SpeechSynthesisUtterance(cleanText)
      utterance.lang = voice?.lang ?? lang
      utterance.rate = settings.rate
      utterance.pitch = settings.pitch
      utterance.volume = 1
      if (voice) {
        utterance.voice = voice
      }
      utterance.onend = (): void => {
        if (utteranceRef.current === utterance) {
          utteranceRef.current = null
          setSpeaking(false)
          setActiveVoiceName(null)
        }
      }
      utterance.onerror = (): void => {
        if (utteranceRef.current === utterance) {
          utteranceRef.current = null
          setSpeaking(false)
          setActiveVoiceName(null)
        }
      }

      utteranceRef.current = utterance
      setActiveVoiceName(voice?.name ?? null)
      setSpeaking(true)
      try {
        window.speechSynthesis.speak(utterance)
      } catch {
        utteranceRef.current = null
        setSpeaking(false)
        setActiveVoiceName(null)
      }
    },
    [lang, supported],
  )

  // Play server-synthesized audio; on any failure fall back to the browser engine.
  const startServerSpeech = useCallback(
    async (cleanText: string, serverVoice: string): Promise<void> => {
      clearNotice()
      let blob: Blob
      try {
        blob = await speechApi.tts(cleanText, serverVoice || undefined)
      } catch {
        setSpeaking(false)
        showNotice('settings.voiceServerFallback')
        speakBrowser(cleanText)
        return
      }

      if (objectUrlRef.current) {
        URL.revokeObjectURL(objectUrlRef.current)
      }
      const url = URL.createObjectURL(blob)
      const audio = new Audio(url)
      audioRef.current = audio
      objectUrlRef.current = url
      setSpeaking(true)
      audio.onended = (): void => {
        if (audioRef.current === audio) {
          stopServer()
        }
      }
      audio.onerror = (): void => {
        if (audioRef.current === audio) {
          audioRef.current = null
          setSpeaking(false)
          if (objectUrlRef.current) {
            URL.revokeObjectURL(objectUrlRef.current)
            objectUrlRef.current = null
          }
          showNotice('settings.voiceServerFallback')
          speakBrowser(cleanText)
        }
      }
      try {
        await audio.play()
      } catch {
        stopServer()
        showNotice('settings.voiceServerFallback')
        speakBrowser(cleanText)
      }
    },
    [clearNotice, showNotice, speakBrowser, stopServer],
  )

  const speak = useCallback(
    (text: string): void => {
      const cleanText = truncateForSpeech(stripMarkdownForSpeech(text))
      if (!cleanText) {
        return
      }
      stop()
      const settings = readVoiceSettings()
      setEngine(settings.engine)
      if (settings.engine === 'server') {
        void startServerSpeech(cleanText, settings.serverVoice)
      } else {
        speakBrowser(cleanText)
      }
    },
    [speakBrowser, startServerSpeech, stop],
  )

  return {
    supported,
    speaking,
    voices,
    activeVoiceName,
    speak,
    stop,
    engine,
    serverVoices,
    serverVoicesLoading,
    noticeKey,
    clearNotice,
    reloadServerVoices,
  }
}
