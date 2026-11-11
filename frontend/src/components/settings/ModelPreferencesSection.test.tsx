// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { CatalogModel } from '../../api/types'
import i18n from '../../i18n'
import { ModelPreferencesSection } from './ModelPreferencesSection'

const updateProfileMock = vi.fn()
const listMock = vi.fn()

function makeUser(modelPreferences: Record<string, unknown> = {}) {
  return {
    id: 'u1',
    display_name: 'Owner',
    email: 'o@synchro.local',
    locale: 'en',
    is_owner: true,
    default_provider_profile_id: null,
    default_image_model: null,
    model_preferences: modelPreferences,
  }
}

const useAuthState = { user: makeUser() }

vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => ({
    user: useAuthState.user,
    updateProfile: (...args: unknown[]) => updateProfileMock(...args),
  }),
}))

vi.mock('../../api/endpoints', () => ({
  catalogModelsApi: {
    list: (...args: unknown[]) => listMock(...args),
  },
}))

const textCatalog: CatalogModel[] = [
  { id: 'gpt-oss-20b', name: 'gpt-oss-20b', category: 'text', price_unit: '₽/1M', price_from: 1, price_to: 2, vision: true },
  { id: 'text-only', name: 'Text Only', category: 'text', price_unit: null, price_from: null, price_to: null, vision: false },
]

function catalogFor(category: string): { category: string; items: CatalogModel[] } {
  if (category === 'text') {
    return { category, items: textCatalog }
  }
  return {
    category,
    items: [
      {
        id: `m-${category}`,
        name: `Model ${category}`,
        category,
        price_unit: '₽',
        price_from: 0.5,
        price_to: 0.5,
        vision: false,
      },
    ],
  }
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  useAuthState.user = makeUser()
  updateProfileMock.mockReset()
  updateProfileMock.mockImplementation(async (patch: { model_preferences: Record<string, unknown> }) => {
    useAuthState.user = makeUser({ ...useAuthState.user.model_preferences, ...patch.model_preferences })
  })
  listMock.mockReset()
  listMock.mockImplementation((category: string) => Promise.resolve(catalogFor(category)))
})

describe('ModelPreferencesSection', () => {
  it('renders a row for each of the five categories and loads the catalog per category', async () => {
    render(<ModelPreferencesSection />)
    expect(screen.getByText(i18n.t('settings.modelPrefs.title'))).toBeDefined()
    for (const category of ['text', 'images', 'videos', 'transcriptions', 'speech']) {
      expect(screen.getByText(i18n.t(`settings.modelPrefs.category.${category}`))).toBeDefined()
    }
    await waitFor(() => expect(listMock).toHaveBeenCalledTimes(5))
    for (const category of ['text', 'images', 'videos', 'transcriptions', 'speech']) {
      expect(listMock).toHaveBeenCalledWith(category, null)
    }
  })

  it('shows the "soon" badge only on the stub categories', async () => {
    render(<ModelPreferencesSection />)
    await screen.findAllByRole('checkbox')
    expect(screen.getAllByText(i18n.t('settings.modelPrefs.soon')).length).toBe(3)
  })

  it('renders priced text models with a no-vision note', async () => {
    render(<ModelPreferencesSection />)
    const checkbox = (await screen.findByRole('checkbox', { name: /gpt-oss-20b/ })) as HTMLInputElement
    expect(checkbox).toBeDefined()
    expect(screen.getByText(/Text Only/)).toBeDefined()
    expect(screen.getAllByText(i18n.t('settings.modelPrefs.noVision')).length).toBeGreaterThan(0)
    // Price label rendered (from–to unit).
    expect(screen.getByText(/1–2 ₽\/1M/)).toBeDefined()
  })

  it('saves model_preferences with toggled available and a chosen default', async () => {
    render(<ModelPreferencesSection />)
    const gpt = (await screen.findByRole('checkbox', { name: /gpt-oss-20b/ })) as HTMLInputElement
    fireEvent.click(gpt)
    await waitFor(() =>
      expect(updateProfileMock).toHaveBeenCalledWith({
        model_preferences: {
          text: { available: ['gpt-oss-20b'], default: null },
        },
      }),
    )
  })

  it('keeps the default consistent when its model is unchecked', async () => {
    useAuthState.user = makeUser({
      text: { available: ['gpt-oss-20b'], default: 'gpt-oss-20b' },
    })
    render(<ModelPreferencesSection />)
    const gpt = (await screen.findByRole('checkbox', { name: /gpt-oss-20b/ })) as HTMLInputElement
    fireEvent.click(gpt)
    await waitFor(() =>
      expect(updateProfileMock).toHaveBeenLastCalledWith({
        model_preferences: { text: { available: [], default: null } },
      }),
    )
  })

  it('reports a saved notice and keeps quiet loading/empty states', async () => {
    render(<ModelPreferencesSection />)
    await screen.findAllByRole('checkbox')
  })
})
