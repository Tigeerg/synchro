// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { DefaultImageModelSection } from './DefaultImageModelSection'

const updateProfileMock = vi.fn()
const listMock = vi.fn()

vi.mock('../../auth/AuthContext', () => ({
  useAuth: () => ({
    user: {
      id: 'u1',
      display_name: 'Owner',
      email: 'o@synchro.local',
      locale: null,
      is_owner: true,
      default_provider_profile_id: null,
      default_image_model: null,
      model_preferences: {},
    } as never,
    updateProfile: (...args: unknown[]) => updateProfileMock(...args),
  }),
}))

vi.mock('../../api/endpoints', () => ({
  imageModelsApi: {
    list: (...args: unknown[]) => listMock(...args),
  },
}))

const catalog = {
  items: [
    { id: 'flux', name: 'FLUX.1', price_rub: 4 },
    { id: 'dalle', name: 'DALL·E 3', price_rub: null },
    { id: 'sdxl', name: 'SDXL', price_rub: 1.5 },
  ],
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  updateProfileMock.mockReset()
  updateProfileMock.mockResolvedValue(undefined)
  listMock.mockReset()
  listMock.mockResolvedValue(catalog)
})

describe('DefaultImageModelSection', () => {
  it('loads the catalog for the default provider and renders global plus priced options', async () => {
    render(<DefaultImageModelSection />)
    expect(listMock).toHaveBeenCalledWith(null)
    const select = (await screen.findByRole('combobox', {
      name: i18n.t('settings.defaultImageModelTitle'),
    })) as HTMLSelectElement
    expect(select.value).toBe('')
    const optionValues = Array.from(select.options).map((option) => option.value)
    expect(optionValues).toEqual(['', 'sdxl', 'flux', 'dalle'])
    // Priced options show name · price, unpriced one shows only the name.
    const optionTexts = Array.from(select.options).map((option) => option.textContent)
    expect(optionTexts[0]).toBe(i18n.t('settings.defaultImageModelGlobal'))
    expect(optionTexts).toContain('SDXL · 1,50 ₽/img')
    expect(optionTexts).toContain('FLUX.1 · 4,00 ₽/img')
    expect(optionTexts).toContain('DALL·E 3')
  })

  it('saves a chosen image model through updateProfile', async () => {
    render(<DefaultImageModelSection />)
    await screen.findByRole('combobox', {
      name: i18n.t('settings.defaultImageModelTitle'),
    })
    fireEvent.change(
      screen.getByRole('combobox', { name: i18n.t('settings.defaultImageModelTitle') }),
      { target: { value: 'flux' } },
    )
    await waitFor(() =>
      expect(updateProfileMock).toHaveBeenCalledWith({ default_image_model: 'flux' }),
    )
    await waitFor(() =>
      expect(screen.getByRole('status').textContent).toBe(i18n.t('settings.defaultImageModelSaved')),
    )
  })

  it('saves null when the global default is picked', async () => {
    render(<DefaultImageModelSection />)
    await screen.findByRole('combobox', {
      name: i18n.t('settings.defaultImageModelTitle'),
    })
    fireEvent.change(
      screen.getByRole('combobox', { name: i18n.t('settings.defaultImageModelTitle') }),
      { target: { value: '' } },
    )
    await waitFor(() =>
      expect(updateProfileMock).toHaveBeenCalledWith({ default_image_model: null }),
    )
  })

  it('shows an error when saving fails', async () => {
    updateProfileMock.mockRejectedValue(new Error('boom'))
    render(<DefaultImageModelSection />)
    await screen.findByRole('combobox', {
      name: i18n.t('settings.defaultImageModelTitle'),
    })
    fireEvent.change(
      screen.getByRole('combobox', { name: i18n.t('settings.defaultImageModelTitle') }),
      { target: { value: 'sdxl' } },
    )
    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toBe(i18n.t('settings.defaultImageModelError')),
    )
  })

  it('shows a retry when the catalog fails to load', async () => {
    listMock.mockRejectedValue(new Error('network'))
    render(<DefaultImageModelSection />)
    const retry = await screen.findByRole('button', {
      name: i18n.t('chat.imageModelRetry'),
    })
    listMock.mockResolvedValue(catalog)
    fireEvent.click(retry)
    await waitFor(() =>
      expect(
        (screen.getByRole('combobox', {
          name: i18n.t('settings.defaultImageModelTitle'),
        }) as HTMLSelectElement).disabled,
      ).toBe(false),
    )
  })
})
