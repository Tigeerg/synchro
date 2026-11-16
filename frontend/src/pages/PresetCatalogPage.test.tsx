// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeAll, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { PresetCatalogPage } from './PresetCatalogPage'

const startPresetChat = vi.fn()
const refreshCatalog = vi.fn()

vi.mock('../components/userPresets/UserPresetManagerModal', () => ({
  UserPresetManagerModal: () => null,
}))

vi.mock('../workspace/WorkspaceContext', () => ({
  useWorkspace: () => ({
    presets: [
      {
        key: 'accounting',
        name: 'Accounting',
        description: 'Bills, acts, reports.',
        default_agent_keys: ['curator', 'accountant'],
        sample_tasks: ['Reconcile invoices', 'VAT calculation'],
      },
    ],
    agents: [
      { key: 'curator', name: 'Curator' },
      { key: 'accountant', name: 'Accountant' },
    ],
    catalogLoading: false,
    catalogError: null,
    refreshCatalog,
    startPresetChat,
    creatingPresetKey: null,
    presetChatError: null,
  }),
}))

beforeAll(async () => {
  await i18n.changeLanguage('en')
})

describe('PresetCatalogPage', () => {
  it('shows role bundles with tasks and opens a chat by preset', () => {
    render(
      <MemoryRouter>
        <PresetCatalogPage />
      </MemoryRouter>,
    )

    expect(screen.getByRole('heading', { name: 'Preset roles' })).toBeTruthy()
    expect(screen.getByText('Accounting')).toBeTruthy()
    expect(screen.getByText('Curator')).toBeTruthy()
    expect(screen.getByText('Accountant')).toBeTruthy()
    expect(screen.getByText('Reconcile invoices')).toBeTruthy()
    expect(screen.getByText('VAT calculation')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /Open chat/ }))
    expect(startPresetChat).toHaveBeenCalledWith('accounting')
  })
})
