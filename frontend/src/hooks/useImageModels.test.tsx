// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ImageModel } from '../api/types'
import { useImageModels } from './useImageModels'

vi.mock('../api/endpoints', () => ({
  imageModelsApi: {
    list: vi.fn(),
  },
}))

import { imageModelsApi } from '../api/endpoints'

const mockedList = vi.mocked(imageModelsApi.list)

function catalogFixture(
  id: string,
  name = 'image-model',
  priceRub: number | null = null,
): ImageModel[] {
  return [{ id, name, price_rub: priceRub }]
}

describe('useImageModels', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockedList.mockResolvedValue({ items: catalogFixture('gpt-image-1', 'gpt-image-1', 1) })
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('loads the catalog without a provider (global) once active', async () => {
    const { result } = renderHook(() => useImageModels(true, null))
    await waitFor(() => expect(result.current.items.length).toBe(1))
    expect(mockedList).toHaveBeenCalledTimes(1)
    // `null` provider → global catalog (no provider query param).
    expect(mockedList).toHaveBeenCalledWith(null)
    expect(result.current.loading).toBe(false)
    expect(result.current.error).toBeNull()
  })

  it('loads the catalog for the given provider', async () => {
    const { result } = renderHook(() => useImageModels(true, 'profile-1'))
    await waitFor(() => expect(result.current.items.length).toBe(1))
    expect(mockedList).toHaveBeenCalledWith('profile-1')
  })

  it('does not fetch while inactive', async () => {
    renderHook(() => useImageModels(false, null))
    expect(mockedList).not.toHaveBeenCalled()
  })

  it('refetches for the new provider when the provider changes (active)', async () => {
    mockedList.mockResolvedValue({ items: catalogFixture('a', 'a') })
    const { rerender } = renderHook(
      ({ providerId }: { providerId: string | null }) => useImageModels(true, providerId),
      { initialProps: { providerId: null as string | null } },
    )
    await waitFor(() => expect(mockedList).toHaveBeenCalledTimes(1))
    expect(mockedList).toHaveBeenLastCalledWith(null)

    mockedList.mockResolvedValue({ items: catalogFixture('b', 'b', 2) })
    rerender({ providerId: 'profile-2' })

    await waitFor(() => expect(mockedList).toHaveBeenCalledTimes(2))
    expect(mockedList).toHaveBeenLastCalledWith('profile-2')
  })

  it('reloads from the new provider when it changed while the modal was closed', async () => {
    mockedList.mockResolvedValue({ items: catalogFixture('a', 'a') })
    const { rerender } = renderHook(
      ({ active, providerId }) => useImageModels(active, providerId),
      { initialProps: { active: true, providerId: 'profile-1' } },
    )
    await waitFor(() => expect(mockedList).toHaveBeenCalledTimes(1))

    // Provider changes while the modal is closed → no fetch yet.
    rerender({ active: false, providerId: 'profile-2' })
    await waitFor(() => expect(mockedList).toHaveBeenCalledTimes(1))

    // Reopening loads for the new provider.
    mockedList.mockResolvedValue({ items: catalogFixture('b', 'b') })
    rerender({ active: true, providerId: 'profile-2' })
    await waitFor(() => expect(mockedList).toHaveBeenCalledTimes(2))
    expect(mockedList).toHaveBeenLastCalledWith('profile-2')
  })

  it('keeps the cached result until the provider changes or the user retries', async () => {
    mockedList.mockResolvedValue({ items: catalogFixture('a', 'a') })
    const { result, rerender } = renderHook(
      ({ providerId }) => useImageModels(true, providerId),
      { initialProps: { providerId: 'profile-1' } },
    )
    await waitFor(() => expect(result.current.items.length).toBe(1))
    expect(mockedList).toHaveBeenCalledTimes(1)

    // Re-render with the same provider → cached, no refetch.
    rerender({ providerId: 'profile-1' })
    await waitFor(() => expect(mockedList).toHaveBeenCalledTimes(1))

    // Manual reload re-fetches for the current provider.
    act(() => {
      result.current.reload()
    })
    await waitFor(() => expect(mockedList).toHaveBeenCalledTimes(2))
    expect(mockedList).toHaveBeenLastCalledWith('profile-1')
  })

  it('surfaces a quiet error and keeps quiet loading behavior', async () => {
    mockedList.mockRejectedValue(new Error('boom'))
    const { result } = renderHook(() => useImageModels(true, null))
    await waitFor(() => expect(result.current.error).not.toBeNull())
    expect(result.current.loading).toBe(false)
    expect(result.current.items.length).toBe(0)
  })
})
