// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AttachmentRead, WorkspaceFile, WorkspaceFileList } from '../../api/types'
import i18n from '../../i18n'
import { ChatFilesPanel } from './ChatFilesPanel'

const triggerDownloadMock = vi.fn()
const listWorkspaceMock = vi.fn()
const downloadWorkspaceMock = vi.fn()
const extractWorkspaceMock = vi.fn()
const extractedTextMock = vi.fn()
const uploadWorkspaceMock = vi.fn()
const removeWorkspaceMock = vi.fn()
const replaceWorkspaceMock = vi.fn()
const fileVersionsMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  triggerBlobDownload: (...args: unknown[]) => triggerDownloadMock(...args),
  workspaceApi: {
    list: (...args: unknown[]) => listWorkspaceMock(...args),
    download: (...args: unknown[]) => downloadWorkspaceMock(...args),
    upload: (...args: unknown[]) => uploadWorkspaceMock(...args),
    remove: (...args: unknown[]) => removeWorkspaceMock(...args),
    extract: (...args: unknown[]) => extractWorkspaceMock(...args),
    extractedText: (...args: unknown[]) => extractedTextMock(...args),
    replaceFile: (...args: unknown[]) => replaceWorkspaceMock(...args),
    fileVersions: (...args: unknown[]) => fileVersionsMock(...args),
  },
}))

function attachment(id: string, name: string, path: string, extractStatus: AttachmentRead['extract_status'] = 'ready'): AttachmentRead {
  return {
    id,
    file_id: `file-${id}`,
    name,
    path,
    mime: 'text/plain',
    size_bytes: 1234,
    extract_status: extractStatus,
    created_at: '2026-01-01T00:00:00Z',
  }
}

function workspaceFile(id: string, name: string, path: string, extractStatus: WorkspaceFile['extract_status'] = 'ready'): WorkspaceFile {
  return {
    id,
    name,
    path,
    mime: 'text/plain',
    size_bytes: 9800,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    extract_status: extractStatus,
    extract_error: null,
    extracted_at: '2026-01-01T00:00:01Z',
  }
}

function workspaceList(items: WorkspaceFile[]): WorkspaceFileList {
  return {
    items,
    total: items.length,
    used_bytes: items.reduce((sum, f) => sum + f.size_bytes, 0),
    limits: { max_file_bytes: 10_000_000, max_project_bytes: 100_000_000, max_files: 100 },
  }
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  triggerDownloadMock.mockReset()
  listWorkspaceMock.mockReset()
  downloadWorkspaceMock.mockReset()
  extractWorkspaceMock.mockReset()
  extractedTextMock.mockReset()
  uploadWorkspaceMock.mockReset()
  removeWorkspaceMock.mockReset()
  replaceWorkspaceMock.mockReset()
  fileVersionsMock.mockReset()
})

function renderPanel(props: Parameters<typeof ChatFilesPanel>[0]): void {
  render(<ChatFilesPanel {...props} />)
}

describe('ChatFilesPanel attachments (chat without a project)', () => {
  const attachments = [
    attachment('a1', 'plan.md', 'docs/plan.md'),
    attachment('a2', 'notes.txt', 'notes.txt', 'none'),
  ]

  it('renders attachment rows with name, path, size and view/download actions', () => {
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments,
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })

    expect(screen.getByText('plan.md')).toBeTruthy()
    expect(screen.getAllByText('notes.txt').length).toBeGreaterThan(0)
    expect(screen.getAllByText('1.2 KB').length).toBeGreaterThan(0)
  })

  it('shows only icon, name, size and download for attachments (no status badge)', () => {
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments,
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    expect(screen.queryByText(i18n.t('attach.status.unsupported'))).toBeNull()
    expect(screen.getAllByText('notes.txt').length).toBeGreaterThan(0)
    expect(screen.getAllByText('1.2 KB').length).toBeGreaterThan(0)
  })

  it('groups attachments into folders by their path', () => {
    const folded = [
      { ...attachments[0], path: 'Изображения/photo.png', name: 'photo.png' },
      attachments[1],
    ]
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments: folded,
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    expect(screen.getByText('Изображения')).toBeTruthy()
    expect(screen.getByText('photo.png')).toBeTruthy()
  })

  it('filters attachments by name and path, case-insensitively', () => {
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments,
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    const input = screen.getByLabelText(i18n.t('chat.filesFilterAria'))
    fireEvent.change(input, { target: { value: 'NOTES' } })
    expect(screen.getAllByText('notes.txt').length).toBeGreaterThan(0)
    expect(screen.queryByText('plan.md')).toBeNull()
  })

  it('shows the empty state when there are no attachments', () => {
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments: [],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    expect(screen.getByText(i18n.t('chat.filesEmpty'))).toBeTruthy()
  })

  it('shows the no-results state when the filter matches nothing', () => {
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments,
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    fireEvent.change(screen.getByLabelText(i18n.t('chat.filesFilterAria')), {
      target: { value: 'zzz-nothing' },
    })
    expect(screen.getByText(i18n.t('chat.filesPanelNoResults'))).toBeTruthy()
  })

  it('calls onViewAttachment when the file name is clicked', () => {
    const onView = vi.fn()
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments,
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: onView,
      onDownloadAttachment: vi.fn(),
    })
    fireEvent.click(screen.getByText('plan.md'))
    expect(onView).toHaveBeenCalledWith(attachments[0])
  })
})

