// @vitest-environment jsdom
import { fireEvent, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AttachmentRead } from '../../api/types'
import i18n from '../../i18n'
import { AttachChips } from './AttachChips'

function attachment(overrides: Partial<AttachmentRead> = {}): AttachmentRead {
  return {
    id: 'att-1',
    file_id: 'file-1',
    name: 'report.pdf',
    path: 'docs/report.pdf',
    mime: 'application/pdf',
    size_bytes: 2048,
    extract_status: 'ready',
    created_at: '',
    ...overrides,
  }
}

describe('AttachChips', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('renders nothing when there are no attachments', () => {
    const { container } = render(
      <AttachChips attachments={[]} detachingId={null} onDetach={() => {}} />,
    )
    expect(container.firstChild).toBeNull()
  })

  it('shows the file name, size and a ready badge', () => {
    const { getByText } = render(
      <AttachChips attachments={[attachment()]} detachingId={null} onDetach={() => {}} />,
    )
    expect(getByText('report.pdf')).toBeDefined()
    expect(getByText('2 KB')).toBeDefined()
    expect(getByText('Ready')).toBeDefined()
  })

  it('shows the pending badge and does not block', () => {
    const { getByText, queryByText } = render(
      <AttachChips
        attachments={[attachment({ extract_status: 'pending' })]}
        detachingId={null}
        onDetach={() => {}}
      />,
    )
    expect(getByText('Preparing')).toBeDefined()
    expect(queryByText('Ready')).toBeNull()
  })

  it('calls onDetach with the attachment id when removing', () => {
    const onDetach = vi.fn()
    const { getByRole } = render(
      <AttachChips
        attachments={[attachment()]}
        detachingId={null}
        onDetach={onDetach}
      />,
    )
    fireEvent.click(getByRole('button', { name: 'Detach “report.pdf”' }))
    expect(onDetach).toHaveBeenCalledWith('att-1')
  })
})
