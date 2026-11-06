import { useCallback, useEffect, useRef, useState } from 'react'
import { stripMarkdownForSpeech, truncateForSpeech } from '../lib/speech'
import { pickBestVoice, readVoiceSettings } from '../lib/voiceSettings'

export interface SpeechSynthesisState {
  supported: boolean
  speaking: boolean
  voices: SpeechSynthesisVoice[]
  activeVoiceName: string | null
  speak: (text: string) => void
  stop: () => void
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

export function useSpeechSynthesis(lang: string): SpeechSynthesisState {
  const supported = isSpeechSynthesisSupported()
  const [speaking, setSpeaking] = useState(false)
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>(() =>
    supported ? readVoices() : [],
  )
  const [activeVoiceName, setActiveVoiceName] = useState<string | null>(null)
  const utteranceRef = useRef<SpeechSynthesisUtterance | null>(null)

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

  const stop = useCallback((): void => {
    if (!supported) {
      return
    }
    window.speechSynthesis.cancel()
    utteranceRef.current = null
    setSpeaking(false)
    setActiveVoiceName(null)
  }, [supported])

  const speak = useCallback(
    (text: string): void => {
      if (!supported) {
        return
      }
      const cleanText = truncateForSpeech(stripMarkdownForSpeech(text))
      if (!cleanText) {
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

  return { supported, speaking, voices, activeVoiceName, speak, stop }
}
