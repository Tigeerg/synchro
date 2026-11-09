export interface VoiceLike {
  name: string
  lang: string
  voiceURI: string
  localService?: boolean
  default?: boolean
}

export type VoiceEngine = 'browser' | 'server'

export interface VoiceSettings {
  voiceURI: string | null
  rate: number
  pitch: number
  /** Which synthesis engine to use: browser Web Speech or server-side neural TTS. */
  engine: VoiceEngine
  /** The selected server (neural) voice id, when `engine === 'server'`. */
  serverVoice: string
}

interface StorageLike {
  getItem: (key: string) => string | null
  setItem: (key: string, value: string) => void
}

export const VOICE_SETTINGS_STORAGE_KEY = 'synchro.voice.settings'
export const DEFAULT_VOICE_SETTINGS: VoiceSettings = {
  voiceURI: null,
  rate: 1,
  pitch: 1,
  engine: 'browser',
  serverVoice: '',
}
export const MIN_VOICE_RATE = 0.5
export const MAX_VOICE_RATE = 2
export const MIN_VOICE_PITCH = 0.5
export const MAX_VOICE_PITCH = 2

function clamp(value: unknown, min: number, max: number, fallback: number): number {
  const parsed = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(parsed)) {
    return fallback
  }
  return Math.min(max, Math.max(min, parsed))
}

function resolveStorage(storage?: StorageLike | null): StorageLike | null {
  if (storage !== undefined) {
    return storage
  }
  try {
    return typeof window !== 'undefined' ? window.localStorage : null
  } catch {
    return null
  }
}

export function normalizeVoiceSettings(value: unknown): VoiceSettings {
  if (!value || typeof value !== 'object') {
    return { ...DEFAULT_VOICE_SETTINGS }
  }
  const candidate = value as Partial<Record<keyof VoiceSettings, unknown>>
  const voiceURI =
    typeof candidate.voiceURI === 'string' && candidate.voiceURI.trim()
      ? candidate.voiceURI
      : null
  const engine: VoiceEngine =
    candidate.engine === 'server' ? 'server' : 'browser'
  const serverVoice =
    typeof candidate.serverVoice === 'string' && candidate.serverVoice.trim()
      ? candidate.serverVoice
      : ''
  return {
    voiceURI,
    rate: clamp(candidate.rate, MIN_VOICE_RATE, MAX_VOICE_RATE, DEFAULT_VOICE_SETTINGS.rate),
    pitch: clamp(
      candidate.pitch,
      MIN_VOICE_PITCH,
      MAX_VOICE_PITCH,
      DEFAULT_VOICE_SETTINGS.pitch,
    ),
    engine,
    serverVoice,
  }
}

export function readVoiceSettings(storage?: StorageLike | null): VoiceSettings {
  const target = resolveStorage(storage)
  if (!target) {
    return { ...DEFAULT_VOICE_SETTINGS }
  }
  try {
    const raw = target.getItem(VOICE_SETTINGS_STORAGE_KEY)
    if (!raw) {
      return { ...DEFAULT_VOICE_SETTINGS }
    }
    return normalizeVoiceSettings(JSON.parse(raw))
  } catch {
    return { ...DEFAULT_VOICE_SETTINGS }
  }
}

export function writeVoiceSettings(
  settings: VoiceSettings,
  storage?: StorageLike | null,
): void {
  const target = resolveStorage(storage)
  if (!target) {
    return
  }
  try {
    target.setItem(
      VOICE_SETTINGS_STORAGE_KEY,
      JSON.stringify(normalizeVoiceSettings(settings)),
    )
  } catch {
    // Private mode or a disabled storage must not break speech.
  }
}

export function normalizedLanguage(value: string): string {
  return value.trim().toLowerCase().replace('_', '-')
}

export function voiceMatchesLanguage(voice: VoiceLike, lang: string): boolean {
  const target = normalizedLanguage(lang)
  const targetBase = target.split('-')[0]
  if (!targetBase) {
    return false
  }
  return normalizedLanguage(voice.lang).split('-')[0] === targetBase
}

const NOVELTY_VOICE =
  /(albert|bad news|bahh|bells|boing|bubbles|cellos|jester|organ|superstar|trinoids|whisper|wobble|zarvox|robot)/i
const LOW_QUALITY_VOICE = /(compact|espeak|festival|pico|flite)/i
const NATURAL_VOICE = /(natural|neural|premium|enhanced|online)/i
const CLOUD_VOICE = /(google|microsoft|apple|siri)/i
const PLEASANT_VOICE = /(aria|jenny|sonia|svetlana|daria|milena|elena|anna|alice|emma|olivia)/i

function scoreVoice(voice: VoiceLike, lang: string): number {
  if (!voiceMatchesLanguage(voice, lang)) {
    return Number.NEGATIVE_INFINITY
  }
  const target = normalizedLanguage(lang)
  let score = normalizedLanguage(voice.lang) === target ? 40 : 20
  if (voice.default) {
    score += 5
  }
  if (voice.localService === false) {
    // Cloud voices usually sound better than the compact local fallbacks.
    score += 12
  }
  if (NATURAL_VOICE.test(voice.name)) {
    score += 35
  }
  if (CLOUD_VOICE.test(voice.name)) {
    score += 18
  }
  if (PLEASANT_VOICE.test(voice.name)) {
    score += 8
  }
  if (LOW_QUALITY_VOICE.test(voice.name)) {
    score -= 40
  }
  if (NOVELTY_VOICE.test(voice.name)) {
    score -= 100
  }
  return score
}

/**
 * Pick the best available voice for a language. An explicit user choice wins;
 * otherwise prefer neural/cloud voices and fall back to the system default.
 */
export function pickBestVoice<T extends VoiceLike>(
  voices: readonly T[],
  lang: string,
  preferredURI?: string | null,
): T | null {
  if (preferredURI) {
    const preferred = voices.find((voice) => voice.voiceURI === preferredURI)
    if (preferred && voiceMatchesLanguage(preferred, lang)) {
      return preferred
    }
  }

  let best: T | null = null
  let bestScore = Number.NEGATIVE_INFINITY
  for (const voice of voices) {
    const score = scoreVoice(voice, lang)
    if (score > bestScore) {
      best = voice
      bestScore = score
    }
  }
  return best
}
