// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AttachmentRead } from '../../api/types'
import i18n from '../../i18n'
import { MessageAttachments } from './MessageAttachments'

const downloadMock = vi.fn()

vi.mock('../../api/endpoints', async () => {
  const actual = await vi.importActual<typeof import('../../api/endpoints')>('../../api/endpoints')
  return {
    ...actual,
    attachmentsApi: {
      ...actual.attachmentsApi,
      download: (...args: unknown[]) => downloadMock(...args),
    },
  }
})

const createObjectUrl = vi.fn()
const revokeObjectUrl = vi.fn()

beforeAll(() => {
  global.URL.createObjectURL = createObjectUrl as unknown as typeof URL.createObjectURL
  global.URL.revokeObjectURL = revokeObjectUrl as unknown as typeof URL.revokeObjectURL
})

function attachment(overrides: Partial<AttachmentRead> = {}): AttachmentRead {
  return {
    id: 'att-1',
    file_id: 'file-1',
    name: 'photo.png',
    path: 'photo.png',
    mime: 'image/png',
    size_bytes: 2048,
    extract_status: 'ready',
    created_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

describe('MessageAttachments', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    downloadMock.mockReset()
    createObjectUrl.mockReset()
    revokeObjectUrl.mockReset()
    createObjectUrl.mockReturnValue('blob:mock-url')
    downloadMock.mockResolvedValue(new Blob(['x'], { type: 'image/png' }))
  })

  it('renders nothing when there are no attachments', () => {
    const { container } = render(<MessageAttachments attachments={[]} conversationId="c-1" />)
    expect(container.firstChild).toBeNull()
  })

  it('renders a chip for a non-image (text) attachment', () => {
    const { getByText } = render(
      <MessageAttachments
        attachments={[attachment({ id: 'att-txt', name: 'notes.txt', mime: 'text/plain' })]}
        conversationId="c-1"
      />,
    )
    expect(getByText('notes.txt')).toBeDefined()
    expect(downloadMock).not.toHaveBeenCalled()
  })

  it('loads the image bytes and renders a thumbnail for an image attachment', async () => {
    render(<MessageAttachments attachments={[attachment()]} conversationId="c-1" />)
    const img = await screen.findByRole('img', { name: 'photo.png' })
    expect(img.getAttribute('src')).toBe('blob:mock-url')
    expect(downloadMock).toHaveBeenCalledWith('c-1', 'att-1', expect.anything())
  })

  it('calls onView when a loaded thumbnail is clicked', async () => {
    const onView = vi.fn()
    const att = attachment()
    render(<MessageAttachments attachments={[att]} conversationId="c-1" onView={onView} />)
    await screen.findByRole('img', { name: 'photo.png' })
    const button = screen.getByRole('button', { name: 'Open photo.png' })
    button.click()
    expect(onView).toHaveBeenCalledWith(att)
  })

  it('falls back to a chip quietly when the image download fails', async () => {
    downloadMock.mockRejectedValue(new Error('boom'))
    render(<MessageAttachments attachments={[attachment()]} conversationId="c-1" />)
    await waitFor(() => expect(getChipText()).toContain('photo.png'))
  })

  it('revokes the object URL on unmount', async () => {
    const { unmount } = render(<MessageAttachments attachments={[attachment()]} conversationId="c-1" />)
    await screen.findByRole('img', { name: 'photo.png' })
    expect(createObjectUrl).toHaveBeenCalledTimes(1)
    unmount()
    expect(revokeObjectUrl).toHaveBeenCalledWith('blob:mock-url')
  })
})

function getChipText(): string {
  const el = document.body.querySelector('ul span')
  return el ? el.textContent ?? '' : ''
}
