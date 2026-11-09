import { describe, expect, it } from 'vitest'
import {
  DEFAULT_VOICE_SETTINGS,
  MAX_VOICE_RATE,
  MIN_VOICE_RATE,
  normalizeVoiceSettings,
  pickBestVoice,
  readVoiceSettings,
  voiceMatchesLanguage,
  writeVoiceSettings,
  type VoiceLike,
} from './voiceSettings'

function voice(overrides: Partial<VoiceLike>): VoiceLike {
  return {
    name: 'Voice',
    lang: 'ru-RU',
    voiceURI: 'voice',
    localService: true,
    default: false,
    ...overrides,
  }
}

describe('voice settings', () => {
  it('normalizes broken values and clamps rate and pitch', () => {
    expect(normalizeVoiceSettings(null)).toEqual(DEFAULT_VOICE_SETTINGS)
    expect(normalizeVoiceSettings({ rate: 9, pitch: 0.1, voiceURI: '  ' })).toEqual({
      voiceURI: null,
      rate: MAX_VOICE_RATE,
      pitch: 0.5,
      engine: 'browser',
      serverVoice: '',
    })
    expect(normalizeVoiceSettings({ rate: 9, pitch: 0.1 }).rate).toBe(MAX_VOICE_RATE)
    expect(normalizeVoiceSettings({ rate: 0.1 }).rate).toBe(MIN_VOICE_RATE)
  })

  it('round-trips settings through storage including engine and server voice', () => {
    const store = new Map<string, string>()
    const storage = {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, value),
    }
    writeVoiceSettings(
      { voiceURI: 'ru-1', rate: 1.1, pitch: 0.9, engine: 'server', serverVoice: 'sv-1' },
      storage,
    )
    expect(readVoiceSettings(storage)).toEqual({
      voiceURI: 'ru-1',
      rate: 1.1,
      pitch: 0.9,
      engine: 'server',
      serverVoice: 'sv-1',
    })
  })

  it('migrates legacy settings that lack the engine fields', () => {
    const store = new Map<string, string>([
      ['synchro.voice.settings', JSON.stringify({ voiceURI: 'ru-1', rate: 1.1, pitch: 0.9 })],
    ])
    const storage = {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, value),
    }
    expect(readVoiceSettings(storage)).toEqual({
      voiceURI: 'ru-1',
      rate: 1.1,
      pitch: 0.9,
      engine: 'browser',
      serverVoice: '',
    })
  })

  it('keeps a stored server voice but defaults to the browser engine by default', () => {
    expect(normalizeVoiceSettings({ serverVoice: 'sv-2' })).toEqual({
      ...DEFAULT_VOICE_SETTINGS,
      serverVoice: 'sv-2',
    })
  })

  it('returns defaults when storage is empty or broken', () => {
    const store = new Map<string, string>()
    const storage = {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => store.set(key, value),
    }
    expect(readVoiceSettings(storage)).toEqual(DEFAULT_VOICE_SETTINGS)
    store.set('synchro.voice.settings', '{not json')
    expect(readVoiceSettings(storage)).toEqual(DEFAULT_VOICE_SETTINGS)
  })
})

describe('voice selection', () => {
  it('matches voices by base language', () => {
    expect(voiceMatchesLanguage(voice({ lang: 'ru-RU' }), 'ru-RU')).toBe(true)
    expect(voiceMatchesLanguage(voice({ lang: 'en-GB' }), 'en-US')).toBe(true)
    expect(voiceMatchesLanguage(voice({ lang: 'de-DE' }), 'ru-RU')).toBe(false)
  })

  it('prefers neural cloud voices over compact local ones', () => {
    const voices = [
      voice({ name: 'Microsoft Irina (compact)', voiceURI: 'compact' }),
      voice({
        name: 'Microsoft Svetlana Online (Natural)',
        voiceURI: 'natural',
        localService: false,
      }),
      voice({ name: 'Google русский', voiceURI: 'google', localService: false }),
    ]
    expect(pickBestVoice(voices, 'ru-RU')?.voiceURI).toBe('natural')
  })

  it('honours an explicit user choice', () => {
    const voices = [
      voice({ name: 'Microsoft Svetlana Online (Natural)', voiceURI: 'natural' }),
      voice({ name: 'Google русский', voiceURI: 'google' }),
    ]
    expect(pickBestVoice(voices, 'ru-RU', 'google')?.voiceURI).toBe('google')
  })

  it('ignores a saved voice for another language', () => {
    const voices = [
      voice({ name: 'Google русский', voiceURI: 'ru-voice', lang: 'ru-RU' }),
      voice({ name: 'Google US English', voiceURI: 'en-voice', lang: 'en-US' }),
    ]
    expect(pickBestVoice(voices, 'en-US', 'ru-voice')?.voiceURI).toBe('en-voice')
  })

  it('ignores voices for another language and novelty voices', () => {
    const voices = [
      voice({ name: 'Zarvox', voiceURI: 'zarvox', lang: 'en-US', localService: true }),
      voice({ name: 'Google русский', voiceURI: 'google', lang: 'ru-RU' }),
      voice({ name: 'Anna', voiceURI: 'anna', lang: 'de-DE' }),
    ]
    expect(pickBestVoice(voices, 'ru-RU')?.voiceURI).toBe('google')
    expect(pickBestVoice([], 'ru-RU')).toBeNull()
  })
})
