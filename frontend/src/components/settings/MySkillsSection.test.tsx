// @vitest-environment jsdom
import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { UserSkill } from '../../api/types'
import { MySkillsSection } from './MySkillsSection'

const listMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  userSkillsApi: {
    list: (...args: unknown[]) => listMock(...args),
  },
}))

// MySkillsSection reads the role/tool catalog from the workspace; the refresh
// logic under test does not depend on those, so empty arrays are enough.
vi.mock('../../workspace/WorkspaceContext', () => ({
  useWorkspace: () => ({ agents: [], skills: [], userRoles: [] }),
}))

// jsdom exposes `visibilityState` as a readonly getter; expose it behind a
// mutable variable so tests can toggle hidden/visible and dispatch the event.
let visibilityState: DocumentVisibilityState = 'visible'

function setVisibility(next: DocumentVisibilityState): void {
  visibilityState = next
  fireEvent(document, new Event('visibilitychange'))
}

function skill(overrides: Partial<UserSkill> = {}): UserSkill {
  return {
    id: 'us1',
    key: 'my-skill',
    name: 'My skill',
    description: 'A test skill',
    role_key: null,
    user_role_key: null,
    tool_allowlist: ['web_search'],
    enabled: true,
    created_at: '2026-11-14T00:00:00Z',
    ...overrides,
  }
}

function renderSection(): ReturnType<typeof render> {
  return render(<MySkillsSection />)
}

/** Flush the pending effect+microtask queue on the first render. */
async function flushMount(): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0)
  })
}

describe('MySkillsSection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    visibilityState = 'visible'
    listMock.mockReset()
    vi.useFakeTimers()
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => visibilityState,
    })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('loads skills on mount and shows them', async () => {
    listMock.mockResolvedValue([skill({ name: 'Alpha' })])
    renderSection()
    await flushMount()
    expect(listMock).toHaveBeenCalledTimes(1)
    expect(screen.getByText('Alpha')).toBeTruthy()
  })

  it('refreshes on the 5 s interval tick while the tab is visible', async () => {
    listMock.mockResolvedValue([skill({ name: 'Alpha' })])
    renderSection()
    await flushMount()
    expect(listMock).toHaveBeenCalledTimes(1)

    listMock.mockResolvedValue([skill({ name: 'Beta' })])
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(listMock).toHaveBeenCalledTimes(2)
    expect(screen.getByText('Beta')).toBeTruthy()
  })

  it('does not refresh on the interval when the document is hidden', async () => {
    visibilityState = 'hidden'
    listMock.mockResolvedValue([skill({ name: 'Alpha' })])
    renderSection()
    await flushMount()
    expect(listMock).toHaveBeenCalledTimes(1)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000)
    })
    // The tab stayed hidden, so no interval-triggered refetch happened.
    expect(listMock).toHaveBeenCalledTimes(1)
  })

  it('refreshes on visibilitychange back to a visible tab', async () => {
    visibilityState = 'hidden'
    listMock.mockResolvedValue([skill({ name: 'Alpha' })])
    renderSection()
    await flushMount()
    expect(listMock).toHaveBeenCalledTimes(1)

    listMock.mockResolvedValue([skill({ name: 'Gamma' })])
    await act(async () => {
      setVisibility('visible')
    })
    expect(listMock).toHaveBeenCalledTimes(2)
    expect(screen.getByText('Gamma')).toBeTruthy()
  })

  it('keeps a manual refresh button that re-fetches the list', async () => {
    listMock.mockResolvedValue([skill({ name: 'Alpha' })])
    renderSection()
    await flushMount()
    expect(listMock).toHaveBeenCalledTimes(1)

    listMock.mockResolvedValue([skill({ name: 'Delta' })])
    fireEvent.click(screen.getByRole('button', { name: 'Refresh list' }))
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(listMock).toHaveBeenCalledTimes(2)
    expect(screen.getByText('Delta')).toBeTruthy()
  })
})