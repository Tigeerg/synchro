// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useModels } from './useModels'

vi.mock('../api/endpoints', () => ({
  modelsApi: {
    list: vi.fn(),
  },
}))

import { modelsApi } from '../api/endpoints'

const mockedList = vi.mocked(modelsApi.list)

function modelList(autoRouting: boolean) {
  return {
    default_model: 'cheap-model',
    provider: 'openai_compatible' as const,
    models: [{ id: 'cheap-model', name: 'Cheap Model', provider: 'mock' }],
    auto_routing: autoRouting,
  }
}

describe('useModels auto routing', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('exposes autoRouting from the /models response', async () => {
    mockedList.mockResolvedValue(modelList(true))
    const { result } = renderHook(() => useModels())
    await waitFor(() => expect(result.current.loading).toBe(false))
    expect(result.current.autoRouting).toBe(true)
    expect(result.current.models).toHaveLength(1)
  })

  it('defaults autoRouting to false when the response omits it', async () => {
    mockedList.mockResolvedValue({
      default_model: 'cheap-model',
      provider: 'openai_compatible',
      models: [],
    })
    const { result } = renderHook(() => useModels())
    await waitFor(() => expect(result.current.loading).toBe(false))
    expect(result.current.autoRouting).toBe(false)
  })

  it('resets autoRouting on refresh start and on error', async () => {
    mockedList.mockResolvedValueOnce(modelList(true))
    const { result } = renderHook(() => useModels())
    await waitFor(() => expect(result.current.autoRouting).toBe(true))

    let rejectRequest: (error: Error) => void = () => {}
    mockedList.mockImplementationOnce(
      () =>
        new Promise((_resolve, reject) => {
          rejectRequest = reject
        }),
    )
    let refreshPromise: Promise<void> = Promise.resolve()
    act(() => {
      refreshPromise = result.current.refresh()
    })
    await waitFor(() => expect(result.current.loading).toBe(true))
    expect(result.current.autoRouting).toBe(false)

    act(() => {
      rejectRequest(new Error('boom'))
    })
    await act(async () => {
      await refreshPromise
    })
    await waitFor(() => expect(result.current.loading).toBe(false))
    expect(result.current.autoRouting).toBe(false)
    expect(result.current.error).not.toBeNull()
  })
})
