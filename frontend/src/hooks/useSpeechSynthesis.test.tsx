// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useSpeechSynthesis } from './useSpeechSynthesis'
import {
  DEFAULT_VOICE_SETTINGS,
  writeVoiceSettings,
} from '../lib/voiceSettings'
import type { SpeechVoice } from '../api/types'

const mocks = vi.hoisted(() => ({
  tts: vi.fn(),
  voices: vi.fn(),
}))

vi.mock('../api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/endpoints')>()
  return {
    ...actual,
    speechApi: {
      voices: mocks.voices,
      tts: mocks.tts,
    },
  }
})

class FakeAudio {
  static instances: FakeAudio[] = []
  url: string
  onended: (() => void) | null = null
  onerror: (() => void) | null = null
  play = vi.fn(async () => undefined)
  pause = vi.fn()
  src = ''

  constructor(url: string) {
    this.url = url
    this.src = url
    FakeAudio.instances.push(this)
  }
}

const SERVER_VOICES: SpeechVoice[] = [
  { id: 'sv-1', label: 'Sveta' },
  { id: 'sv-2', label: 'David' },
]

beforeEach(() => {
  mocks.tts.mockReset()
  mocks.voices.mockReset()
  FakeAudio.instances = []
  window.localStorage.clear()
  vi.stubGlobal('Audio', FakeAudio)
  vi.stubGlobal('URL', {
    ...URL,
    createObjectURL: vi.fn(() => 'blob:fake'),
    revokeObjectURL: vi.fn(),
  })
})

describe('useSpeechSynthesis server engine', () => {
  it('loads the server voice catalogue for the picker', async () => {
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices).toEqual(SERVER_VOICES))
    expect(result.current.serverVoicesLoading).toBe(false)
  })

  it('plays a server-synthesized blob with the selected voice and can stop it', async () => {
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    mocks.tts.mockResolvedValue(new Blob(['audio'], { type: 'audio/wav' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak('Привет, мир!')
    })
    await waitFor(() => expect(mocks.tts).toHaveBeenCalledWith('Привет, мир!', 'sv-1'))
    await waitFor(() => expect(FakeAudio.instances.length).toBe(1))
    expect(FakeAudio.instances[0].play).toHaveBeenCalled()
    expect(result.current.speaking).toBe(true)

    act(() => {
      result.current.stop()
    })
    expect(FakeAudio.instances[0].pause).toHaveBeenCalled()
    expect(result.current.speaking).toBe(false)
  })

  it('falls back to the browser engine and notifies on a server error', async () => {
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    mocks.tts.mockRejectedValue(new Error('server down'))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await act(async () => {
      result.current.speak('Привет')
    })
    await waitFor(() =>
      expect(result.current.noticeKey).toBe('settings.voiceServerFallback'),
    )
    // Browser engine is unsupported in jsdom, so nothing plays — but we did not crash.
    expect(result.current.speaking).toBe(false)
  })

  it('runs the browser engine by default and never calls the server', async () => {
    mocks.tts.mockResolvedValue(new Blob(['audio']))
    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await act(async () => {
      result.current.speak('just browser')
    })
    expect(result.current.speaking).toBe(false)
    expect(mocks.tts).not.toHaveBeenCalled()
  })
})