describe('ChatFilesPanel workspace (chat in a project)', () => {
  it('renders the workspace tree and hides delete actions', async () => {
    listWorkspaceMock.mockResolvedValue(workspaceList([workspaceFile('f1', 'plan.md', 'docs/plan.md')]))
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: 'p1',
      attachments: [],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })

    await waitFor(() => expect(screen.getByText('plan.md')).toBeTruthy())
    expect(listWorkspaceMock).toHaveBeenCalledWith('p1', expect.anything())
    // The read-only panel exposes Open but not Delete.
    expect(
      screen.getByRole('button', { name: i18n.t('extract.viewAria', { name: 'plan.md' }) }),
    ).toBeTruthy()
    expect(screen.queryByLabelText('Delete “plan.md”')).toBeNull()
  })

  it('groups folders and filters the tree by name/path', async () => {
    listWorkspaceMock.mockResolvedValue(
      workspaceList([
        workspaceFile('f1', 'plan.md', 'docs/plan.md'),
        workspaceFile('f2', 'readme.txt', 'root.txt'),
      ]),
    )
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: 'p1',
      attachments: [],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })

    await waitFor(() => expect(screen.getByText('plan.md')).toBeTruthy())
    expect(screen.getByText('readme.txt')).toBeTruthy()

    fireEvent.change(screen.getByLabelText(i18n.t('chat.filesFilterAria')), {
      target: { value: 'README' },
    })
    expect(screen.getByText('readme.txt')).toBeTruthy()
    expect(screen.queryByText('plan.md')).toBeNull()
  })

  it('shows the project empty state when the workspace has no files', async () => {
    listWorkspaceMock.mockResolvedValue(workspaceList([]))
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: 'p1',
      attachments: [],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    await waitFor(() =>
      expect(screen.getByText(i18n.t('project.files.emptyTitle'))).toBeTruthy(),
    )
  })

  it('shows empty folders like the project page (BUG-035)', async () => {
    listWorkspaceMock.mockResolvedValue({
      ...workspaceList([]),
      folders: ['empty', 'empty/nested'],
    })
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: 'p1',
      attachments: [],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })

    await waitFor(() =>
      expect(screen.getByRole('button', { name: /Folder “empty”/ })).toBeTruthy(),
    )
    expect(screen.getByRole('button', { name: /Folder “empty\/nested”/ })).toBeTruthy()
    // It is not "no files": the tree is shown.
    expect(screen.queryByText(i18n.t('project.files.emptyTitle'))).toBeNull()
  })

  it('replaces a file and opens its version history in a project chat', async () => {
    const original = workspaceFile('f1', 'plan.md', 'docs/plan.md')
    const updated = { ...original, id: 'f2', version: 2 }
    listWorkspaceMock.mockResolvedValue(workspaceList([original]))
    replaceWorkspaceMock.mockResolvedValue(updated)
    fileVersionsMock.mockResolvedValue({
      items: [
        {
          id: 'f2',
          version: 2,
          size_bytes: 9800,
          sha256: 'b'.repeat(64),
          mime: 'text/plain',
          created_at: '2026-01-02T00:00:00Z',
          is_current: true,
        },
        {
          id: 'f1',
          version: 1,
          size_bytes: 9000,
          sha256: 'a'.repeat(64),
          mime: 'text/plain',
          created_at: '2026-01-01T00:00:00Z',
          is_current: false,
        },
      ],
      total: 2,
    })
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: 'p1',
      attachments: [],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })

    await waitFor(() => expect(screen.getByText('plan.md')).toBeTruthy())
    fireEvent.click(
      screen.getByRole('button', {
        name: i18n.t('project.files.replaceAria', { name: 'plan.md' }),
      }),
    )
    const replacement = new File(['new plan'], 'plan.md', { type: 'text/plain' })
    fireEvent.change(screen.getByLabelText(i18n.t('project.files.replaceSelectAria')), {
      target: { files: [replacement] },
    })
    const confirm = await screen.findByRole('dialog')
    fireEvent.click(
      within(confirm).getByRole('button', {
        name: i18n.t('project.files.replaceConfirm'),
      }),
    )

    await waitFor(() =>
      expect(replaceWorkspaceMock).toHaveBeenCalledWith('p1', 'f1', replacement),
    )
    expect((await screen.findByRole('status')).textContent).toContain('v2')

    fireEvent.click(
      screen.getByRole('button', {
        name: i18n.t('project.files.versionsAria', { name: 'plan.md' }),
      }),
    )
    await waitFor(() =>
      expect(fileVersionsMock).toHaveBeenCalledWith('p1', 'f1', expect.anything()),
    )
    const versionsDialog = await screen.findByRole('dialog')
    expect(within(versionsDialog).getByText(i18n.t('project.files.versionsTitle'))).toBeTruthy()
    expect(await within(versionsDialog).findByText('v2')).toBeTruthy()
    expect(within(versionsDialog).getByText('v1')).toBeTruthy()
  })
})

