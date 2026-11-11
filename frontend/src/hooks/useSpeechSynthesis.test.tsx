// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  useSpeechSynthesis,
  __resetSharedAudioContextForTests,
} from './useSpeechSynthesis'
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

class FakeSourceNode {
  onended: (() => void) | null = null
  buffer: unknown = null
  start = vi.fn()
  stop = vi.fn()
  connect = vi.fn()

  triggerEnd(): void {
    this.onended?.()
  }
}

class FakeAudioContext {
  static instances: FakeAudioContext[] = []
  /** When true, decodeAudioData rejects (simulates autoplay-block/decode failure). */
  static failDecode = false
  state = 'running'
  destination: Record<string, never> = {}
  sources: FakeSourceNode[] = []
  resume = vi.fn(async function (this: FakeAudioContext) {
    this.state = 'running'
  })
  createBufferSource = vi.fn(function (this: FakeAudioContext) {
    const node = new FakeSourceNode()
    this.sources.push(node)
    return node
  })
  decodeAudioData = vi.fn(async () => {
    if (FakeAudioContext.failDecode) {
      throw new Error('decode failed')
    }
    return { numberOfChannels: 1, duration: 1, sampleRate: 16000, length: 16000 } as unknown as AudioBuffer
  })

  constructor() {
    FakeAudioContext.instances.push(this)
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
  FakeAudioContext.instances = []
  FakeAudioContext.failDecode = false
  __resetSharedAudioContextForTests()
  window.localStorage.clear()
  vi.stubGlobal('Audio', FakeAudio)
  vi.stubGlobal('AudioContext', FakeAudioContext)
  vi.stubGlobal('webkitAudioContext', FakeAudioContext)
  vi.stubGlobal('URL', {
    ...URL,
    createObjectURL: vi.fn(() => 'blob:fake'),
    revokeObjectURL: vi.fn(),
  })
  // jsdom Blobs have no .arrayBuffer(); polyfill it so the Web Audio path can
  // decode server chunks.
  Blob.prototype.arrayBuffer = vi.fn(async () => new ArrayBuffer(8))
})

