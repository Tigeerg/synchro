// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AttachmentRead } from '../api/types'
import i18n from '../i18n'
import { useConversationAttachments } from './useConversationAttachments'

vi.mock('../api/endpoints', () => ({
  attachmentsApi: {
    list: vi.fn(),
    attach: vi.fn(),
    remove: vi.fn(),
  },
}))

import { attachmentsApi } from '../api/endpoints'
import { ApiError } from '../api/errors'

const mockedList = vi.mocked(attachmentsApi.list)
const mockedAttach = vi.mocked(attachmentsApi.attach)
const mockedRemove = vi.mocked(attachmentsApi.remove)

function attachment(overrides: Partial<AttachmentRead> = {}): AttachmentRead {
  return {
    id: 'att-1',
    file_id: 'file-1',
    name: 'a.txt',
    path: 'a.txt',
    mime: 'text/plain',
    size_bytes: 10,
    extract_status: 'ready',
    created_at: '',
    ...overrides,
  }
}

function apiError(status: number, message: string): ApiError {
  return new ApiError(message, status)
}

describe('useConversationAttachments', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    mockedList.mockResolvedValue({ items: [] })
    vi.clearAllMocks()
  })

  afterEach(() => {
    vi.clearAllMocks()
  })

  it('loads the attachment list for the conversation', async () => {
    mockedList.mockResolvedValue({ items: [attachment()] })
    const { result } = renderHook(() => useConversationAttachments('conv-1'))
    await waitFor(() => expect(result.current.attachments).toHaveLength(1))
    expect(mockedList).toHaveBeenCalledWith('conv-1')
  })

  it('appends a newly attached file', async () => {
    const created = attachment({ id: 'att-2', file_id: 'file-2' })
    mockedAttach.mockResolvedValue(created)
    const { result } = renderHook(() => useConversationAttachments('conv-1'))

    let ok = false
    await act(async () => {
      ok = await result.current.attach('file-2')
    })

    expect(ok).toBe(true)
    expect(result.current.attachments.map((a) => a.file_id)).toContain('file-2')
    expect(result.current.error).toBeNull()
  })

  it('surfaces a friendly message for a 409 duplicate', async () => {
    mockedAttach.mockRejectedValue(apiError(409, 'duplicate'))
    const { result } = renderHook(() => useConversationAttachments('conv-1'))

    let ok = true
    await act(async () => {
      ok = await result.current.attach('file-1')
    })

    expect(ok).toBe(false)
    expect(result.current.error).toBe('Already attached')
  })

  it('removes an attachment on detach', async () => {
    mockedRemove.mockResolvedValue(undefined)
    const { result } = renderHook(() => useConversationAttachments('conv-1'))
    await waitFor(() => expect(result.current.attachments).toEqual([]))

    await act(async () => {
      await result.current.attach('file-1')
    })
    mockedRemove.mockClear()

    await act(async () => {
      await result.current.detach('att-1')
    })
    expect(mockedRemove).toHaveBeenCalledWith('conv-1', 'att-1')
    expect(result.current.attachments).toHaveLength(0)
  })

  it('polls while an attachment is pending and stops once it is ready', async () => {
    vi.useFakeTimers()
    try {
      let calls = 0
      mockedList.mockImplementation(async () => {
        calls += 1
        if (calls === 1) {
          return { items: [attachment({ extract_status: 'pending' })] }
        }
        return { items: [attachment({ extract_status: 'ready' })] }
      })
      const { result } = renderHook(() => useConversationAttachments('conv-1'))
      await act(async () => {})
      expect(result.current.attachments).toHaveLength(1)
      expect(result.current.pending).toBe(true)
      expect(result.current.pendingStuck).toBe(false)

      // Advance past one poll interval so the effect reloads the list.
      await act(async () => {
        vi.advanceTimersByTime(2600)
      })
      expect(result.current.pending).toBe(false)
      expect(result.current.pendingStuck).toBe(false)
      expect(calls).toBeGreaterThanOrEqual(2)
    } finally {
      vi.useRealTimers()
    }
  })

  it('flags pendingStuck once the polling window expires while still pending', async () => {
    vi.useFakeTimers()
    try {
      vi.setSystemTime(1000)
      // Fresh array per call so each reload re-renders and re-triggers the effect.
      mockedList.mockImplementation(async () => ({
        items: [attachment({ extract_status: 'pending' })],
      }))
      const { result } = renderHook(() => useConversationAttachments('conv-1'))
      await act(async () => {})
      expect(result.current.pending).toBe(true)
      expect(result.current.pendingStuck).toBe(false)

      // Advance interval by interval, flushing microtasks between rounds, until
      // the monotonic poll window (40s) has passed and the list is flagged stuck.
      for (let i = 0; i < 24 && !result.current.pendingStuck; i += 1) {
        await act(async () => {
          vi.advanceTimersByTime(2500)
        })
      }
      expect(result.current.pending).toBe(true)
      expect(result.current.pendingStuck).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })
})
