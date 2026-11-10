// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { isNativeSpeechUsable, useSpeechRecognition } from './useSpeechRecognition'

const mocks = vi.hoisted(() => ({
  sttCapabilities: vi.fn(),
  stt: vi.fn(),
  startAudioCapture: vi.fn(),
}))

vi.mock('../api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/endpoints')>()
  return {
    ...actual,
    speechApi: {
      ...actual.speechApi,
      sttCapabilities: mocks.sttCapabilities,
      stt: mocks.stt,
    },
  }
})

vi.mock('../lib/audioPcm', () => ({
  supportsServerRecording: () => true,
  startAudioCapture: mocks.startAudioCapture,
}))

describe('useSpeechRecognition server fallback', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.sttCapabilities.mockResolvedValue({ enabled: true, sample_rate: 16000 })
    mocks.stt.mockResolvedValue('привет мир')
  })

  it('records, transcribes via the server and reports the transcript', async () => {
    const stop = vi.fn().mockResolvedValue(new Int16Array([1, 2, 3]))
    mocks.startAudioCapture.mockResolvedValue({ stop, cancel: vi.fn() })
    const onTranscript = vi.fn()

    const { result } = renderHook(() =>
      useSpeechRecognition({ lang: 'ru-RU', onTranscript }),
    )
    await waitFor(() => expect(result.current.supported).toBe(true))

    act(() => result.current.start())
    await waitFor(() => expect(result.current.listening).toBe(true))

    act(() => result.current.stop())
    await waitFor(() => expect(onTranscript).toHaveBeenCalledWith('привет мир', true))
    expect(stop).toHaveBeenCalled()
    expect(mocks.stt).toHaveBeenCalledWith(expect.any(Int16Array), 16000)
  })

  it('stays unsupported when the server reports STT disabled', async () => {
    mocks.sttCapabilities.mockResolvedValue({ enabled: false, sample_rate: 16000 })

    const { result } = renderHook(() =>
      useSpeechRecognition({ lang: 'ru-RU', onTranscript: vi.fn() }),
    )
    await waitFor(() => expect(mocks.sttCapabilities).toHaveBeenCalled())
    expect(result.current.supported).toBe(false)
  })

  it('treats the Opera stub as not usable even when webkitSpeechRecognition exists', () => {
    // Opera ships a stub that never fires events; the server path must be used.
    const stub = (class {}) as unknown
    expect(
      isNativeSpeechUsable(stub as never, 'Mozilla/5.0 ... OPR/100.0.0.0'),
    ).toBe(false)
    // A real Chrome UA is usable.
    expect(
      isNativeSpeechUsable(
        stub as never,
        'Mozilla/5.0 ... Chrome/120.0.0.0 Safari/537.36',
      ),
    ).toBe(true)
    expect(
      isNativeSpeechUsable(null, 'Mozilla/5.0 ... Chrome/120'),
    ).toBe(false)
  })
})