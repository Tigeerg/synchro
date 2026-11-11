import { useCallback, useEffect, useRef, useState } from 'react'
import { speechApi } from '../api/endpoints'
import type { SpeechVoice } from '../api/types'
import { stripMarkdownForSpeech, truncateForSpeech } from '../lib/speech'
import { splitForSpeechChunks } from '../lib/ttsChunks'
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

/**
 * A running server-chunk playback. Either a Web Audio source node (the normal
 * path) or a legacy `HTMLAudioElement` (used when Web Audio is unavailable).
 */
type ServerPlayback =
  | { kind: 'webaudio'; source: AudioBufferSourceNode }
  | { kind: 'audio'; audio: HTMLAudioElement }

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

// Shared client-side Blob cache keyed `voice|speed|chunk` so repeated speech for
// the same chunk does not hit the network again (changing speed must not reuse
// audio synthesized for another speed). FIFO eviction, capped at 50.
const BLOB_CACHE_LIMIT = 50
const blobCache = new Map<string, Blob>()

function cacheGet(key: string): Blob | undefined {
  return blobCache.get(key)
}

function cacheSet(key: string, blob: Blob): void {
  if (blobCache.has(key)) {
    blobCache.delete(key)
  } else if (blobCache.size >= BLOB_CACHE_LIMIT) {
    const oldest = blobCache.keys().next().value
    if (oldest !== undefined) {
      blobCache.delete(oldest)
    }
  }
  blobCache.set(key, blob)
}

/**
 * Shared, singleton AudioContext used to play server-synthesized chunks.
 *
 * Browsers block `HTMLAudioElement.play()` / `AudioContext` that starts outside
 * a user gesture (e.g. after an `await fetch(...)`), so a server voice would
 * silently fall back to the browser. We instead create and `resume()` the
 * context synchronously inside the click handler (`speak()`), which counts as
 * a user gesture and unlocks Web Audio for the whole run. The context is reused
 * across calls and never closed.
 *
 * The context is module-global so every instance of the hook shares it.
 */
type AudioContextCtor = new () => AudioContext

let sharedAudioCtx: AudioContext | null = null

function getAudioContextCtor(): AudioContextCtor | null {
  if (typeof window === 'undefined') {
    return null
  }
  const w = window as typeof window & { webkitAudioContext?: AudioContextCtor }
  const Ctor: AudioContextCtor | undefined = w.AudioContext ?? w.webkitAudioContext
  return Ctor ?? null
}

/**
 * Create (or resume) the shared AudioContext. Returns `null` when Web Audio is
 * unavailable, so callers fall back to `HTMLAudioElement`. Call it synchronously
 * from the user-gesture handler to beat the autoplay policy.
 */
function ensureAudioContext(): AudioContext | null {
  const Ctor = getAudioContextCtor()
  if (!Ctor) {
    return null
  }
  if (!sharedAudioCtx) {
    try {
      sharedAudioCtx = new Ctor()
    } catch {
      return null
    }
  }
  if (sharedAudioCtx.state === 'suspended') {
    void sharedAudioCtx.resume()
  }
  return sharedAudioCtx
}

/**
 * Test-only hook to drop the shared AudioContext so a test can simulate an
 * environment without Web Audio. Not part of the public hook API.
 */
