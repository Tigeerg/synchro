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
})
