// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { conversationsApi } from '../../api/endpoints'
import type { Conversation, MovePreview, Project } from '../../api/types'
import i18n from '../../i18n'
import { ProjectPickerDialog } from './ProjectPickerDialog'

vi.mock('../../api/endpoints', () => ({
  conversationsApi: { update: vi.fn(), movePreview: vi.fn() },
}))
vi.mock('react-router-dom', () => ({ Link: () => null }))

const updateMock = vi.mocked(conversationsApi.update)
const previewMock = vi.mocked(conversationsApi.movePreview)

const project: Project = {
  id: 'p1',
  name: 'Project One',
  description: null,
  color: null,
  mode: 'files',
  preset_key: null,
  default_agent_key: 'a1',
  agent_keys: ['a1'],
  provider_profile_id: null,
  conversation_count: 0,
  created_at: '',
  updated_at: '',
}

function conversation(projectId: string | null = null): Conversation {
  return {
    id: 'c1',
    title: 'Docs chat',
    mode: 'standard',
    model: 'test-model',
    system_prompt: null,
    summary: null,
    pinned: false,
    archived: false,
    tags: [],
    message_count: 1,
    project_id: projectId,
    agent_key: null,
    preset_key: null,
    project_name: null,
    provider_profile_id: null,
    style: null,
    image_model: null,
    research_mode: false,
    plan_mode: false,
    critic_mode: false,
    created_at: '',
    updated_at: '',
  }
}

function preview(
  chatFiles: string[],
  projectHasFiles: boolean,
  folders: string[],
): MovePreview {
  return {
    chat_files: chatFiles,
    project_has_files: projectHasFiles,
    project_folders: folders,
  }
}

function renderDialog(current = conversation()) {
  const onSaved = vi.fn()
  const onClose = vi.fn()
  render(
    <ProjectPickerDialog
      open
      conversation={current}
      projects={[project]}
      onClose={onClose}
      onSaved={onSaved}
    />,
  )
  return { onSaved, onClose }
}

async function pickProject(): Promise<void> {
  fireEvent.change(screen.getByLabelText('Project'), { target: { value: project.id } })
  await screen.findByText('Chat files')
}

describe('ProjectPickerDialog files policy', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    vi.clearAllMocks()
    updateMock.mockResolvedValue(conversation(project.id) as never)
    previewMock.mockResolvedValue(preview(['doc.txt'], true, ['Docs']) as never)
  })

  it('asks how to handle files and sends the chosen strategy', async () => {
    renderDialog()

    await pickProject()
    fireEvent.click(screen.getByRole('radio', { name: /Keep a separate chat folder/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith('c1', {
        project_id: 'p1',
        chat_files: 'chat_folder',
      })
    })
  })

  it('sends a per-file mapping when sorting into folders', async () => {
    previewMock.mockResolvedValue(preview(['doc.txt'], true, ['Docs', 'Docs/2026']) as never)
    renderDialog()

    await pickProject()
    fireEvent.click(screen.getByRole('radio', { name: /Sort into folders/ }))
    fireEvent.change(screen.getByRole('combobox', { name: 'doc.txt' }), {
      target: { value: 'Docs/2026' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith('c1', {
        project_id: 'p1',
        chat_files: 'sort',
        chat_file_map: { 'doc.txt': 'Docs/2026' },
      })
    })
  })

  it('requires an explicit files choice before saving', async () => {
    renderDialog()

    await pickProject()
    const save = screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement
    expect(save.disabled).toBe(true)

    fireEvent.click(screen.getByRole('radio', { name: /Put them in the project root/ }))
    expect(save.disabled).toBe(false)
  })

  it('does not ask when the target project has no files', async () => {
    previewMock.mockResolvedValue(preview(['doc.txt'], false, []) as never)
    renderDialog()

    fireEvent.change(screen.getByLabelText('Project'), { target: { value: project.id } })
    await waitFor(() => expect(previewMock).toHaveBeenCalled())
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith('c1', { project_id: 'p1' })
    })
  })

  it('does not ask when the chat has no files to move', async () => {
    previewMock.mockResolvedValue(preview([], true, ['Docs']) as never)
    renderDialog()

    fireEvent.change(screen.getByLabelText('Project'), { target: { value: project.id } })
    await waitFor(() => expect(previewMock).toHaveBeenCalled())
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith('c1', { project_id: 'p1' })
    })
  })

  it('does not ask when the chat already belongs to a project', async () => {
    renderDialog(conversation('p0'))

    fireEvent.change(screen.getByLabelText('Project'), { target: { value: project.id } })
    await waitFor(() => expect(updateMock).not.toHaveBeenCalled())
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith('c1', { project_id: 'p1' })
    })
    expect(previewMock).not.toHaveBeenCalled()
  })

  it('blocks saving when the file check fails', async () => {
    previewMock.mockRejectedValue(new Error('boom'))
    renderDialog()

    fireEvent.change(screen.getByLabelText('Project'), { target: { value: project.id } })
    await waitFor(() => expect(previewMock).toHaveBeenCalled())

    const save = screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement
    await waitFor(() => expect(save.disabled).toBe(true))
    expect(screen.getByRole('alert')).toBeTruthy()
  })
})
