// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { attachmentsApi, conversationsApi, workspaceApi } from '../../api/endpoints'
import type { AttachmentRead, Conversation, Project } from '../../api/types'
import i18n from '../../i18n'
import { AddChatsToProjectDialog } from './AddChatsToProjectDialog'

vi.mock('../../api/endpoints', () => ({
  conversationsApi: { list: vi.fn(), update: vi.fn() },
  workspaceApi: { list: vi.fn() },
  attachmentsApi: { list: vi.fn() },
}))

const listMock = vi.mocked(conversationsApi.list)
const updateMock = vi.mocked(conversationsApi.update)
const workspaceListMock = vi.mocked(workspaceApi.list)
const attachmentsListMock = vi.mocked(attachmentsApi.list)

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
    created_at: '',
    updated_at: '',
  }
}

function attachment(path: string, name: string): AttachmentRead {
  return {
    id: `a-${name}`,
    file_id: `f-${name}`,
    name,
    path,
    mime: 'text/plain',
    size_bytes: 4,
    extract_status: 'none',
    created_at: '',
  }
}

function workspace(total: number, folders: string[]) {
  return {
    items: [],
    total,
    used_bytes: 0,
    limits: { max_file_bytes: 1, max_project_bytes: 1, max_files: 1 },
    folders,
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
    attachmentsListMock.mockImplementation((id: string) =>
      Promise.resolve({
        items: id === 'c1' ? [attachment('doc.txt', 'doc.txt')] : [],
      } as never),
    )
  })

  it('sends the chosen strategy only for chats that have files', async () => {
    workspaceListMock.mockResolvedValue(workspace(1, ['Docs']) as never)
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
    workspaceListMock.mockResolvedValue(workspace(1, ['Docs']) as never)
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
    workspaceListMock.mockResolvedValue(workspace(1, ['Docs']) as never)
    attachmentsListMock.mockImplementation((id: string) =>
      Promise.resolve({
        items:
          id === 'c1' || id === 'c2' ? [attachment(`${id}.txt`, `${id}.txt`)] : [],
      } as never),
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
    workspaceListMock.mockResolvedValue(workspace(0, []) as never)
    renderDialog()

    await selectChat(0)
    await waitFor(() => expect(attachmentsListMock).toHaveBeenCalledWith('c1', expect.anything()))
    expect(screen.queryByText('Chat files')).toBeNull()
    await clickSubmit(/Add \(1\)/)

    await waitFor(() => {
      expect(updateMock).toHaveBeenCalledWith('c1', { project_id: 'p1' })
    })
  })
})