describe('useSpeechSynthesis server engine', () => {
  it('loads the server voice catalogue for the picker', async () => {
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices).toEqual(SERVER_VOICES))
    expect(result.current.serverVoicesLoading).toBe(false)
  })

  it('decodes and plays each chunk through Web Audio, preserving order and pre-fetching', async () => {
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    const chunk1 = `${'a'.repeat(200)}.`
    const chunk2 = `${'b'.repeat(200)}.`
    const chunk3 = `${'c'.repeat(200)}.`
    const text = `${chunk1} ${chunk2} ${chunk3}`
    mocks.tts.mockImplementation(async (chunk: string) => new Blob([chunk], { type: 'audio/mpeg' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak(text)
    })

    // A shared AudioContext is created and the first chunk decodes + starts.
    await waitFor(() => expect(FakeAudioContext.instances.length).toBe(1))
    const ctx = FakeAudioContext.instances[0]
    await waitFor(() => expect(ctx.createBufferSource).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(mocks.tts).toHaveBeenCalledTimes(2))
    expect(mocks.tts).toHaveBeenNthCalledWith(1, chunk1, 'sv-1', expect.anything(), 1)
    expect(mocks.tts).toHaveBeenNthCalledWith(2, chunk2, 'sv-1', expect.anything(), 1)
    expect(ctx.decodeAudioData).toHaveBeenCalled()
    expect(ctx.sources[0].start).toHaveBeenCalled()
    expect(result.current.speaking).toBe(true)

    // Finish chunk 1: chunk 2 (already pre-fetched) decodes and starts.
    act(() => ctx.sources[0].triggerEnd())
    await waitFor(() => expect(ctx.createBufferSource).toHaveBeenCalledTimes(2))
    expect(ctx.sources[1].start).toHaveBeenCalled()

    act(() => ctx.sources[1].triggerEnd())
    await waitFor(() => expect(ctx.createBufferSource).toHaveBeenCalledTimes(3))
    act(() => ctx.sources[2].triggerEnd())
    await waitFor(() => expect(result.current.speaking).toBe(false))

    // Every chunk respects the 240-char budget.
    for (const call of mocks.tts.mock.calls) {
      expect((call[0] as string).length).toBeLessThanOrEqual(240)
    }
  })

  it('stop() stops the Web Audio source and clears speaking', async () => {
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    mocks.tts.mockResolvedValue(new Blob(['audio'], { type: 'audio/mpeg' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak('Привет, мир!')
    })
    await waitFor(() => expect(FakeAudioContext.instances.length).toBe(1))
    const ctx = FakeAudioContext.instances[0]
    await waitFor(() => expect(ctx.sources.length).toBe(1))
    expect(result.current.speaking).toBe(true)

    act(() => {
      result.current.stop()
    })
    expect(ctx.sources[0].stop).toHaveBeenCalled()
    expect(result.current.speaking).toBe(false)
  })

  it('uses the HTMLAudioElement path when AudioContext is unavailable', async () => {
    vi.stubGlobal('AudioContext', undefined)
    vi.stubGlobal('webkitAudioContext', undefined)
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    mocks.tts.mockResolvedValue(new Blob(['audio'], { type: 'audio/wav' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak('Привет, мир!')
    })
    await waitFor(() => expect(FakeAudio.instances.length).toBe(1))
    expect(FakeAudio.instances[0].play).toHaveBeenCalled()
    expect(result.current.speaking).toBe(true)

    act(() => {
      result.current.stop()
    })
    expect(FakeAudio.instances[0].pause).toHaveBeenCalled()
    expect(result.current.speaking).toBe(false)
  })

  it('shows the blocked hint (with one retry) when decode keeps failing', async () => {
    FakeAudioContext.failDecode = true
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    mocks.tts.mockResolvedValue(new Blob(['audio'], { type: 'audio/mpeg' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak('Some longer text with a few words.')
    })

    // First failure retries once; the retry fails again → blocked hint, no
    // silent browser fallback.
    await waitFor(() =>
      expect(result.current.noticeKey).toBe('settings.voiceBlockedHint'),
    )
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

  it('replays from the Blob cache without hitting the server again', async () => {
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'server', serverVoice: 'sv-1' })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    const text = `${'m'.repeat(200)}. ${'n'.repeat(200)}. ${'o'.repeat(200)}.`
    mocks.tts.mockImplementation(async (chunk: string) => new Blob([chunk], { type: 'audio/mpeg' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak(text)
    })
    await waitFor(() => expect(FakeAudioContext.instances.length).toBe(1))
    const ctx = FakeAudioContext.instances[0]
    await waitFor(() => expect(ctx.sources.length).toBe(1))
    act(() => ctx.sources[0].triggerEnd())
    await waitFor(() => expect(ctx.sources.length).toBe(2))
    act(() => ctx.sources[1].triggerEnd())
    await waitFor(() => expect(ctx.sources.length).toBe(3))
    act(() => ctx.sources[2].triggerEnd())
    await waitFor(() => expect(result.current.speaking).toBe(false))

    const firstRunCalls = mocks.tts.mock.calls.length
    expect(firstRunCalls).toBe(3)

    // Second speak of the same text plays again but makes no new requests.
    const sourcesBefore = ctx.sources.length
    await act(async () => {
      result.current.speak(text)
    })
    await waitFor(() => expect(ctx.sources.length).toBe(sourcesBefore + 1))
    expect(mocks.tts.mock.calls.length).toBe(firstRunCalls)
    act(() => ctx.sources[sourcesBefore].triggerEnd())
    await waitFor(() => expect(ctx.sources.length).toBe(sourcesBefore + 2))
    expect(mocks.tts.mock.calls.length).toBe(firstRunCalls)
    act(() => ctx.sources[sourcesBefore + 1].triggerEnd())
    await waitFor(() => expect(ctx.sources.length).toBe(sourcesBefore + 3))
    expect(mocks.tts.mock.calls.length).toBe(firstRunCalls)
    act(() => ctx.sources[sourcesBefore + 2].triggerEnd())
    await waitFor(() => expect(result.current.speaking).toBe(false))
    expect(mocks.tts.mock.calls.length).toBe(firstRunCalls)
  })

  it('falls back to the browser engine when the first chunk fails to fetch', async () => {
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

  it('passes the user rate as speed to the server engine', async () => {
    writeVoiceSettings({
      ...DEFAULT_VOICE_SETTINGS,
      engine: 'server',
      serverVoice: 'sv-1',
      rate: 1.5,
    })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    mocks.tts.mockImplementation(async (chunk: string) => new Blob([chunk], { type: 'audio/mpeg' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak('Привет, мир!')
    })
    await waitFor(() => expect(FakeAudioContext.instances.length).toBe(1))
    await waitFor(() => expect(mocks.tts).toHaveBeenCalled())
    expect(mocks.tts).toHaveBeenNthCalledWith(1, expect.any(String), 'sv-1', expect.anything(), 1.5)
  })

  it('keys the Blob cache by speed so changing the rate re-synthesizes', async () => {
    writeVoiceSettings({
      ...DEFAULT_VOICE_SETTINGS,
      engine: 'server',
      serverVoice: 'sv-1',
      rate: 1,
    })
    mocks.voices.mockResolvedValue({ items: SERVER_VOICES })
    const chunk = `${'p'.repeat(200)}.`
    mocks.tts.mockImplementation(async (c: string) => new Blob([c], { type: 'audio/mpeg' }))

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await waitFor(() => expect(result.current.serverVoices.length).toBe(2))

    await act(async () => {
      result.current.speak(chunk)
    })
    await waitFor(() => expect(FakeAudioContext.instances.length).toBe(1))
    const ctx = FakeAudioContext.instances[0]
    await waitFor(() => expect(ctx.sources.length).toBe(1))
    act(() => ctx.sources[0].triggerEnd())
    await waitFor(() => expect(result.current.speaking).toBe(false))
    expect(mocks.tts).toHaveBeenCalledTimes(1)

    // Change the speed → the (speed-keyed) cache misses and it re-synthesizes.
    writeVoiceSettings({
      ...DEFAULT_VOICE_SETTINGS,
      engine: 'server',
      serverVoice: 'sv-1',
      rate: 1.5,
    })
    const sourcesBefore = ctx.sources.length
    await act(async () => {
      result.current.speak(chunk)
    })
    await waitFor(() => expect(ctx.sources.length).toBe(sourcesBefore + 1))
    expect(mocks.tts).toHaveBeenCalledTimes(2)
    expect(mocks.tts).toHaveBeenNthCalledWith(2, chunk, 'sv-1', expect.anything(), 1.5)

    // Repeating the same speed hits the (speed-keyed) cache again.
    const sourcesBefore2 = ctx.sources.length
    await act(async () => {
      result.current.speak(chunk)
    })
    await waitFor(() => expect(ctx.sources.length).toBe(sourcesBefore2 + 1))
    expect(mocks.tts).toHaveBeenCalledTimes(2)
    act(() => ctx.sources[sourcesBefore2].triggerEnd())
    await waitFor(() => expect(result.current.speaking).toBe(false))
  })

  it('applies rate and pitch to the browser utterance and never calls the server', async () => {
    const spoken: Array<{ text: string; rate: number; pitch: number }> = []
    class FakeUtterance {
      text: string
      rate = 1
      pitch = 1
      volume = 1
      lang = ''
      voice: unknown = null
      onend: (() => void) | null = null
      onerror: (() => void) | null = null

      constructor(text: string) {
        this.text = text
      }
    }
    const fakeSynth = {
      getVoices: () => [],
      cancel: vi.fn(),
      speak: vi.fn((u: FakeUtterance) => {
        spoken.push({ text: u.text, rate: u.rate, pitch: u.pitch })
      }),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }
    vi.stubGlobal('speechSynthesis', fakeSynth)
    vi.stubGlobal('SpeechSynthesisUtterance', FakeUtterance)
    writeVoiceSettings({ ...DEFAULT_VOICE_SETTINGS, engine: 'browser', rate: 1.3, pitch: 1.7 })

    const { result } = renderHook(() => useSpeechSynthesis('ru-RU'))
    await act(async () => {
      result.current.speak('Hello there')
    })
    expect(fakeSynth.speak).toHaveBeenCalled()
    expect(spoken[0]).toMatchObject({ text: 'Hello there', rate: 1.3, pitch: 1.7 })
    expect(mocks.tts).not.toHaveBeenCalled()
  })
})