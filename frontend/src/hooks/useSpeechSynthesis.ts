import { useCallback, useEffect, useRef, useState } from 'react'
import { stripMarkdownForSpeech, truncateForSpeech } from '../lib/speech'

export interface SpeechSynthesisState {
  supported: boolean
  speaking: boolean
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

export function useSpeechSynthesis(lang: string): SpeechSynthesisState {
  const supported = isSpeechSynthesisSupported()
  const [speaking, setSpeaking] = useState(false)
  const utteranceRef = useRef<SpeechSynthesisUtterance | null>(null)

  const stop = useCallback((): void => {
    if (!supported) {
      return
    }
    window.speechSynthesis.cancel()
    utteranceRef.current = null
    setSpeaking(false)
  }, [supported])

  useEffect(() => {
    return () => {
      if (supported) {
        window.speechSynthesis.cancel()
      }
    }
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

      const utterance = new SpeechSynthesisUtterance(cleanText)
      utterance.lang = lang
      utterance.onend = (): void => {
        if (utteranceRef.current === utterance) {
          utteranceRef.current = null
          setSpeaking(false)
        }
      }
      utterance.onerror = (): void => {
        if (utteranceRef.current === utterance) {
          utteranceRef.current = null
          setSpeaking(false)
        }
      }

      utteranceRef.current = utterance
      setSpeaking(true)
      try {
        window.speechSynthesis.speak(utterance)
      } catch {
        utteranceRef.current = null
        setSpeaking(false)
      }
    },
    [lang, supported],
  )

  return { supported, speaking, speak, stop }
}
