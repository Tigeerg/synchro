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

  triggerEnd(): void {
    this.onended?.()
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
    await waitFor(() =>
      expect(mocks.tts).toHaveBeenCalledWith('Привет, мир!', 'sv-1', expect.anything()),
    )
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

  it('chunks long text, plays chunks in order and pre-fetches the next while the current plays', async () => {
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    const chunk1 = `${'a'.repeat(200)}.`
    const chunk2 = `${'b'.repeat(200)}.`
    const chunk3 = `${'c'.repeat(200)}.`
    const text = `${chunk1} ${chunk2} ${chunk3}`
    mocks.tts.mockImplementation(async (chunk: string) => new Blob([chunk], { type: 'audio/wav' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak(text)
    })

    // First chunk synthesized; the next chunk is requested before it ends.
    await waitFor(() => expect(FakeAudio.instances.length).toBe(1))
    await waitFor(() => expect(mocks.tts).toHaveBeenCalledTimes(2))
    expect(mocks.tts).toHaveBeenNthCalledWith(1, chunk1, 'sv-1', expect.anything())
    expect(mocks.tts).toHaveBeenNthCalledWith(2, chunk2, 'sv-1', expect.anything())
    expect(FakeAudio.instances[0].play).toHaveBeenCalled()

    // Finish chunk 1: chunk 2 is pre-fetched, then chunk 2 audio is created.
    act(() => FakeAudio.instances[0].triggerEnd())
    await waitFor(() => expect(mocks.tts).toHaveBeenCalledTimes(3))
    expect(mocks.tts).toHaveBeenNthCalledWith(3, chunk3, 'sv-1', expect.anything())
    await waitFor(() => expect(FakeAudio.instances.length).toBe(2))

    // Finish chunk 2 and 3.
    act(() => FakeAudio.instances[1].triggerEnd())
    await waitFor(() => expect(FakeAudio.instances.length).toBe(3))
    act(() => FakeAudio.instances[2].triggerEnd())
    await waitFor(() => expect(result.current.speaking).toBe(false))

    // Every chunk sent to the server respects the 240-char budget.
    for (const call of mocks.tts.mock.calls) {
      expect((call[0] as string).length).toBeLessThanOrEqual(240)
    }
  })

  it('stop() aborts playback and the pending queue', async () => {
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    const text = `${'a'.repeat(200)}. ${'b'.repeat(200)}. ${'c'.repeat(200)}.`
    mocks.tts.mockResolvedValue(new Blob(['audio'], { type: 'audio/wav' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak(text)
    })
    await waitFor(() => expect(FakeAudio.instances.length).toBe(1))
    const callsBefore = mocks.tts.mock.calls.length

    act(() => result.current.stop())
    expect(FakeAudio.instances[0].pause).toHaveBeenCalled()
    expect(result.current.speaking).toBe(false)
    expect(result.current.noticeKey).toBeNull()
    // No further chunks should be requested after stop.
    expect(mocks.tts.mock.calls.length).toBeLessThanOrEqual(callsBefore + 1)
  })

  it('replays from the Blob cache without hitting the server again', async () => {
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    const text = `${'m'.repeat(200)}. ${'n'.repeat(200)}. ${'o'.repeat(200)}.`
    mocks.tts.mockImplementation(async (chunk: string) => new Blob([chunk], { type: 'audio/wav' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak(text)
    })
    await waitFor(() => expect(FakeAudio.instances.length).toBe(1))
    act(() => FakeAudio.instances[0].triggerEnd())
    await waitFor(() => expect(FakeAudio.instances.length).toBe(2))
    act(() => FakeAudio.instances[1].triggerEnd())
    await waitFor(() => expect(FakeAudio.instances.length).toBe(3))
    act(() => FakeAudio.instances[2].triggerEnd())
    await waitFor(() => expect(result.current.speaking).toBe(false))

    const firstRunCalls = mocks.tts.mock.calls.length
    expect(firstRunCalls).toBe(3)

    // Second speak of the same text plays again but makes no new requests.
    const instancesBefore = FakeAudio.instances.length
    await act(async () => {
      result.current.speak(text)
    })
    await waitFor(() => expect(FakeAudio.instances.length).toBe(instancesBefore + 1))
    expect(mocks.tts.mock.calls.length).toBe(firstRunCalls)
    act(() => FakeAudio.instances[instancesBefore].triggerEnd())
    await waitFor(() => expect(FakeAudio.instances.length).toBe(instancesBefore + 2))
    expect(mocks.tts.mock.calls.length).toBe(firstRunCalls)
    act(() => FakeAudio.instances[instancesBefore + 1].triggerEnd())
    await waitFor(() => expect(FakeAudio.instances.length).toBe(instancesBefore + 3))
    expect(mocks.tts.mock.calls.length).toBe(firstRunCalls)
    act(() => FakeAudio.instances[instancesBefore + 2].triggerEnd())
    await waitFor(() => expect(result.current.speaking).toBe(false))
    expect(mocks.tts.mock.calls.length).toBe(firstRunCalls)
  })

  it('falls back to the browser engine when the first chunk fails', async () => {
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    mocks.tts.mockRejectedValue(new Error('server down'))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await act(async () => {
      result.current.speak('Some longer text that has several words.')
    })
    await waitFor(() => expect(result.current.noticeKey).toBe('settings.voiceServerFallback'))
    // Browser engine is unsupported in jsdom, so nothing plays — but we did not crash.
    expect(result.current.speaking).toBe(false)
  })
})
