// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { WorkspaceFile } from '../../api/types'
import type { WorkspaceFilesState } from '../../hooks/useWorkspaceFiles'

const stateRef = vi.hoisted(() => ({ current: null as unknown as WorkspaceFilesState }))

vi.mock('../../hooks/useWorkspaceFiles', () => ({
  useWorkspaceFiles: () => stateRef.current,
}))
vi.mock('./WorkspaceFilePreviewer', () => ({
  WorkspaceFilePreviewer: () => null,
}))

import { ProjectFilesManager } from './ProjectFilesManager'

function file(over: Partial<WorkspaceFile> = {}): WorkspaceFile {
  return {
    id: 'f1',
    path: 'docs/report.pdf',
    name: 'report.pdf',
    mime: 'application/pdf',
    size_bytes: 2048,
    extract_status: 'ready',
    extract_error: null,
    extracted_at: null,
    created_at: '',
    updated_at: '',
    ...over,
  }
}

function makeState(over: Partial<WorkspaceFilesState> = {}): WorkspaceFilesState {
  return {
    files: [
      file({ id: 'f1', path: 'docs/report.pdf', name: 'report.pdf' }),
      file({ id: 'f2', path: 'docs/notes.txt', name: 'notes.txt', extract_status: 'unsupported' }),
      file({ id: 'f3', path: 'root.txt', name: 'root.txt', extract_status: 'unsupported' }),
    ],
    folders: ['docs', 'docs/2026', 'empty'],
    total: 3,
    usedBytes: 4096,
    limits: { max_file_bytes: 10_000, max_project_bytes: 1_000_000, max_files: 100 },
    loading: false,
    error: null,
    busy: null,
    actionError: null,
    reload: vi.fn().mockResolvedValue(undefined),
    upload: vi.fn().mockResolvedValue({ ok: true, file: null, error: null }),
    replaceFile: vi
      .fn()
      .mockResolvedValue({ ok: true, file: null, unchanged: false, error: null }),
    download: vi.fn().mockResolvedValue(new Blob()),
    remove: vi.fn().mockResolvedValue(true),
    extract: vi.fn().mockResolvedValue(true),
    fetchText: vi.fn(),
    createFolder: vi.fn().mockResolvedValue(true),
    renameFile: vi.fn().mockResolvedValue(true),
    moveFile: vi.fn().mockResolvedValue(true),
    renameFolder: vi.fn().mockResolvedValue(true),
    removeFolder: vi.fn().mockResolvedValue(true),
    lastWriteError: vi.fn().mockReturnValue(null),
    clearActionError: vi.fn(),
    ...over,
  }
}

