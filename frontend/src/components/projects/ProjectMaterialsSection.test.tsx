// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { ProjectMaterial } from '../../api/types'
import { ProjectMaterialsSection } from './ProjectMaterialsSection'

const materialsMock = vi.fn()
const contextMock = vi.fn()
const setMaterialKindMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  projectWorkspaceApi: {
    materials: (...args: unknown[]) => materialsMock(...args),
    materialContext: (...args: unknown[]) => contextMock(...args),
    setMaterialKind: (...args: unknown[]) => setMaterialKindMock(...args),
  },
  workspaceApi: { download: vi.fn() },
  triggerBlobDownload: vi.fn(),
}))

function material(id: string, name: string, kind: string): ProjectMaterial {
  return {
    id,
    name,
    path: `docs/${name}`,
    mime: 'text/markdown',
    size_bytes: 42,
    material_kind: kind,
    updated_at: '2026-12-01T00:00:00Z',
  }
}

describe('ProjectMaterialsSection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    materialsMock.mockReset()
    contextMock.mockReset()
    setMaterialKindMock.mockReset()
  })

  it('groups materials into sources, drafts, results and archive', async () => {
    materialsMock.mockResolvedValue({
      source: [material('s1', 'Source A', 'source')],
      working: [material('w1', 'Draft A', 'working')],
      result: [material('r1', 'Result A', 'result')],
      archive: [material('a1', 'Archived A', 'archive')],
      toc: ['Manual › §1 › §1.1'],
    })

    render(<ProjectMaterialsSection projectId="p1" />)

    const source = await screen.findByRole('region', { name: 'Sources' })
    const working = screen.getByRole('region', { name: 'Drafts' })
    const result = screen.getByRole('region', { name: 'Results' })
    const archive = screen.getByRole('region', { name: 'Archive' })

    expect(within(source).getByText('Source A')).toBeTruthy()
    expect(within(working).getByText('Draft A')).toBeTruthy()
    expect(within(result).getByText('Result A')).toBeTruthy()
    expect(within(archive).getByText('Archived A')).toBeTruthy()
    expect(screen.getByText('Manual › §1 › §1.1')).toBeTruthy()
  })

  it('changes a material group and reloads the materials', async () => {
    materialsMock
      .mockResolvedValueOnce({
        source: [material('s1', 'Source A', 'source')],
        working: [],
        result: [],
        archive: [],
        toc: [],
      })
      .mockResolvedValueOnce({
        source: [],
        working: [material('s1', 'Source A', 'working')],
        result: [],
        archive: [],
        toc: [],
      })
    setMaterialKindMock.mockResolvedValue(material('s1', 'Source A', 'working'))

    render(<ProjectMaterialsSection projectId="p1" />)

    await screen.findByText('Source A')
    const select = screen.getByLabelText('Change group of “Source A”')
    fireEvent.change(select, { target: { value: 'working' } })

    await waitFor(() =>
      expect(setMaterialKindMock).toHaveBeenCalledWith('p1', 's1', 'working'),
    )
    await waitFor(() => expect(materialsMock).toHaveBeenCalledTimes(2))

    const working = await screen.findByRole('region', { name: 'Drafts' })
    expect(within(working).getByText('Source A')).toBeTruthy()
  })
})
