// @vitest-environment jsdom
import { fireEvent, render, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { Agent, Preset, ProjectDetail } from '../../api/types'
import { PROJECT_COLORS } from '../../lib/constants'
import { ProjectFormDialog } from './ProjectFormDialog'

const createMock = vi.fn()
const updateMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  projectsApi: {
    create: (...args: unknown[]) => createMock(...args),
    update: (...args: unknown[]) => updateMock(...args),
  },
}))

const preset: Preset = {
  key: 'personal_assistant',
  name: 'Assistant',
  description: 'Plans and reminders',
  default_agent_keys: ['curator'],
}

const agents: Agent[] = [
  { key: 'curator', name: 'Curator', description: '', model_tier: 'reasoning', skills: [] },
]

const cursor = PROJECT_COLORS[0] as { value: string; nameKey: string }

function savedProject(color: string | null): ProjectDetail {
  return {
    id: 'p1',
    name: 'Finance',
    description: null,
    color,
    mode: 'files',
    preset_key: 'personal_assistant',
    default_agent_key: 'curator',
    agent_keys: ['curator'],
    provider_profile_id: null,
    agent_models: {},
    conversation_count: 0,
    created_at: '',
    updated_at: '',
    preset,
    agents,
    provider: null,
  }
}

function renderForm(project: ProjectDetail | null = null, onDelete?: () => Promise<void>): ReturnType<typeof render> {
  const props = {
    open: true,
    presets: [preset],
    agents,
    providerProfiles: [],
    models: [],
    project,
    onDelete,
    onClose: vi.fn(),
    onSaved: vi.fn(),
  }
  return render(<ProjectFormDialog {...props} />)
}