export function __resetSharedAudioContextForTests(): void {
  sharedAudioCtx = null
}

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
  // Guards the async server run: each speak() bumps a generation; stale
  // callbacks (from an aborted/stopped run) exit early.
  const serverGenRef = useRef(0)
  const serverControllerRef = useRef<AbortController | null>(null)
  // The currently playing Web Audio source node, so stop() can halt it.
  const serverSourceRef = useRef<AudioBufferSourceNode | null>(null)
  // Lets stop() resolve the Promise an Audio playback is awaiting.
  const endResolveRef = useRef<(() => void) | null>(null)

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
    serverGenRef.current += 1
    serverControllerRef.current?.abort()
    serverControllerRef.current = null
    if (serverSourceRef.current) {
      try {
        serverSourceRef.current.stop()
      } catch {
        // Already stopped or never started — ignore.
      }
      serverSourceRef.current.onended = null
      serverSourceRef.current = null
    }
    if (audioRef.current) {
      audioRef.current.pause()
      audioRef.current.onended = null
      audioRef.current.onerror = null
      audioRef.current.src = ''
      audioRef.current = null
    }
    endResolveRef.current?.()
    endResolveRef.current = null
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current)
      objectUrlRef.current = null
    }
    setSpeaking(false)
  }, [])

  const stop = useCallback((): void => {
    if (audioRef.current || serverControllerRef.current || serverSourceRef.current) {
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

  // Play server-synthesized audio in small chunks, pre-fetching the next chunk
  // while the current one plays. The first chunk starts as soon as it is ready,
  // so the user hears the voice after ~1–2 s instead of waiting for the whole
  // text to be synthesized. Chunks play through the shared Web Audio context
  // (`ctx`), which is created/resumed inside the user-gesture `speak()` call so
  // the autoplay policy does not block it.
  const startServerSpeech = useCallback(
    async (
      cleanText: string,
      serverVoice: string,
      ctx: AudioContext | null,
      speed: number,
    ): Promise<void> => {
      clearNotice()
      const chunks = splitForSpeechChunks(cleanText)
      if (chunks.length === 0) {
        return
      }
      const generation = serverGenRef.current + 1
      serverGenRef.current = generation
      const controller = new AbortController()
      serverControllerRef.current = controller
      setSpeaking(true)

      const getBlob = async (chunk: string): Promise<Blob> => {
        const key = `${serverVoice}|${speed}|${chunk}`
        const cached = cacheGet(key)
        if (cached) {
          return cached
        }
        // Never wait forever: a stalled synth request aborts and the caller
        // falls back to the browser voice instead of hanging.
        const timeoutController = new AbortController()
        const timer = window.setTimeout(() => timeoutController.abort(), 20_000)
        const onOuterAbort = (): void => timeoutController.abort()
        controller.signal.addEventListener('abort', onOuterAbort)
        try {
          const blob = await speechApi.tts(
            chunk,
            serverVoice || undefined,
            timeoutController.signal,
            speed,
          )
          cacheSet(key, blob)
          return blob
        } finally {
          window.clearTimeout(timer)
          controller.signal.removeEventListener('abort', onOuterAbort)
        }
      }

      const fallback = (): void => {
        setSpeaking(false)
        showNotice('settings.voiceServerFallback')
        speakBrowser(cleanText)
      }

      // Stop the server run and surface an autoplay-block hint after one
      // retry: the user needs to click the play action once more to let the
      // browser unlock audio.
      const blocked = (): void => {
        serverControllerRef.current?.abort()
        serverControllerRef.current = null
        setSpeaking(false)
        showNotice('settings.voiceBlockedHint')
      }

      // Returns a started ServerPlayback, `null` when the run was superseded or
      // aborted (caller stops silently), or `'blocked'` when the chunk could not
      // be decoded/started (autoplay blocked or bad audio data).
      const startChunk = async (chunk: string): Promise<ServerPlayback | 'blocked' | null> => {
        let blob: Blob
        try {
          blob = await getBlob(chunk)
        } catch (error) {
          if (controller.signal.aborted) {
            return null
          }
          // Fetch/timeout failure — let the outer catch decide (browser fallback).
          throw error
        }
        if (serverGenRef.current !== generation || controller.signal.aborted) {
          return null
        }

        if (ctx) {
          let arrayBuffer: ArrayBuffer
          try {
            arrayBuffer = await blob.arrayBuffer()
          } catch {
            return 'blocked'
          }
          if (serverGenRef.current !== generation || controller.signal.aborted) {
            return null
          }
          let buffer: AudioBuffer
          try {
            buffer = await ctx.decodeAudioData(arrayBuffer)
          } catch {
            return 'blocked'
          }
          if (serverGenRef.current !== generation || controller.signal.aborted) {
            return null
          }
          const source = ctx.createBufferSource()
          source.buffer = buffer
          source.connect(ctx.destination)
          serverSourceRef.current = source
          setSpeaking(true)
          try {
            source.start()
          } catch {
            serverSourceRef.current = null
            return 'blocked'
          }
          return { kind: 'webaudio', source }
        }

        // Web Audio unavailable: fall back to the legacy HTMLAudioElement path.
        if (objectUrlRef.current) {
          URL.revokeObjectURL(objectUrlRef.current)
          objectUrlRef.current = null
        }
        const url = URL.createObjectURL(blob)
        const audio = new Audio(url)
        audioRef.current = audio
        objectUrlRef.current = url
        setSpeaking(true)
        try {
          await audio.play()
        } catch {
          if (audioRef.current === audio) {
            audioRef.current = null
          }
          return 'blocked'
        }
        return { kind: 'audio', audio }
      }

      // Resolves `true` when the chunk finished playing normally, `false` when
      // it was cut short (stop(), new speak, superseding generation).
      const waitChunkEnd = (playback: ServerPlayback): Promise<boolean> => {
        return new Promise<boolean>((resolve) => {
          endResolveRef.current = () => resolve(false)
          if (playback.kind === 'webaudio') {
            playback.source.onended = (): void => resolve(true)
          } else {
            playback.audio.onended = (): void => resolve(true)
            playback.audio.onerror = (): void => resolve(true)
          }
        })
      }

      let playIndex = -1
      let blockedRetried = false
      try {
        for (let i = 0; i < chunks.length; i += 1) {
          playIndex = i
          const playback = await startChunk(chunks[i].text)
          if (playback === null) {
            // Superseded or aborted — leave silently.
            return
          }
          if (playback === 'blocked') {
            if (serverGenRef.current !== generation) return
            // Browsers may still block the very first play; resume the context
            // once and retry this chunk before giving up.
            if (!blockedRetried && ctx) {
              blockedRetried = true
              void ctx.resume()
              i -= 1
              continue
            }
            blocked()
            return
          }
          // The current chunk is now playing: pre-fetch the next one so the
          // gap between chunks is minimal. We only await it after this chunk
          // finishes.
          const nextChunk = chunks[i + 1]
          const prefetch = nextChunk
            ? getBlob(nextChunk.text).catch(() => undefined)
            : Promise.resolve(undefined)
          const finished = await waitChunkEnd(playback)
          if (!finished) return
          if (serverGenRef.current !== generation) return
          await prefetch
          // Natural silence between chunks (sentence / paragraph pauses) so the
          // speech does not merge into one run-on stream.
          if (nextChunk && chunks[i].pauseMs > 0) {
            await new Promise<void>((resolve) =>
              window.setTimeout(resolve, chunks[i].pauseMs),
            )
            if (serverGenRef.current !== generation || controller.signal.aborted) return
          }
        }
      } catch {
        // Fetch or playback failure for some chunk.
        if (serverGenRef.current !== generation) return
        serverControllerRef.current?.abort()
        serverControllerRef.current = null
        if (playIndex === 0) {
          fallback()
        } else {
          setSpeaking(false)
          showNotice('settings.voiceServerFallback')
        }
        return
      }

      stopServer()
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
        // Unlock Web Audio synchronously inside the user gesture, before any
        // `await`, so the autoplay policy does not block server-voice playback.
        const ctx = ensureAudioContext()
        void startServerSpeech(cleanText, settings.serverVoice, ctx, settings.rate)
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
