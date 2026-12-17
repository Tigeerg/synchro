// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within, cleanup } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ProjectMaterial, WorkItem, WorkspaceFile } from '../../api/types'
import { ProjectMaterialsSection } from './ProjectMaterialsSection'

const api = vi.hoisted(() => ({
  materials: vi.fn(), materialContext: vi.fn(), setMaterialKind: vi.fn(),
  listWorkItems: vi.fn(), getWorkItem: vi.fn(), updateWorkItem: vi.fn(),
  download: vi.fn(), trigger: vi.fn(),
}))
const preview = vi.hoisted(() => vi.fn())
vi.mock('react-i18next', async (importOriginal) => ({
  ...await importOriginal<typeof import('react-i18next')>(),
  useTranslation: () => ({ t: (key: string, options?: { name?: string }) => options?.name ? `${key}:${options.name}` : key }),
}))
vi.mock('../../api/endpoints', () => ({
  projectWorkspaceApi: api, workspaceApi: { download: api.download }, triggerBlobDownload: api.trigger,
}))
vi.mock('./WorkspaceFilePreviewer', () => ({
  WorkspaceFilePreviewer: (props: { file: WorkspaceFile | null; files: WorkspaceFile[]; onOpenFile: (file: WorkspaceFile) => void; onDownload: (file: WorkspaceFile) => void }) => {
    preview(props)
    return props.file ? <div role="dialog" aria-label="Preview"><button onClick={() => props.onDownload(props.file!)}>Download preview</button></div> : null
  },
}))
const key = (name: string): string => `project.workspace.redesign.${name}`
function material(id: string, path: string, kind = 'source'): ProjectMaterial {
  return { id, name: path.split('/').at(-1)!, path, mime: 'text/markdown', size_bytes: 42, material_kind: kind, updated_at: '2026-12-01T00:00:00Z' }
}
function task(overrides: Partial<WorkItem> = {}): WorkItem {
  return {
    id: 'task1', project_id: 'p1', title: 'Prepare proposal', goal: null, expected_result: null,
    status: 'ready', hold: 'none', assignee_kind: null, assignee_ref: null, reviewer_kind: null,
    reviewer_ref: null, position: 0, dependencies: [], result_summary: null, result_file_id: null,
    run_id: null, created_at: '', updated_at: '', materials: [], ...overrides,
  }
}
function openLibrary(): void { fireEvent.click(screen.getByRole('button', { name: key('documentLibrary') })) }
afterEach(cleanup)
beforeEach(() => {
  Object.values(api).forEach((mock) => mock.mockReset())
  preview.mockClear()
  api.materials.mockResolvedValue({
    source: [material('doc', 'proposals/client-a/brief.md'), material('config', '.opencode/skills/readme.md'), material('script', 'scripts/README.md'), material('env', '.env'), material('code', 'src/main.ts')],
    working: [], result: [material('result', 'results/proposal.pdf', 'result')], archive: [], toc: [],
  })
  api.listWorkItems.mockResolvedValue([task()])
  api.materialContext.mockResolvedValue({ file_id: 'doc', used_in: [{ id: 'task1', title: 'Prepare proposal', status: 'ready' }], replaces: ['old'], versions: 1 })
})