describe('ProjectFormDialog color selection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    createMock.mockReset()
    updateMock.mockReset()
    createMock.mockResolvedValue(savedProject(cursor.value))
    updateMock.mockResolvedValue(savedProject(cursor.value))
  })

  it('builds the create payload with the chosen project color', async () => {
    const view = renderForm()
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Finance' },
    })
    fireEvent.click(view.getByRole('button', { name: i18n.t(cursor.nameKey) }))
    fireEvent.click(view.getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1))
    expect(createMock).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'Finance', color: cursor.value }),
    )
  })

  it('does not expose or send the retired project mode', async () => {
    const view = renderForm()
    expect(view.queryByLabelText('Project mode')).toBeNull()

    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Finance' },
    })
    fireEvent.click(view.getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1))
    expect(createMock.mock.calls[0][0]).not.toHaveProperty('mode')
  })

  it('builds the create payload with color null when “No color” is selected', async () => {
    const view = renderForm()
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Finance' },
    })
    fireEvent.click(view.getByRole('button', { name: /No color/i }))
    fireEvent.click(view.getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1))
    expect(createMock).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'Finance', color: null }),
    )
  })

  it('keeps the stored color on edit and prefills the edit payload', async () => {
    const editProject = savedProject('#fbbf24')
    const view = renderForm(editProject)
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Edited' },
    })
    fireEvent.click(view.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1))
    expect(updateMock).toHaveBeenCalledWith(
      'p1',
      expect.objectContaining({ name: 'Edited', color: '#fbbf24' }),
    )
  })

  it('builds the create payload with the project goal', async () => {
    const view = renderForm()
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Finance' },
    })
    fireEvent.change(view.getByLabelText('Project goal'), {
      target: { value: 'Ship a beta by spring.' },
    })
    fireEvent.click(view.getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1))
    expect(createMock).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'Finance', goal: 'Ship a beta by spring.' }),
    )
  })

  it('stores null when the goal field is left empty', async () => {
    const view = renderForm()
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Finance' },
    })
    fireEvent.click(view.getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1))
    expect(createMock).toHaveBeenCalledWith(expect.objectContaining({ goal: null }))
  })

  it('prefills the goal field and sends it on edit', async () => {
    const editProject = { ...savedProject('#fbbf24'), goal: 'Launch the beta.' }
    const view = renderForm(editProject)
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Edited' },
    })
    fireEvent.click(view.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1))
    expect(updateMock).toHaveBeenCalledWith(
      'p1',
      expect.objectContaining({ goal: 'Launch the beta.' }),
    )
  })

  it('builds the create payload with the typed project rules', async () => {    const view = renderForm()
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Finance' },
    })
    fireEvent.change(view.getByLabelText('Project rules'), {
      target: { value: 'Always answer in Russian.' },
    })
    fireEvent.click(view.getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1))
    expect(createMock).toHaveBeenCalledWith(
      expect.objectContaining({ instructions: 'Always answer in Russian.' }),
    )
  })

  it('stores null when the rules field is left empty', async () => {
    const view = renderForm()
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Finance' },
    })
    fireEvent.click(view.getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1))
    expect(createMock).toHaveBeenCalledWith(expect.objectContaining({ instructions: null }))
  })

  it('prefills the rules field and sends it on edit', async () => {
    const editProject = { ...savedProject('#fbbf24'), instructions: 'Keep answers short.' }
    const view = renderForm(editProject)
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Edited' },
    })
    fireEvent.click(view.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1))
    expect(updateMock).toHaveBeenCalledWith(
      'p1',
      expect.objectContaining({ instructions: 'Keep answers short.' }),
    )
  })

  it('creates a project without a preset and sends preset_key null', async () => {
    const view = renderForm()
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Finance' },
    })
    fireEvent.click(view.getByRole('button', { name: 'Create project' }))

    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1))
    expect(createMock).toHaveBeenCalledWith(expect.objectContaining({ preset_key: null }))
  })

  it('deletes only after an explicit second confirmation', async () => {
    const onDelete = vi.fn().mockResolvedValue(undefined)
    const view = renderForm(savedProject('#fbbf24'), onDelete)

    // Nothing happens on the first click: the user still sees the warning.
    fireEvent.click(view.getByRole('button', { name: 'Delete project' }))
    expect(onDelete).not.toHaveBeenCalled()

    // The inline confirmation replaces the first button, so there is exactly one.
    fireEvent.click(view.getByRole('button', { name: 'Delete project' }))

    await waitFor(() => expect(onDelete).toHaveBeenCalledTimes(1))
  })

  it('keeps the project when the deletion confirmation is cancelled', async () => {
    const onDelete = vi.fn().mockResolvedValue(undefined)
    const view = renderForm(savedProject('#fbbf24'), onDelete)

    fireEvent.click(view.getByRole('button', { name: 'Delete project' }))
    fireEvent.click(view.getByRole('button', { name: 'Keep project' }))

    expect(onDelete).not.toHaveBeenCalled()
  })

  it('does not offer deletion when creating a project', () => {
    const view = renderForm(null, vi.fn())
    expect(view.queryByRole('button', { name: 'Delete project' })).toBeNull()
  })
})

describe('ProjectFormDialog duplicate submit guard', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    createMock.mockReset()
  })

  it('sends only one create request while the first one is still pending', async () => {
    let resolveCreate: ((project: ProjectDetail) => void) | undefined
    createMock.mockImplementation(
      () =>
        new Promise<ProjectDetail>((resolve) => {
          resolveCreate = resolve
        }),
    )
    const view = renderForm()
    fireEvent.change(view.getByPlaceholderText(/For example/), {
      target: { value: 'Finance' },
    })
    const form = view.baseElement.querySelector('form')
    expect(form).not.toBeNull()
    fireEvent.submit(form as HTMLFormElement)
    fireEvent.submit(form as HTMLFormElement)
    expect(createMock).toHaveBeenCalledTimes(1)
    resolveCreate?.(savedProject(null))
    await waitFor(() => expect(createMock).toHaveBeenCalledTimes(1))
  })
})
