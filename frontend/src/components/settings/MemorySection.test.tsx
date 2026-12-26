// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import type { MemoryItem } from '../../api/types'
import { MemorySection } from './MemorySection'

const listMock = vi.fn()
const createMock = vi.fn()
const removeMock = vi.fn()

vi.mock('../../api/endpoints', () => ({
  memoriesApi: {
    list: (...args: unknown[]) => listMock(...args),
    create: (...args: unknown[]) => createMock(...args),
    remove: (...args: unknown[]) => removeMock(...args),
  },
}))

vi.mock('../ui/ConfirmDialog', () => ({
  ConfirmDialog: ({
    open,
    onConfirm,
    confirmLabel,
  }: {
    open: boolean
    onConfirm: () => void
    confirmLabel?: string
  }) =>
    open ? (
      <button type="button" onClick={onConfirm}>
        {confirmLabel ?? 'Delete'}
      </button>
    ) : null,
}))

function memory(overrides: Partial<MemoryItem> = {}): MemoryItem {
  return {
    id: 'm1',
    content: 'Пользователь предпочитает краткие ответы',
    kind: 'preference',
    project_id: null,
    source: 'manual',
    created_at: '2026-12-27T00:00:00Z',
    updated_at: '2026-12-27T00:00:00Z',
    ...overrides,
  }
}

describe('MemorySection', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    listMock.mockReset()
    createMock.mockReset()
    removeMock.mockReset()
  })

  it('renders saved memories with kind and source badges', async () => {
    listMock.mockResolvedValue({
      items: [
        memory(),
        memory({ id: 'm2', content: 'Auto fact', source: 'auto', project_id: 'p1' }),
      ],
    })
    render(<MemorySection />)
    await screen.findByText('Пользователь предпочитает краткие ответы')
    expect(screen.getByText('Auto fact')).toBeTruthy()
    expect(screen.getAllByText('Preference').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText('Manual')).toBeTruthy()
    expect(screen.getByText('Project')).toBeTruthy()
    expect(listMock).toHaveBeenCalledWith(expect.anything())
  })

  it('adds a memory and prepends it to the list', async () => {
    listMock.mockResolvedValue({ items: [] })
    createMock.mockResolvedValue(
      memory({ id: 'm3', content: 'Uses Python', kind: 'fact' }),
    )
    render(<MemorySection />)
    await screen.findByText('No memories yet.')
    fireEvent.change(screen.getByLabelText('What to remember'), {
      target: { value: 'Uses Python' },
    })
    fireEvent.change(screen.getByLabelText('Type'), { target: { value: 'fact' } })
    fireEvent.click(screen.getByRole('button', { name: 'Remember' }))
    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith({ content: 'Uses Python', kind: 'fact' }),
    )
    await screen.findByText('Uses Python')
    expect((screen.getByLabelText('What to remember') as HTMLInputElement).value).toBe('')
  })

  it('validates empty input and removes after confirmation', async () => {
    listMock.mockResolvedValue({ items: [memory()] })
    removeMock.mockResolvedValue(undefined)
    render(<MemorySection />)
    await screen.findByText('Пользователь предпочитает краткие ответы')
    fireEvent.submit(screen.getByLabelText('What to remember').closest('form')!)
    await screen.findByText('Write what to remember.')
    expect(createMock).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: /Remove memory/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }))
    await waitFor(() => expect(removeMock).toHaveBeenCalledWith('m1'))
    await screen.findByText('No memories yet.')
  })
})