describe('ChatFilesPanel chrome', () => {
  it('closes via the header close button', () => {
    const onClose = vi.fn()
    renderPanel({
      open: true,
      onClose,
      projectId: null,
      attachments: [attachment('a1', 'x.txt', 'x.txt')],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    fireEvent.click(screen.getByRole('button', { name: i18n.t('chat.filesPanelClose') }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('closes on Escape', () => {
    const onClose = vi.fn()
    renderPanel({
      open: true,
      onClose,
      projectId: null,
      attachments: [attachment('a1', 'x.txt', 'x.txt')],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('uses the project title for the panel heading in a project chat', async () => {
    listWorkspaceMock.mockResolvedValue(workspaceList([workspaceFile('f1', 'a.txt', 'a.txt')]))
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: 'p1',
      attachments: [],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    expect(await screen.findByText(i18n.t('chat.filesProjectTitle'))).toBeTruthy()
  })

  it('uses an opaque surface background on mobile (no translucent overlay)', () => {
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments: [attachment('a1', 'x.txt', 'x.txt')],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    const aside = screen.getByRole('complementary')
    expect(aside.className).toContain('bg-surface')
    expect(aside.className).not.toContain('bg-surface/70')
  })

  it('auto-focuses the filter on a fine-pointer device', () => {
    vi.stubGlobal(
      'matchMedia',
      (query: string) =>
        ({
          matches: query === '(pointer: fine)',
          media: query,
          onchange: null,
          addListener: () => {},
          removeListener: () => {},
          addEventListener: () => {},
          removeEventListener: () => {},
          dispatchEvent: () => false,
        }) as unknown as MediaQueryList,
    )
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments: [attachment('a1', 'x.txt', 'x.txt')],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    expect(document.activeElement).toBe(screen.getByLabelText(i18n.t('chat.filesFilterAria')))
    vi.unstubAllGlobals()
  })

  it('does not auto-focus the filter on a coarse-pointer (touch) device', () => {
    vi.stubGlobal(
      'matchMedia',
      (query: string) =>
        ({
          matches: false,
          media: query,
          onchange: null,
          addListener: () => {},
          removeListener: () => {},
          addEventListener: () => {},
          removeEventListener: () => {},
          dispatchEvent: () => false,
        }) as unknown as MediaQueryList,
    )
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments: [attachment('a1', 'x.txt', 'x.txt')],
      attachmentsError: null,
      attachmentsStuck: false,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    expect(document.activeElement).not.toBe(screen.getByLabelText(i18n.t('chat.filesFilterAria')))
    vi.unstubAllGlobals()
  })

  it('shows a stuck banner with a retry when attachment processing timed out', () => {
    renderPanel({
      open: true,
      onClose: vi.fn(),
      projectId: null,
      attachments: [attachment('a1', 'plan.md', 'docs/plan.md', 'pending')],
      attachmentsError: null,
      attachmentsStuck: true,
      onReloadAttachments: vi.fn(),
      onViewAttachment: vi.fn(),
      onDownloadAttachment: vi.fn(),
    })
    expect(screen.getByText(i18n.t('chat.filesStuckError'))).toBeTruthy()
    expect(screen.getByRole('button', { name: i18n.t('common.retry') })).toBeTruthy()
  })
})