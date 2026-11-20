// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { bugReportsApi } from '../../api/endpoints'
import { BugReportDialog } from './BugReportDialog'

vi.mock('../../api/client', () => ({ getLastRequestId: () => 'req-1' }))
vi.mock('../../api/endpoints', () => ({
  bugReportsApi: {
    create: vi.fn(),
    uploadScreenshot: vi.fn(),
    listMine: vi.fn(),
  },
}))

beforeAll(async () => {
  await i18n.changeLanguage('en')
})

beforeEach(() => {
  ;(globalThis.URL as unknown as { createObjectURL: () => string }).createObjectURL = () =>
    'blob:mock'
  ;(globalThis.URL as unknown as { revokeObjectURL: () => void }).revokeObjectURL = () => {}
  ;(bugReportsApi.create as unknown as ReturnType<typeof vi.fn>).mockResolvedValue({
    id: 'br1',
    public_id: 'BR-2026-0001',
  })
  ;(bugReportsApi.uploadScreenshot as unknown as ReturnType<typeof vi.fn>).mockResolvedValue({
    id: 'br1',
    public_id: 'BR-2026-0001',
  })
  ;(bugReportsApi.listMine as unknown as ReturnType<typeof vi.fn>).mockResolvedValue({
    items: [
      {
        id: 'old1',
        public_id: 'BR-2026-0009',
        title: 'Earlier report',
        description: 'x',
        steps: null,
        expected: null,
        actual: null,
        severity: 'medium',
        status: 'triaged',
        context: null,
        created_at: '2026-11-18T20:38:00Z',
        updated_at: '2026-11-18T20:38:00Z',
        expires_at: null,
      },
    ],
    total: 1,
  })
})

describe('BugReportDialog', () => {
  it('accepts a pasted screenshot and submits it', async () => {
    const onClose = vi.fn()
    render(<BugReportDialog open onClose={onClose} />)

    const textarea = screen.getByPlaceholderText(/What you did/)
    fireEvent.change(textarea, { target: { value: 'Uploading an attachment hangs' } })

    const file = new File(['png'], 'shot.png', { type: 'image/png' })
    const clipboardData = {
      items: [{ kind: 'file', type: 'image/png', getAsFile: () => file }],
    }
    fireEvent.paste(textarea, { clipboardData })

    // Preview thumbnail appears after the paste.
    await waitFor(() => expect(screen.getByAltText('Problem screenshot')).toBeTruthy())

    fireEvent.click(screen.getByRole('button', { name: 'Send' }))

    await waitFor(() => expect(bugReportsApi.create).toHaveBeenCalled())
    const payload = (bugReportsApi.create as unknown as ReturnType<typeof vi.fn>).mock.calls[0][0]
    expect(payload.description).toBe('Uploading an attachment hangs')
    expect(payload.context.last_request_id).toBe('req-1')
    await waitFor(() =>
      expect(bugReportsApi.uploadScreenshot).toHaveBeenCalledWith('br1', file, 'shot.png'),
    )
    expect(await screen.findByText('BR-2026-0001')).toBeTruthy()
  })

  it('shows the user own report history', async () => {
    render(<BugReportDialog open onClose={vi.fn()} />)
    const toggle = await screen.findByRole('button', { name: /My reports/ })
    fireEvent.click(toggle)
    expect(await screen.findByText('BR-2026-0009')).toBeTruthy()
    expect(screen.getByText('Earlier report')).toBeTruthy()
    expect(screen.getByText('Triaged')).toBeTruthy()
  })
})
