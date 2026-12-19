// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { PendingToolAction, StreamToolEvent } from '../api/types'
import { useToolConfirmations } from './useToolConfirmations'

const api = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  resolve: vi.fn(),
}))

vi.mock('../api/endpoints', () => ({
  listPendingTools: api.list,
  getPendingTool: api.get,
  resolvePendingTool: api.resolve,
}))

function action(
  id: string,
  status: PendingToolAction['status'] = 'pending',
  result: string | null = null,
): PendingToolAction {
  return {
    id,
    skill_key: 'delete_file',
    summary: `action ${id}`,
    arguments: { name: `${id}.txt` },
    status,
    result,
    detail: null,
    created_at: '2026-01-01T00:00:00Z',
    started_at: null,
    resolved_at: null,
    already_resolved: false,
    conflict: false,
  }
}

function event(id: string): StreamToolEvent {
  return {
    phase: 'done',
    skill: 'delete_file',
    status: 'pending',
    summary: `action ${id}`,
    pendingToolId: id,
    arguments: { name: `${id}.txt` },
  }
}

describe('useToolConfirmations', () => {
  beforeEach(() => {
    api.list.mockReset()
    api.get.mockReset()
    api.resolve.mockReset()
    api.list.mockResolvedValue([])
    // Unexpected reconciliation GETs should fail loudly in tests.
    api.get.mockRejectedValue(new Error('unexpected getPendingTool'))
  })

  it('keeps several pending actions in order instead of overwriting', async () => {
    api.get.mockImplementation((_chat: string, id: string) =>
      Promise.resolve(action(id, 'pending')),
    )
    const { result } = renderHook(() => useToolConfirmations('c1'))

    act(() => {
      result.current.add(event('a1'))
      result.current.add(event('a2'))
    })

    expect(result.current.actions.map((item) => item.id)).toEqual(['a1', 'a2'])
    api.resolve.mockResolvedValue(action('a1', 'approved', 'done'))
    await act(async () => {
      await result.current.resolve(true)
    })
    expect(api.resolve).toHaveBeenCalledWith('c1', 'a1', true)
    expect(result.current.current?.status).toBe('approved')
    expect(result.current.current?.result).toBe('done')

    act(() => result.current.dismiss())
    expect(result.current.current?.id).toBe('a2')
  })

  it('passes remember scope to resolvePendingTool when approving and remembering', async () => {
    const { result } = renderHook(() => useToolConfirmations('c1'))
    act(() => {
      result.current.add(event('a1'))
    })
    api.resolve.mockResolvedValue(action('a1', 'approved', 'done'))
    await act(async () => {
      await result.current.resolve(true, { remember: 'project' })
    })
    expect(api.resolve).toHaveBeenCalledWith('c1', 'a1', true, { remember: 'project' })
    expect(result.current.current?.status).toBe('approved')

    act(() => {
      result.current.dismiss()
    })
    api.resolve.mockClear()
    act(() => {
      result.current.add(event('a2'))
    })
    api.resolve.mockResolvedValue(action('a2', 'approved', 'done'))
    await act(async () => {
      await result.current.resolve(true, { remember: 'conversation' })
    })
    expect(api.resolve).toHaveBeenCalledWith('c1', 'a2', true, {
      remember: 'conversation',
    })

    act(() => {
      result.current.dismiss()
    })
    api.resolve.mockClear()
    act(() => {
      result.current.add(event('a3'))
    })
    api.resolve.mockResolvedValue(action('a3', 'approved', 'done'))
    await act(async () => {
      await result.current.resolve(true, { remember: 'turn' })
    })
    expect(api.resolve).toHaveBeenCalledWith('c1', 'a3', true, { remember: 'turn' })
  })

  it('restores pending, executing and unknown actions after opening a chat', async () => {
    api.list.mockResolvedValue([
      action('p1', 'pending'),
      action('e1', 'executing'),
      action('u1', 'unknown', 'outcome unknown'),
    ])
    api.get.mockImplementation((_chat: string, id: string) =>
      Promise.resolve(
        id === 'e1' ? action('e1', 'executing') : action(id, 'unknown', 'outcome unknown'),
      ),
    )

    const { result } = renderHook(() => useToolConfirmations('c1'))

    await waitFor(() =>
      expect(result.current.actions.map((item) => item.id).sort()).toEqual([
        'e1',
        'p1',
        'u1',
      ]),
    )
    expect(result.current.current?.status).toBe('pending')
  })

  it('ignores a late list response for a chat that is no longer open', async () => {
    let resolveOld: (items: PendingToolAction[]) => void = () => {}
    const old = new Promise<PendingToolAction[]>((resolve) => {
      resolveOld = resolve
    })
    api.list.mockImplementation((chat: string) => (chat === 'c1' ? old : Promise.resolve([])))

    const { result, rerender } = renderHook(
      ({ chat }: { chat: string }) => useToolConfirmations(chat),
      { initialProps: { chat: 'c1' } },
    )
    rerender({ chat: 'c2' })
    await act(async () => {
      resolveOld([action('old-action', 'pending')])
      await old
    })

    expect(result.current.actions).toEqual([])
  })

  it('ignores a stream event from a chat that is no longer current', async () => {
    const { result } = renderHook(() => useToolConfirmations('c1'))
    // Let the initial list request settle inside act before adding events.
    await act(async () => {
      await Promise.resolve()
    })

    act(() => {
      result.current.add(event('foreign'), 'c2')
      result.current.add(event('mine'), 'c1')
    })

    expect(result.current.actions.map((item) => item.id)).toEqual(['mine'])
  })

  it('captures a terminal result when an executing action leaves the list', async () => {
    api.list.mockResolvedValueOnce([action('e1', 'executing')])
    api.get.mockResolvedValueOnce(action('e1', 'executing'))

    const { result } = renderHook(() => useToolConfirmations('c1'))
    await waitFor(() => expect(result.current.current?.id).toBe('e1'))

    // The action finished between polls: the actionable list no longer has it.
    api.list.mockResolvedValue([])
    api.get.mockResolvedValue(action('e1', 'approved', 'finished between polls'))
    await act(async () => {
      await result.current.refresh()
    })

    expect(result.current.current?.status).toBe('approved')
    expect(result.current.current?.result).toBe('finished between polls')
  })

  it('recovers the stored result after a lost HTTP response without re-executing', async () => {
    const { result } = renderHook(() => useToolConfirmations('c1'))
    act(() => result.current.add(event('a1')))

    api.resolve.mockRejectedValue(new Error('network lost'))
    api.get.mockResolvedValue(action('a1', 'approved', 'executed once'))

    await act(async () => {
      await result.current.resolve(true)
    })

    expect(api.resolve).toHaveBeenCalledTimes(1)
    expect(result.current.current?.status).toBe('approved')
    expect(result.current.current?.result).toBe('executed once')
    expect(result.current.error).toBeNull()
  })

  it('keeps the action pending and shows an error when the server did not process it', async () => {
    const { result } = renderHook(() => useToolConfirmations('c1'))
    act(() => result.current.add(event('a1')))

    api.resolve.mockRejectedValue(new Error('conflict'))
    api.get.mockResolvedValue(action('a1', 'pending'))

    await act(async () => {
      await result.current.resolve(true)
    })

    expect(result.current.current?.status).toBe('pending')
    expect(result.current.error).not.toBeNull()
    expect(api.resolve).toHaveBeenCalledTimes(1)
  })

  it('polls an executing action until its result is stored', async () => {
    const { result } = renderHook(() => useToolConfirmations('c1'))
    act(() => result.current.add(event('a1')))

    api.resolve.mockResolvedValue(action('a1', 'executing'))
    api.get.mockResolvedValue(action('a1', 'approved', 'late result'))

    await act(async () => {
      await result.current.resolve(true)
    })

    expect(result.current.current?.status).toBe('approved')
    expect(result.current.current?.result).toBe('late result')
    expect(api.resolve).toHaveBeenCalledTimes(1)
  })

  it('retries initial restoration after a transient network error', async () => {
    vi.useFakeTimers()
    try {
      api.list
        .mockRejectedValueOnce(new Error('offline'))
        .mockResolvedValue([action('pending-1', 'pending')])

      const { result } = renderHook(() => useToolConfirmations('c1'))
      await act(async () => {
        await vi.advanceTimersByTimeAsync(6000)
      })

      expect(result.current.current?.id).toBe('pending-1')
    } finally {
      vi.useRealTimers()
    }
  })

  it('does not resurrect a dismissed unknown card during polling', async () => {
    const unknown = action('unknown-1', 'unknown', 'outcome unknown')
    const executing = action('executing-2', 'executing', '2026-01-02T00:00:00Z')
    api.list.mockResolvedValue([unknown, executing])
    api.get.mockResolvedValue(executing)

    const { result } = renderHook(() => useToolConfirmations('c1'))
    await waitFor(() => expect(result.current.actions).toHaveLength(2))

    act(() => result.current.dismiss())
    expect(result.current.current?.id).toBe('executing-2')

    await act(async () => {
      await result.current.refresh()
    })
    expect(result.current.actions.map((item) => item.id)).toEqual(['executing-2'])
  })

  it('refreshes a local pending completed by another client', async () => {
    api.list.mockResolvedValueOnce([action('pending-1', 'pending')])
    const { result } = renderHook(() => useToolConfirmations('c1'))
    await waitFor(() => expect(result.current.current?.id).toBe('pending-1'))

    // Another client resolved it; the actionable list no longer contains it.
    api.list.mockResolvedValue([])
    api.get.mockResolvedValue(action('pending-1', 'approved', 'done elsewhere'))
    await act(async () => {
      await result.current.refresh()
    })

    expect(result.current.current?.status).toBe('approved')
    expect(result.current.current?.result).toBe('done elsewhere')
  })

  it('caps retry frequency and resets the delay after a successful list', async () => {
    vi.useFakeTimers()
    try {
      api.list.mockRejectedValue(new Error('offline'))
      const { result } = renderHook(() => useToolConfirmations('c1'))

      await act(async () => {
        await vi.advanceTimersByTimeAsync(120000)
      })
      const failedCalls = api.list.mock.calls.length
      expect(failedCalls).toBeGreaterThan(2)
      expect(failedCalls).toBeLessThanOrEqual(10)

      api.list.mockResolvedValue([action('p1', 'pending')])
      await act(async () => {
        await vi.advanceTimersByTimeAsync(30000)
      })
      expect(result.current.current?.id).toBe('p1')

      // After success the next failure must retry quickly (1 s), not keep the
      // old 30 s delay.
      api.list.mockRejectedValueOnce(new Error('offline'))
      await act(async () => {
        await result.current.refresh()
      })
      api.list.mockResolvedValue([action('p2', 'pending', '2026-01-02T00:00:00Z')])
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000)
      })
      expect(result.current.actions.map((item) => item.id)).toContain('p2')
    } finally {
      vi.useRealTimers()
    }
  })

  it('retries reconciliation when GET for a local pending fails', async () => {
    vi.useFakeTimers()
    try {
      api.list.mockResolvedValue([])
      const { result } = renderHook(() => useToolConfirmations('c1'))
      // Let the mount list request settle so it cannot consume the single
      // rejected GET meant for the reconciliation refresh.
      await act(async () => {
        await Promise.resolve()
      })
      act(() => result.current.add(event('pending-1')))

      api.get
        .mockRejectedValueOnce(new Error('offline'))
        .mockResolvedValue(action('pending-1', 'approved', 'recovered'))
      await act(async () => {
        await result.current.refresh()
      })
      expect(result.current.current?.status).toBe('pending')
      expect(api.get).toHaveBeenCalledTimes(1)

      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000)
      })

      expect(api.get).toHaveBeenCalledTimes(2)
      expect(result.current.current?.status).toBe('approved')
      expect(result.current.current?.result).toBe('recovered')
    } finally {
      vi.useRealTimers()
    }
  })

  it('does not treat a history refresh failure as a list failure', async () => {
    vi.useFakeTimers()
    try {
      api.list.mockResolvedValue([])
      api.get.mockResolvedValue(action('p1', 'approved', 'done'))
      const onSettled = vi.fn().mockRejectedValue(new Error('history failed'))
      const { result } = renderHook(() => useToolConfirmations('c1', onSettled))
      await act(async () => {
        await Promise.resolve()
      })
      act(() => result.current.add(event('p1')))

      await act(async () => {
        await result.current.refresh()
      })
      expect(result.current.current?.status).toBe('approved')
      expect(onSettled).toHaveBeenCalledTimes(1)

      const listCalls = api.list.mock.calls.length
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000)
      })
      // A failed chat reload must not schedule a network retry.
      expect(api.list).toHaveBeenCalledTimes(listCalls)
    } finally {
      vi.useRealTimers()
    }
  })
})
