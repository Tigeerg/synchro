// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import { VoiceSettingsSection } from './VoiceSettingsSection'

const mocks = vi.hoisted(() => ({
  usage: vi.fn(),
}))

vi.mock('../../hooks/useSpeechSynthesis', () => ({
  useSpeechSynthesis: () => ({
    supported: true,
    speaking: false,
    voices: [],
    activeVoiceName: null,
    speak: vi.fn(),
    stop: vi.fn(),
    engine: 'browser',
    serverVoices: [],
    serverVoicesLoading: false,
    noticeKey: null,
    clearNotice: vi.fn(),
    reloadServerVoices: vi.fn(),
  }),
}))

vi.mock('../../i18n/useAppLanguage', () => ({
  useAppLanguage: () => ({
    language: 'en',
    setLanguage: vi.fn(),
    supportedLanguages: ['ru', 'en'],
  }),
}))

vi.mock('../../api/endpoints', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/endpoints')>()
  return {
    ...actual,
    speechApi: {
      ...actual.speechApi,
      usage: mocks.usage,
    },
  }
})

beforeEach(async () => {
  window.localStorage.clear()
  mocks.usage.mockReset()
  mocks.usage.mockResolvedValue({
    month_characters: 0,
    month_cost_rub: 0,
    characters: 0,
    cost_rub: 0,
  } as never)
  await i18n.changeLanguage('en')
})

describe('VoiceSettingsSection', () => {
  it('shows the pitch slider for the browser engine alongside speed', () => {
    render(<VoiceSettingsSection />)
    expect(screen.getByText(i18n.t('settings.voicePitch')).textContent).toBe(
      i18n.t('settings.voicePitch'),
    )
    expect(screen.getByText(i18n.t('settings.voiceRate')).textContent).toBe(
      i18n.t('settings.voiceRate'),
    )
  })

  it('hides pitch and shows a hint for the server engine, keeping speed', () => {
    render(<VoiceSettingsSection />)
    fireEvent.change(
      screen.getByRole('combobox', { name: i18n.t('settings.voiceEngine') }),
      { target: { value: 'server' } },
    )
    expect(screen.queryByText(i18n.t('settings.voicePitch'))).toBeNull()
    expect(screen.getByText(i18n.t('settings.voicePitchServerHint'))).toBeTruthy()
    // Speed stays active for the server engine.
    expect(screen.getByText(i18n.t('settings.voiceRate'))).toBeTruthy()
  })
})
