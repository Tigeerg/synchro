// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { WorkspaceFile } from '../../api/types'
import { WorkspaceFileRow } from './WorkspaceFileRow'

function file(over: Partial<WorkspaceFile> = {}): WorkspaceFile {
  return {
    id: 'f1',
    path: 'notes.txt',
    name: 'notes.txt',
    mime: 'text/plain',
    size_bytes: 10,
    extract_status: 'ready',
    extract_error: null,
    extracted_at: null,
    created_at: '',
    updated_at: '',
    ...over,
  }
}

function renderRow(over: Partial<WorkspaceFile>, onView = vi.fn()) {
  render(
    <WorkspaceFileRow
      file={file(over)}
      busyFor={null}
      anyBusy={false}
      onDownload={vi.fn()}
      onView={onView}
      onRetry={vi.fn()}
      onRefresh={vi.fn()}
    />,
  )
  return onView
}

describe('WorkspaceFileRow opening', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('opens a file whose extraction failed (no blocking, BUG-036)', () => {
    const onView = renderRow({ extract_status: 'failed' })
    const eye = screen.getByRole('button', { name: /Open “notes.txt”/ })
    expect((eye as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(eye)
    expect(onView).toHaveBeenCalledTimes(1)
  })

  it('opens an image even though text extraction is unsupported', () => {
    const onView = renderRow({
      name: 'photo.svg',
      path: 'photo.svg',
      mime: 'image/svg+xml',
      extract_status: 'unsupported',
    })
    fireEvent.click(screen.getByRole('button', { name: /Open “photo.svg”/ }))
    expect(onView).toHaveBeenCalledTimes(1)
  })

  it('opens a pending file as well', () => {
    const onView = renderRow({ extract_status: 'pending' })
    fireEvent.click(screen.getByRole('button', { name: /Open “notes.txt”/ }))
    expect(onView).toHaveBeenCalledTimes(1)
  })

  it('shows a compact version badge only above v1', () => {
    const view = render(
      <WorkspaceFileRow
        file={file({ version: 2 })}
        busyFor={null}
        anyBusy={false}
        onDownload={vi.fn()}
        onView={vi.fn()}
        onRetry={vi.fn()}
        onRefresh={vi.fn()}
      />,
    )
    expect(screen.getByText('v2')).toBeTruthy()
    view.unmount()
    render(
      <WorkspaceFileRow
        file={file({ version: 1 })}
        busyFor={null}
        anyBusy={false}
        onDownload={vi.fn()}
        onView={vi.fn()}
        onRetry={vi.fn()}
        onRefresh={vi.fn()}
      />,
    )
    expect(screen.queryByText('v1')).toBeNull()
  })
})