describe('ProjectFilesManager', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    stateRef.current = makeState()
  })

  it('renders the folder tree and every root file', () => {
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)
    expect(screen.getByText('QA')).toBeTruthy()
    expect(screen.getAllByText('docs').length).toBeGreaterThan(0)
    expect(screen.getByRole('button', { name: /Folder “empty”/ })).toBeTruthy()
    expect(screen.getAllByText('report.pdf').length).toBeGreaterThan(0)
    expect(screen.getByText('root.txt')).toBeTruthy()
  })

  it('keeps nested folders and files at their own depth', () => {
    stateRef.current = makeState({
      files: [
        file({ id: 'd1', path: 'docs/deep/report.pdf', name: 'report.pdf' }),
        file({ id: 'r1', path: 'root.txt', name: 'root.txt', extract_status: 'unsupported' }),
      ],
      folders: ['docs', 'docs/deep'],
    })
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    const folderRow = (name: string): HTMLElement =>
      screen
        .getByRole('button', { name: new RegExp(`Folder “${name}”`) })
        .closest('[data-depth]') as HTMLElement
    expect(folderRow('docs').getAttribute('data-depth')).toBe('0')
    expect(folderRow('docs/deep').getAttribute('data-depth')).toBe('1')

    const fileRow = screen.getByText('report.pdf').closest('li') as HTMLElement
    expect(fileRow.getAttribute('data-depth')).toBe('2')
    // Root file stays at the top level.
    expect((screen.getByText('root.txt').closest('li') as HTMLElement).getAttribute('data-depth')).toBe('0')
  })

  it('scrolls the file list inside its rounded container', () => {
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)
    const folderRow = screen.getByRole('button', { name: /Folder “docs”/ })
    const scrollable = document.querySelector('.overflow-y-auto')
    expect(scrollable).toBeTruthy()
    // The tree lives inside a scroll area, so rows cannot paint outside the pill.
    expect(scrollable?.contains(folderRow)).toBe(true)
  })

  it('filters files by name and hides unmatched empty folders', () => {
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)
    fireEvent.change(screen.getByPlaceholderText('Search by name'), {
      target: { value: 'notes' },
    })
    expect(screen.getByText('notes.txt')).toBeTruthy()
    expect(screen.queryByText('root.txt')).toBeNull()
    // The empty folder does not belong to any match.
    expect(screen.queryByRole('button', { name: /Folder “empty”/ })).toBeNull()
  })

  it('warns about folder contents before deleting', async () => {
    const state = makeState()
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    fireEvent.click(screen.getByRole('button', { name: 'Delete folder “docs”' }))
    // Two files live under "docs" (2 KB each).
    expect(await screen.findByText(/and 2 files inside/)).toBeTruthy()
    expect(screen.getAllByText(/4 KB/).length).toBeGreaterThan(0)

    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(state.removeFolder).not.toHaveBeenCalled()
  })

  it('deletes the folder only after the confirmation', async () => {
    const state = makeState()
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    fireEvent.click(screen.getByRole('button', { name: 'Delete folder “docs”' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Delete folder' }))

    await waitFor(() => expect(state.removeFolder).toHaveBeenCalledWith('docs'))
  })

  it('never offers the folder itself as a move destination', async () => {
    const state = makeState()
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    fireEvent.click(screen.getByRole('button', { name: 'Move folder “docs”' }))
    const select = await screen.findByLabelText('Destination folder')
    const values = Array.from(select.querySelectorAll('option')).map(
      (option) => (option as HTMLOptionElement).value,
    )
    // "docs" and everything below it cannot be a destination.
    expect(values).not.toContain('docs')
    expect(values).not.toContain('docs/2026')
    expect(values).toContain('empty')
    expect(values).toContain('')
  })

  it('creates a new folder with the typed path', async () => {
    const state = makeState()
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    fireEvent.click(screen.getByRole('button', { name: 'New folder' }))
    fireEvent.change(screen.getByLabelText('Folder path'), { target: { value: 'archive/2026' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))

    await waitFor(() => expect(state.createFolder).toHaveBeenCalledWith('archive/2026'))
  })

  it('renames a file with the typed name', async () => {
    const state = makeState()
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    fireEvent.click(screen.getByRole('button', { name: 'Rename “root.txt”' }))
    fireEvent.change(screen.getByLabelText('New file name'), { target: { value: 'readme.txt' } })
    fireEvent.click(screen.getByRole('button', { name: 'Rename' }))

    await waitFor(() =>
      expect(state.renameFile).toHaveBeenCalledWith(expect.objectContaining({ id: 'f3' }), 'readme.txt'),
    )
  })

  it('shows a failed rename error inside the open dialog (BUG-035)', async () => {
    const state = makeState({
      renameFile: vi.fn().mockResolvedValue(false),
      lastWriteError: vi.fn().mockReturnValue('a file with this path already exists'),
    })
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    fireEvent.click(screen.getByRole('button', { name: 'Rename “root.txt”' }))
    fireEvent.change(screen.getByLabelText('New file name'), { target: { value: 'report.pdf' } })
    fireEvent.click(screen.getByRole('button', { name: 'Rename' }))

    await waitFor(() => expect(state.renameFile).toHaveBeenCalled())
    const dialog = await screen.findByRole('dialog')
    // The dialog stays open and the message is inside it, not behind the overlay.
    const alert = within(dialog).getByRole('alert')
    expect(alert.textContent).toContain('a file with this path already exists')
    expect(within(dialog).getByLabelText('New file name')).toBeTruthy()
  })

  it('clears the upload destination when the folder no longer exists (BUG-035)', async () => {
    const first = makeState()
    stateRef.current = first
    const view = render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    fireEvent.change(screen.getByLabelText('Upload to'), { target: { value: 'docs' } })
    expect((screen.getByLabelText('Upload to') as HTMLSelectElement).value).toBe('docs')

    // The folder was deleted or renamed elsewhere: the list no longer has it.
    const second = makeState({ folders: ['empty'] })
    stateRef.current = second
    view.rerender(<ProjectFilesManager projectId="p1" projectName="QA" />)

    const file = new File(['x'], 'x.txt', { type: 'text/plain' })
    fireEvent.change(screen.getByLabelText('Choose a file to upload'), {
      target: { files: [file] },
    })

    // Without the reset an upload would silently recreate the stale folder.
    await waitFor(() => expect(second.upload).toHaveBeenCalledWith(file, ''))
  })

  async function chooseReplacement(name = 'report.pdf'): Promise<HTMLInputElement> {
    fireEvent.click(screen.getByRole('button', { name: `Replace “${name}”` }))
    const input = screen.getByLabelText('Choose a replacement file') as HTMLInputElement
    const replacement = new File(['new content'], name, { type: 'application/pdf' })
    fireEvent.change(input, { target: { files: [replacement] } })
    return input
  }

  it('confirms replacement and shows the new version notice', async () => {
    const state = makeState()
    const updated = file({ id: 'f4', path: 'docs/report.pdf', name: 'report.pdf', version: 2 })
    state.replaceFile = vi
      .fn()
      .mockResolvedValue({ ok: true, file: updated, unchanged: false, error: null })
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    await chooseReplacement()
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Replace “report.pdf”?')).toBeTruthy()
    expect(within(dialog).getByText('The current version will be kept in history.')).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Replace' }))

    await waitFor(() =>
      expect(state.replaceFile).toHaveBeenCalledWith(
        expect.objectContaining({ id: 'f1', name: 'report.pdf' }),
        expect.any(File),
      ),
    )
    expect((await screen.findByRole('status')).textContent).toContain(
      'Saved as a new version (v2)',
    )
  })

  it('does not call replaceFile when the confirmation is cancelled', async () => {
    const state = makeState()
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    await chooseReplacement()
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(state.replaceFile).not.toHaveBeenCalled()
  })

  it('reports an unchanged file when the replacement has the same hash', async () => {
    const state = makeState()
    const same = file({ id: 'f1', path: 'docs/report.pdf', name: 'report.pdf', version: 1 })
    state.replaceFile = vi
      .fn()
      .mockResolvedValue({ ok: true, file: same, unchanged: true, error: null })
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    await chooseReplacement()
    fireEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Replace' }),
    )

    expect((await screen.findByRole('status')).textContent).toContain(
      'The file has not changed',
    )
  })

  it('shows an API error when replacement fails', async () => {
    const state = makeState()
    state.replaceFile = vi.fn().mockResolvedValue({
      ok: false,
      file: null,
      unchanged: false,
      error: 'a file with this path already exists',
    })
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    await chooseReplacement()
    fireEvent.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Replace' }),
    )

    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('a file with this path already exists')
  })

  it('notes a suffixed upload name', async () => {
    const state = makeState()
    const suffixed = file({
      id: 'f4',
      path: 'docs/report (2).pdf',
      name: 'report (2).pdf',
    })
    state.upload = vi
      .fn()
      .mockResolvedValue({ ok: true, file: suffixed, error: null })
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    const upload = new File(['other'], 'report.pdf', { type: 'application/pdf' })
    fireEvent.change(screen.getByLabelText('Choose a file to upload'), {
      target: { files: [upload] },
    })

    expect((await screen.findByRole('status')).textContent).toContain(
      'Saved as “report (2).pdf”',
    )
  })

  it('notes when the uploaded file already exists', async () => {
    const state = makeState()
    const existing = file({ id: 'f1', path: 'docs/report.pdf', name: 'report.pdf' })
    state.upload = vi
      .fn()
      .mockResolvedValue({ ok: true, file: existing, error: null })
    stateRef.current = state
    render(<ProjectFilesManager projectId="p1" projectName="QA" />)

    const upload = new File(['same'], 'report.pdf', { type: 'application/pdf' })
    fireEvent.change(screen.getByLabelText('Choose a file to upload'), {
      target: { files: [upload] },
    })

    expect((await screen.findByRole('status')).textContent).toContain(
      'This file already exists',
    )
  })
})
