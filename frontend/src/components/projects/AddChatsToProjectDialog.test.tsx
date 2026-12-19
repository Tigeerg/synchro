// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { conversationsApi } from '../../api/endpoints'
import type { Conversation, MovePreview, Project } from '../../api/types'
import i18n from '../../i18n'
import { AddChatsToProjectDialog } from './AddChatsToProjectDialog'

vi.mock('../../api/endpoints', () => ({
  conversationsApi: { list: vi.fn(), update: vi.fn(), movePreview: vi.fn() },
}))

const listMock = vi.mocked(conversationsApi.list)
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

function conversation(id: string, title: string): Conversation {
  return {
    id,
    title,
    mode: 'standard',
    model: 'test-model',
    system_prompt: null,
    summary: null,
    pinned: false,
    archived: false,
    tags: [],
    message_count: 0,
    project_id: null,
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

function renderDialog() {
  const onAdded = vi.fn()
  const onClose = vi.fn()
  render(
    <AddChatsToProjectDialog
      open
      project={project}
      onClose={onClose}
      onAdded={onAdded}
    />,
  )
  return { onAdded, onClose }
}

async function selectChat(index: number): Promise<void> {
  const checkboxes = await screen.findAllByRole('checkbox')
  fireEvent.click(checkboxes[index])
}

async function clickSubmit(name: RegExp): Promise<void> {
  const button = screen.getByRole('button', { name })
  await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(false))
  fireEvent.click(button)
}

describe('AddChatsToProjectDialog files policy', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    vi.clearAllMocks()
    listMock.mockResolvedValue({
      items: [conversation('c1', 'Doc chat'), conversation('c2', 'Empty chat')],
      total: 2,
    } as never)
    updateMock.mockResolvedValue(conversation('c1', 'Doc chat') as never)
    previewMock.mockImplementation((id: string) =>
      Promise.resolve(
        (id === 'c1' ? preview(['doc.txt'], true, ['Docs']) : preview([], true, ['Docs'])) as never,
      ),
    )
  })

  it('sends the chosen strategy only for chats that have files', async () => {
    renderDialog()

    await selectChat(0)
    await selectChat(1)
    await screen.findByText('Chat files')
    fireEvent.click(screen.getByRole('radio', { name: /Put them in the project root/ }))
    await clickSubmit(/Add \(2\)/)

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith('c1', {
        project_id: 'p1',
        chat_files: 'root',
      })
      expect(updateMock).toHaveBeenCalledWith('c2', { project_id: 'p1' })
    })
  })

  it('sorts a single conflicting chat into a folder', async () => {
    renderDialog()

    await selectChat(0)
    await screen.findByText('Chat files')
    fireEvent.click(screen.getByRole('radio', { name: /Sort into folders/ }))
    fireEvent.change(screen.getByRole('combobox', { name: 'doc.txt' }), {
      target: { value: 'Docs' },
    })
    await clickSubmit(/Add \(1\)/)

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith('c1', {
        project_id: 'p1',
        chat_files: 'sort',
        chat_file_map: { 'doc.txt': 'Docs' },
      })
    })
  })

  it('disables per-file sorting when several chats are selected', async () => {
    previewMock.mockImplementation((id: string) =>
      Promise.resolve(
        (id === 'c1' ? preview(['doc.txt'], true, ['Docs']) : preview(['other.txt'], true, ['Docs'])) as never,
      ),
    )
    renderDialog()

    await selectChat(0)
    await selectChat(1)
    await screen.findByText('Chat files')

    await waitFor(() =>
      expect(
        (screen.getByRole('radio', { name: /Sort into folders/ }) as HTMLInputElement).disabled,
      ).toBe(true),
    )
    expect(screen.getByText(/Sorting per file is available/)).toBeTruthy()
  })

  it('does not ask when the project has no files', async () => {
    previewMock.mockResolvedValue(preview(['doc.txt'], false, []) as never)
    renderDialog()

    await selectChat(0)
    await waitFor(() => expect(previewMock).toHaveBeenCalledWith('c1', 'p1', expect.anything()))
    expect(screen.queryByText('Chat files')).toBeNull()
    await clickSubmit(/Add \(1\)/)

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith('c1', { project_id: 'p1' })
    })
  })

  it('blocks submitting when a chat preview fails', async () => {
    previewMock.mockRejectedValue(new Error('boom'))
    renderDialog()

    await selectChat(0)
    await waitFor(() => expect(previewMock).toHaveBeenCalled())

    const button = screen.getByRole('button', { name: /Add \(1\)/ }) as HTMLButtonElement
    await waitFor(() => expect(button.disabled).toBe(true))
    expect(screen.getByText(/Could not check the project files/)).toBeTruthy()
  })
})
