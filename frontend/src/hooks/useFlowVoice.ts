import { useCallback, useEffect, useRef, useState } from 'react'
import type { Message, SpeechVoice } from '../api/types'
import type { SupportedLanguage } from '../i18n/language'
import { MAX_MESSAGE_LENGTH } from '../lib/constants'
import { speechLocale, transcriptWithPrefix } from '../lib/speech'
import type { VoiceEngine } from '../lib/voiceSettings'
import { useSpeechRecognition } from './useSpeechRecognition'
import { useSpeechSynthesis } from './useSpeechSynthesis'

interface UseFlowVoiceOptions {
  language: SupportedLanguage
  conversationId: string | undefined
  draft: string
  setDraft: (value: string) => void
  lastAssistant: Message | null
}

export interface FlowVoiceState {
  recognitionSupported: boolean
  listening: boolean
  recognitionErrorKey: string | null
  toggleRecognition: () => void
  stopRecognition: () => void
  synthesisSupported: boolean
  speechEnabled: boolean
  speaking: boolean
  toggleSpeech: () => void
  stopSpeaking: () => void
  /** Voices available for the active language, for the voice picker. */
  voices: SpeechSynthesisVoice[]
  /** Server-side neural voices for the voice picker when the server engine is selected. */
  serverVoices: SpeechVoice[]
  serverVoicesLoading: boolean
  reloadServerVoices: () => void
  engine: VoiceEngine
  /** Speak an arbitrary phrase (used to test the selected voice). */
  speak: (text: string) => void
  noticeKey: string | null
  clearNotice: () => void
}

export function useFlowVoice({
  language,
  conversationId,
  draft,
  setDraft,
  lastAssistant,
}: UseFlowVoiceOptions): FlowVoiceState {
  const draftRef = useRef(draft)
  const baseDraftRef = useRef('')
  const lastAssistantId = lastAssistant?.id ?? null
  const lastAssistantIdRef = useRef(lastAssistantId)
  const spokenBaselineRef = useRef<string | null>(lastAssistantId)
  const [speechEnabled, setSpeechEnabled] = useState(false)
  const speechEnabledRef = useRef(speechEnabled)
  const lang = speechLocale(language)

  draftRef.current = draft
  lastAssistantIdRef.current = lastAssistantId
  speechEnabledRef.current = speechEnabled

  const recognition = useSpeechRecognition({
    lang,
    onTranscript: (transcript) => {
      const next = transcriptWithPrefix(baseDraftRef.current, transcript)
      setDraft(next.slice(0, MAX_MESSAGE_LENGTH))
    },
  })

  const synthesis = useSpeechSynthesis(lang)

  useEffect(() => {
    if (!lastAssistant) {
      return
    }
    const previous = spokenBaselineRef.current
    spokenBaselineRef.current = lastAssistant.id
    if (previous !== lastAssistant.id && speechEnabledRef.current) {
      synthesis.speak(lastAssistant.content)
    }
  }, [lastAssistant, synthesis.speak])

  useEffect(() => {
    recognition.stop()
    synthesis.stop()
    baseDraftRef.current = ''
    spokenBaselineRef.current = lastAssistantIdRef.current
    setSpeechEnabled(false)
  }, [conversationId, recognition.stop, synthesis.stop])

  const toggleRecognition = useCallback((): void => {
    if (!recognition.supported) {
      return
    }
    if (recognition.listening) {
      recognition.stop()
      return
    }
    baseDraftRef.current = draftRef.current
    recognition.clearError()
    recognition.start()
  }, [
    recognition.clearError,
    recognition.listening,
    recognition.start,
    recognition.stop,
    recognition.supported,
  ])

  const toggleSpeech = useCallback((): void => {
    if (!synthesis.supported) {
      return
    }
    if (speechEnabledRef.current) {
      setSpeechEnabled(false)
      synthesis.stop()
      return
    }
    spokenBaselineRef.current = lastAssistantIdRef.current
    setSpeechEnabled(true)
  }, [synthesis.stop, synthesis.supported])

  return {
    recognitionSupported: recognition.supported,
    listening: recognition.listening,
    recognitionErrorKey: recognition.errorKey,
    toggleRecognition,
    stopRecognition: recognition.stop,
    synthesisSupported: synthesis.supported,
    speechEnabled,
    speaking: synthesis.speaking,
    toggleSpeech,
    stopSpeaking: synthesis.stop,
    voices: synthesis.voices,
    serverVoices: synthesis.serverVoices,
    serverVoicesLoading: synthesis.serverVoicesLoading,
    reloadServerVoices: synthesis.reloadServerVoices,
    engine: synthesis.engine,
    speak: synthesis.speak,
    noticeKey: synthesis.noticeKey,
    clearNotice: synthesis.clearNotice,
  }
}