describe('ProjectMaterialsSection', () => {
  it('defaults to task inputs and outputs, rather than dumping sources', async () => {
    render(<ProjectMaterialsSection projectId="p1" />)
    await screen.findByText('Prepare proposal')
    expect(screen.getByText(key('noTaskInputs'))).toBeTruthy()
    expect(screen.queryByText('brief.md')).toBeNull()
    expect(screen.getByRole('button', { name: key('attachDocuments') })).toBeTruthy()
  })

  it('excludes configuration and scripts from the document library and searches full paths', async () => {
    render(<ProjectMaterialsSection projectId="p1" />)
    await screen.findByText('Prepare proposal')
    openLibrary()
    expect(screen.getByText('brief.md')).toBeTruthy()
    expect(screen.queryByText('readme.md')).toBeNull()
    expect(screen.queryByText('README.md')).toBeNull()
    expect(screen.queryByText('.env')).toBeNull()
    expect(screen.queryByText('main.ts')).toBeNull()
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'client-a/' } })
    expect(screen.getByText('brief.md')).toBeTruthy()
    expect(screen.queryByText('proposal.pdf')).toBeNull()
  })

  it('links documents while preserving the latest source/input/output relations', async () => {
    const links = [
      { file_id: 'prior', name: 'prior', path: 'prior.md', material_kind: 'source', role: 'input' },
      { file_id: 'result', name: 'proposal', path: 'proposal.pdf', material_kind: 'result', role: 'output' },
    ]
    api.getWorkItem.mockResolvedValue({ ...task({ materials: links }), events: [] })
    api.updateWorkItem.mockResolvedValue(task({ materials: [...links, { file_id: 'doc', name: 'brief.md', path: 'proposals/client-a/brief.md', material_kind: 'source', role: 'source' }] }))
    render(<ProjectMaterialsSection projectId="p1" />)
    fireEvent.click(await screen.findByRole('button', { name: key('attachDocuments') }))
    const dialog = screen.getByRole('dialog', { name: key('attachDocuments') })
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /brief.md/ }))
    fireEvent.click(within(dialog).getByRole('button', { name: key('linkDocuments') }))
    await waitFor(() => expect(api.updateWorkItem).toHaveBeenCalledWith('p1', 'task1', { materials: [
      { file_id: 'prior', role: 'input' }, { file_id: 'result', role: 'output' }, { file_id: 'doc', role: 'source' },
    ] }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: key('attachDocuments') })).toBeNull())
    expect(screen.getByText('brief.md')).toBeTruthy()
    expect(api.setMaterialKind).not.toHaveBeenCalled()
  })

  it('opens task cards and used-in task references, keeping all files available to the viewer', async () => {
    const onOpenTask = vi.fn()
    const onOpenFiles = vi.fn()
    render(<ProjectMaterialsSection projectId="p1" onOpenTask={onOpenTask} onOpenFiles={onOpenFiles} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Prepare proposal' }))
    expect(onOpenTask).toHaveBeenCalledWith('task1')
    fireEvent.click(screen.getByRole('button', { name: key('allProjectFiles') }))
    expect(onOpenFiles).toHaveBeenCalledOnce()
    openLibrary()
    fireEvent.click(screen.getByRole('button', { name: 'project.workspace.materials.openAria:brief.md' }))
    expect(await screen.findByRole('dialog', { name: 'Preview' })).toBeTruthy()
    await screen.findByRole('button', { name: 'Prepare proposal' })
    fireEvent.click(screen.getByRole('button', { name: 'Prepare proposal' }))
    expect(onOpenTask).toHaveBeenCalledTimes(2)
    const props = preview.mock.lastCall?.[0] as { file: WorkspaceFile; files: WorkspaceFile[] }
    expect(props.file.path).toBe('proposals/client-a/brief.md')
    expect(props.files.map((file) => file.id)).toContain('config')
    expect(screen.getByText(key('provenanceHint'))).toBeTruthy()
  })

  it('shows only selected deliverable groups, not all source documents', async () => {
    render(<ProjectMaterialsSection projectId="p1" />)
    await screen.findByText('Prepare proposal')
    fireEvent.click(screen.getByRole('button', { name: key('deliverables') }))
    expect(screen.getByText('proposal.pdf')).toBeTruthy()
    expect(screen.queryByText('brief.md')).toBeNull()
  })

  it('downloads the selected preview without mutating any material', async () => {
    const blob = new Blob(['document'])
    api.download.mockResolvedValue(blob)
    render(<ProjectMaterialsSection projectId="p1" />)
    await screen.findByText('Prepare proposal')
    openLibrary()
    fireEvent.click(screen.getByRole('button', { name: 'project.workspace.materials.openAria:brief.md' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Download preview' }))
    await waitFor(() => expect(api.trigger).toHaveBeenCalledWith(blob, 'brief.md'))
    expect(api.download).toHaveBeenCalledWith('p1', 'doc')
    expect(api.setMaterialKind).not.toHaveBeenCalled()
  })

  it('keeps the selection dialog and links intact when saving fails', async () => {
    api.getWorkItem.mockResolvedValue({ ...task(), events: [] })
    api.updateWorkItem.mockRejectedValue(new Error('internal stack must stay hidden'))
    render(<ProjectMaterialsSection projectId="p1" />)
    fireEvent.click(await screen.findByRole('button', { name: key('attachDocuments') }))
    const dialog = screen.getByRole('dialog', { name: key('attachDocuments') })
    fireEvent.click(within(dialog).getByRole('checkbox', { name: /brief.md/ }))
    fireEvent.click(within(dialog).getByRole('button', { name: key('linkDocuments') }))
    expect(await screen.findByRole('alert')).toHaveProperty('textContent', key('attachError'))
    expect(screen.queryByText('internal stack must stay hidden')).toBeNull()
    expect(screen.getByRole('dialog', { name: key('attachDocuments') })).toBeTruthy()
  })

  it('caps library rendering at forty documents and loads more on request', async () => {
    api.materials.mockResolvedValue({ source: Array.from({ length: 45 }, (_, index) => material(`${index}`, `docs/doc-${index.toString().padStart(2, '0')}.md`)), working: [], result: [], archive: [], toc: [] })
    render(<ProjectMaterialsSection projectId="p1" />)
    await screen.findByText('Prepare proposal')
    openLibrary()
    expect(screen.queryByText('doc-44.md')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: key('moreDocuments') }))
    expect(screen.getByText('doc-44.md')).toBeTruthy()
  })

  it('ignores a late project response after switching projects', async () => {
    let resolveOld: ((value: unknown) => void) | undefined
    api.materials.mockImplementationOnce(() => new Promise((resolve) => { resolveOld = resolve }))
    const { rerender } = render(<ProjectMaterialsSection projectId="old" />)
    rerender(<ProjectMaterialsSection projectId="new" />)
    await screen.findByText('Prepare proposal')
    resolveOld?.({ source: [material('old', 'stale.md')], working: [], result: [], archive: [], toc: [] })
    openLibrary()
    expect(screen.queryByText('stale.md')).toBeNull()
    expect(screen.getByText('brief.md')).toBeTruthy()
  })
})
