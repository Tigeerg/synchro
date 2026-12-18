// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { WorkspaceFile, WorkspaceFileVersion } from '../../api/types'
import i18n from '../../i18n'

const triggerDownloadMock = vi.fn()
const fileVersionsMock = vi.fn()
const downloadMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  triggerBlobDownload: (...args: unknown[]) => triggerDownloadMock(...args),
  workspaceApi: {
    fileVersions: (...args: unknown[]) => fileVersionsMock(...args),
    download: (...args: unknown[]) => downloadMock(...args),
  },
}))

import { WorkspaceFileVersionsDialog } from './WorkspaceFileVersionsDialog'

const FILE: WorkspaceFile = {
  id: 'f2',
  path: 'docs/report.pdf',
  name: 'report.pdf',
  mime: 'application/pdf',
  size_bytes: 2048,
  created_at: '2026-01-02T10:00:00Z',
  updated_at: '2026-01-02T10:00:00Z',
  extract_status: 'ready',
  extract_error: null,
  extracted_at: null,
  version: 2,
  file_group_id: 'g1',
  replaces_id: 'f1',
}

const VERSIONS: WorkspaceFileVersion[] = [
  {
    id: 'f2',
    version: 2,
    size_bytes: 2048,
    sha256: 'b'.repeat(64),
    mime: 'application/pdf',
    created_at: '2026-01-02T10:00:00Z',
    is_current: true,
  },
  {
    id: 'f1',
    version: 1,
    size_bytes: 1024,
    sha256: 'a'.repeat(64),
    mime: 'application/pdf',
    created_at: '2026-01-01T10:00:00Z',
    is_current: false,
  },
]

describe('WorkspaceFileVersionsDialog', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    triggerDownloadMock.mockReset()
    fileVersionsMock.mockReset()
    downloadMock.mockReset()
  })

  it('lists versions, marks the current one and downloads the chosen version', async () => {
    fileVersionsMock.mockResolvedValue({ items: VERSIONS, total: 2 })
    const blob = new Blob(['old version'])
    downloadMock.mockResolvedValue(blob)
    render(
      <WorkspaceFileVersionsDialog
        open
        projectId="p1"
        file={FILE}
        onClose={vi.fn()}
      />,
    )

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(i18n.t('project.files.versionsTitle'))).toBeTruthy()
    await waitFor(() => expect(within(dialog).getByText('v2')).toBeTruthy())
    expect(within(dialog).getByText('v1')).toBeTruthy()
    expect(within(dialog).getAllByText('current')).toHaveLength(1)
    expect(fileVersionsMock).toHaveBeenCalledWith('p1', 'f2', expect.anything())

    fireEvent.click(
      within(dialog).getByRole('button', {
        name: i18n.t('project.files.versionDownloadAria', { version: 1 }),
      }),
    )
    await waitFor(() => expect(downloadMock).toHaveBeenCalledWith('p1', 'f1'))
    await waitFor(() =>
      expect(triggerDownloadMock).toHaveBeenCalledWith(expect.any(Blob), 'report.pdf'),
    )
  })

  it('closes with Escape, the close button and the backdrop', async () => {
    fileVersionsMock.mockResolvedValue({ items: VERSIONS, total: 2 })
    const onClose = vi.fn()
    const view = render(
      <WorkspaceFileVersionsDialog open projectId="p1" file={FILE} onClose={onClose} />,
    )
    await screen.findByRole('dialog')

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)

    fireEvent.click(
      within(screen.getByRole('dialog')).getAllByRole('button', {
        name: i18n.t('common.close'),
      })[0],
    )
    expect(onClose).toHaveBeenCalledTimes(2)

    // Clicking the backdrop outside the dialog panel closes it as well.
    const backdrop = view.container.ownerDocument.body.querySelector('.fixed.inset-0')
    expect(backdrop).toBeTruthy()
    fireEvent.mouseDown(backdrop as Element)
    expect(onClose).toHaveBeenCalledTimes(3)
  })

  it('shows a clear error when versions cannot be loaded', async () => {
    fileVersionsMock.mockRejectedValue(new Error('network failed'))
    render(
      <WorkspaceFileVersionsDialog
        open
        projectId="p1"
        file={FILE}
        onClose={vi.fn()}
      />,
    )

    const dialog = await screen.findByRole('dialog')
    const alert = await within(dialog).findByRole('alert')
    expect(alert.textContent).toContain(i18n.t('errors.requestFailed'))
  })
})
