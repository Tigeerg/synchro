// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { ProjectHookSpec, ProjectHooksResponse } from '../../api/types'
import { ProjectHooksSection } from './ProjectHooksSection'

const hooksMock = vi.fn()
const setHooksMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  projectsApi: {
    hooks: (...args: unknown[]) => hooksMock(...args),
    setHooks: (...args: unknown[]) => setHooksMock(...args),
  },
}))

function response(hooks: ProjectHookSpec[], error: string | null = null): ProjectHooksResponse {
  return { hooks, error }
}

function renderSection(): ReturnType<typeof render> {
  return render(<ProjectHooksSection projectId="p1" />)
}

describe('ProjectHooksSection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    hooksMock.mockReset()
    setHooksMock.mockReset()
  })

  it('loads and renders existing hooks', async () => {
    hooksMock.mockResolvedValue(
      response([
        {
          name: 'tests-before-commit',
          event: 'pre_tool',
          matcher: ['git_commit'],
          command: ['pytest', '-q'],
          timeout_seconds: 15,
          on_failure: 'block',
        },
      ]),
    )
    renderSection()
    const name = (await screen.findByLabelText('Name (optional)')) as HTMLInputElement
    expect(name.value).toBe('tests-before-commit')
    expect((screen.getByLabelText('Tools (key or pattern)') as HTMLInputElement).value).toBe(
      'git_commit',
    )
    expect((screen.getByLabelText('Command') as HTMLInputElement).value).toBe('pytest -q')
    expect((screen.getByLabelText('Event') as HTMLSelectElement).value).toBe('pre_tool')
    expect(hooksMock).toHaveBeenCalledWith('p1', expect.anything())
  })

  it('adds a hook and saves the parsed payload', async () => {
    hooksMock.mockResolvedValue(response([]))
    setHooksMock.mockResolvedValue(
      response([
        {
          name: 'tests-before-commit',
          event: 'pre_tool',
          matcher: 'git_commit',
          command: ['pytest', '-q'],
          timeout_seconds: 15,
          on_failure: 'block',
        },
      ]),
    )
    renderSection()
    await screen.findByText(/No hooks yet/)
    fireEvent.click(screen.getByRole('button', { name: 'Add hook' }))
    fireEvent.change(screen.getByLabelText('Name (optional)'), {
      target: { value: 'tests-before-commit' },
    })
    fireEvent.change(screen.getByLabelText('Tools (key or pattern)'), {
      target: { value: 'git_commit' },
    })
    fireEvent.change(screen.getByLabelText('Command'), {
      target: { value: 'pytest -q' },
    })
    fireEvent.change(screen.getByLabelText('Timeout, s'), {
      target: { value: '15' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save hooks' }))

    await waitFor(() => expect(setHooksMock).toHaveBeenCalledTimes(1))
    expect(setHooksMock).toHaveBeenCalledWith('p1', {
      hooks: [
        {
          name: 'tests-before-commit',
          event: 'pre_tool',
          matcher: 'git_commit',
          command: ['pytest', '-q'],
          timeout_seconds: 15,
          on_failure: 'block',
        },
      ],
    })
    await screen.findByText('Saved')
  })

  it('validates empty commands and matchers before saving', async () => {
    hooksMock.mockResolvedValue(response([]))
    renderSection()
    await screen.findByText(/No hooks yet/)
    fireEvent.click(screen.getByRole('button', { name: 'Add hook' }))
    fireEvent.click(screen.getByRole('button', { name: 'Save hooks' }))
    await screen.findByText('Hook 1: enter a command.')
    expect(setHooksMock).not.toHaveBeenCalled()

    fireEvent.change(screen.getByLabelText('Command'), { target: { value: 'pytest -q' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save hooks' }))
    await screen.findByText('Hook 1: enter a tool key or pattern.')
    expect(setHooksMock).not.toHaveBeenCalled()
  })

  it('forces warn for post_tool hooks', async () => {
    hooksMock.mockResolvedValue(
      response([
        {
          name: 'compile',
          event: 'post_tool',
          matcher: 'edit_*',
          command: ['python', '-m', 'compileall', '-q', '.'],
        },
      ]),
    )
    renderSection()
    const failure = (await screen.findByLabelText('On failure')) as HTMLSelectElement
    expect(failure.value).toBe('warn')
    expect(failure.disabled).toBe(true)
    expect((screen.getByLabelText('Event') as HTMLSelectElement).value).toBe('post_tool')
  })

  it('shows a broken config error and a load error with retry', async () => {
    hooksMock.mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce(
      response([], 'bad JSON'),
    )
    renderSection()
    await screen.findByText('Could not load the hooks.')
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await screen.findByText(/bad JSON/)
    expect(hooksMock).toHaveBeenCalledTimes(2)
  })
})
