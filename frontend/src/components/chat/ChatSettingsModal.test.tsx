// @vitest-environment jsdom
import { fireEvent, render, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { Agent, Conversation, ImageModel, Model } from '../../api/types'
import i18n from '../../i18n'
import { pickBestVoice, readVoiceSettings } from '../../lib/voiceSettings'
import { ChatSettingsModal } from './ChatSettingsModal'

vi.mock('../../workspace/WorkspaceContext', () => ({
  useWorkspace: () => ({ projects: [] }),
}))

const useAuthMock = vi.fn()

vi.mock('../../auth/AuthContext', () => ({
  useAuth: (...args: unknown[]) => useAuthMock(...args),
}))

function defaultAuthUser() {
  return {
    id: 'u1',
    email: 'o@synchro.local',
    display_name: 'Owner',
    locale: 'en',
    is_owner: true,
    default_provider_profile_id: null,
    default_image_model: null,
    model_preferences: {},
  }
}

beforeEach(() => {
  useAuthMock.mockReturnValue({ user: defaultAuthUser() })
})

function conversation(overrides: Partial<Conversation> = {}): Conversation {
  return {
    id: 'c-1',
    title: 'Chat',
    mode: 'flow',
    model: 'gpt-oss-20b',
    system_prompt: null,
    summary: null,
    pinned: false,
    archived: false,
    tags: [],
    message_count: 2,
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
    ...overrides,
  }
}

const model: Model = {
  id: 'gpt-oss-20b',
  name: 'gpt-oss-20b',
  provider: 'mock',
}

describe('ChatSettingsModal flow mode', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('hides role, pin and archive blocks in flow mode but keeps model select and autoscroll', () => {
    const { queryByText, queryByRole, getAllByText } = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ preset_key: 'preset-1' })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        flowMode
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )

    // Role block hidden even though the conversation has a preset that would
    // normally render it.
    expect(queryByText('Conversation role')).toBeNull()
    // Pin and archive block hidden.
    expect(queryByText('Pinned and archived')).toBeNull()
    // Model picker stays visible.
    expect(getAllByText('Model').length).toBeGreaterThan(0)
    // Autoscroll switch stays visible.
    expect(queryByRole('switch', { name: i18n.t('chat.autoScrollEnabled') })).not.toBeNull()
  })

  it('shows the role and pin blocks in regular chat mode', () => {
    const { getByText, getByLabelText } = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', preset_key: 'preset-1' })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )

    expect(getByLabelText(i18n.t('chat.presetLabel'))).toBeDefined()
    expect(getByText('Pinned and archived')).toBeDefined()
  })
})

describe('ChatSettingsModal session compression', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  function renderCompress(overrides: { streaming?: boolean; flowMode?: boolean; onCompress?: () => Promise<Conversation | null> } = {}) {
    const {
      streaming = false,
      flowMode = false,
      onCompress = async () => null,
    } = overrides
    return render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard' })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={streaming}
        autoScroll
        flowMode={flowMode}
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={onCompress}
      />,
    )
  }

  it('renders the compress button for a regular chat', () => {
    const { getByRole } = renderCompress()
    expect(getByRole('button', { name: i18n.t('chat.compress') })).toBeDefined()
  })

  it('hides the compress control in flow mode', () => {
    const { queryByRole } = renderCompress({ flowMode: true })
    expect(queryByRole('button', { name: i18n.t('chat.compress') })).toBeNull()
  })

  it('disables compression while streaming', () => {
    const { getByRole } = renderCompress({ streaming: true })
    expect(
      (getByRole('button', { name: i18n.t('chat.compress') }) as HTMLButtonElement).disabled,
    ).toBe(true)
  })

  it('calls compress and reports success when the summary was produced', async () => {
    const onCompress = vi.fn(async (): Promise<Conversation | null> => ({
      ...conversation({ mode: 'standard' }),
      summary: 'Compressed context.',
    }))
    const view = renderCompress({ onCompress })
    fireEvent.click(view.getByRole('button', { name: i18n.t('chat.compress') }))
    await waitFor(() => expect(onCompress).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(view.getByText(i18n.t('chat.compressDone'))).toBeDefined())
  })

  it('reports compressEmpty when the result has no summary', async () => {
    const onCompress = vi.fn(async (): Promise<Conversation | null> => ({
      ...conversation({ mode: 'standard' }),
      summary: null,
    }))
    const view = renderCompress({ onCompress })
    fireEvent.click(view.getByRole('button', { name: i18n.t('chat.compress') }))
    await waitFor(() => expect(onCompress).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(view.getByText(i18n.t('chat.compressEmpty'))).toBeDefined())
  })

  it('reports a user-readable error when compression fails', async () => {
    const onCompress = vi.fn(async (): Promise<Conversation | null> => null)
    const view = renderCompress({ onCompress })
    fireEvent.click(view.getByRole('button', { name: i18n.t('chat.compress') }))
    await waitFor(() => expect(onCompress).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(view.getByText(i18n.t('chat.compressError'))).toBeDefined())
  })
})

describe('ChatSettingsModal flow style and voice', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
    window.localStorage.clear()
  })

  const ruVoice = { name: 'Sveta', lang: 'ru-RU', voiceURI: 'ru-1', localService: false, default: false }
  const enVoice = { name: 'English', lang: 'en-US', voiceURI: 'en-1', localService: false, default: false }

  function renderFlow(overrides: { style?: Conversation['style']; onPatch?: () => Promise<boolean> } = {}) {
    const { style, onPatch = vi.fn(async () => true) } = overrides
    return render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ style })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        flowMode
        speechEnabled
        speechSupported
        onToggleSpeech={() => {}}
        voices={[ruVoice, enVoice]}
        voiceLanguage="ru"
        onAutoScroll={() => {}}
        onPatch={onPatch}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
  }

  it('patches the conversation style when a style is chosen', async () => {
    const onPatch = vi.fn(async () => true)
    const view = renderFlow({ style: 'normal', onPatch })
    fireEvent.click(view.getByText(i18n.t('chat.styleBrief')))
    await waitFor(() => expect(onPatch).toHaveBeenCalledWith({ style: 'brief' }))
  })

  it('highlights the current style', () => {
    const view = renderFlow({ style: 'detailed' })
    expect(
      (view.getByText(i18n.t('chat.styleDetailed')).closest('button') as HTMLButtonElement)
        .getAttribute('aria-pressed'),
    ).toBe('true')
  })

  it('persists a chosen voice and applies it at synthesis', () => {
    const view = renderFlow()
    fireEvent.change(view.getByLabelText(i18n.t('flow.voiceSelect')), {
      target: { value: 'ru-1' },
    })
    expect(readVoiceSettings().voiceURI).toBe('ru-1')
    // Applied by the synthesis hook via pickBestVoice.
    expect(pickBestVoice([ruVoice, enVoice], 'ru-RU', 'ru-1')?.voiceURI).toBe('ru-1')
  })

  it('filters the voice list to the active language', () => {
    const view = renderFlow()
    const options = Array.from(
      view.getByLabelText(i18n.t('flow.voiceSelect')).querySelectorAll('option'),
    ).map((option) => option.value)
    expect(options).toContain('ru-1')
    expect(options).not.toContain('en-1')
  })
})

describe('ChatSettingsModal preset selection', () => {
  const presetA = {
    key: 'pA',
    name: 'Preset A',
    description: '',
    default_agent_keys: ['agent-1'],
  }
  const presetB = {
    key: 'pB',
    name: 'Preset B',
    description: '',
    default_agent_keys: ['agent-2'],
  }
  const presetAgents: Agent[] = [
    { key: 'agent-1', name: 'Agent 1', description: '', model_tier: 'reasoning', skills: [] },
    { key: 'agent-2', name: 'Agent 2', description: '', model_tier: 'reasoning', skills: [] },
  ]

  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('patches preset_key when a new preset is chosen', async () => {
    const onPatch = vi.fn(async () => true)
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', agent_key: null })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[presetA]}
        projectAgents={[]}
        catalogAgents={presetAgents}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={onPatch}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    fireEvent.change(view.getByLabelText(i18n.t('chat.presetLabel')), {
      target: { value: 'pA' },
    })
    await waitFor(() => expect(onPatch).toHaveBeenCalledWith({ preset_key: 'pA', agent_key: null }))
  })

  it('resets an incompatible agent_key when the preset changes', async () => {
    const onPatch = vi.fn(async () => true)
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', preset_key: 'pB', agent_key: 'agent-other' })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={presetB}
        presets={[presetB, presetA]}
        projectAgents={[]}
        catalogAgents={presetAgents}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={onPatch}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    fireEvent.change(view.getByLabelText(i18n.t('chat.presetLabel')), {
      target: { value: 'pA' },
    })
    await waitFor(() =>
      expect(onPatch).toHaveBeenCalledWith({ preset_key: 'pA', agent_key: null }),
    )
  })

  it('patches agent_key when a role within the preset is chosen', async () => {
    const onPatch = vi.fn(async () => true)
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', preset_key: 'pA', agent_key: null })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={presetA}
        presets={[presetA]}
        projectAgents={[]}
        catalogAgents={presetAgents}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={onPatch}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    fireEvent.change(view.getByLabelText(i18n.t('chat.agentLabel')), {
      target: { value: 'agent-1' },
    })
    await waitFor(() => expect(onPatch).toHaveBeenCalledWith({ agent_key: 'agent-1' }))
  })

  it('clears the preset (preset_key null) when “no preset” is selected', async () => {
    const onPatch = vi.fn(async () => true)
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', preset_key: 'pA', agent_key: 'agent-1' })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={presetA}
        presets={[presetA]}
        projectAgents={[]}
        catalogAgents={presetAgents}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={onPatch}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    fireEvent.change(view.getByLabelText(i18n.t('chat.presetLabel')), {
      target: { value: '' },
    })
    await waitFor(() => expect(onPatch).toHaveBeenCalledWith({ preset_key: null }))
  })
})

describe('ChatSettingsModal image model price display', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  const pricedImageModel: ImageModel = {
    id: 'dall-e-3',
    name: 'DALL·E 3',
    price_rub: 0.4,
  }
  const unpricedImageModel: ImageModel = {
    id: 'dall-e-2',
    name: 'DALL·E 2',
    price_rub: null,
  }

  function renderWithImageModels(imageModel = 'dall-e-3') {
    return render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', image_model: imageModel })}
        models={[model]}
        modelsLoading={false}
        imageModels={[pricedImageModel, unpricedImageModel]}
        imageModelsLoading={false}
        imageModelsError={null}
        onReloadImageModels={() => {}}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
  }

  it('shows the price in the image-model option labels', () => {
    const view = renderWithImageModels()
    const select = view.getByLabelText(i18n.t('chat.imageModelAria')) as HTMLSelectElement
    const labels = Array.from(select.options).map((option) => option.textContent)
    expect(labels).toContain('DALL·E 3 · 0,40 ₽/img')
  })

  it('shows the price in the selected closed image-model label', () => {
    const view = renderWithImageModels('dall-e-3')
    const select = view.getByLabelText(i18n.t('chat.imageModelAria')) as HTMLSelectElement
    expect(select.value).toBe('dall-e-3')
    expect(select.selectedOptions[0].textContent).toBe('DALL·E 3 · 0,40 ₽/img')
  })

  it('does not show a price when the selected image model is unpriced', () => {
    const view = renderWithImageModels('dall-e-2')
    const select = view.getByLabelText(i18n.t('chat.imageModelAria')) as HTMLSelectElement
    expect(select.selectedOptions[0].textContent).toBe('DALL·E 2')
  })

  it('patches image_model when a new image model is chosen', async () => {
    const onPatch = vi.fn(async () => true)
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', image_model: null })}
        models={[model]}
        modelsLoading={false}
        imageModels={[pricedImageModel, unpricedImageModel]}
        imageModelsLoading={false}
        imageModelsError={null}
        onReloadImageModels={() => {}}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={onPatch}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    fireEvent.change(view.getByLabelText(i18n.t('chat.imageModelAria')), {
      target: { value: 'dall-e-3' },
    })
    await waitFor(() => expect(onPatch).toHaveBeenCalledWith({ image_model: 'dall-e-3' }))
  })
})

describe('ChatSettingsModal researcher mode', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  it('shows the researcher switch in the settings', () => {
    const { getByRole } = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard' })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    expect(getByRole('switch', { name: i18n.t('chat.researchModeToggle') })).toBeDefined()
  })

  it('patches research_mode when toggled', async () => {
    const onPatch = vi.fn(async () => true)
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', research_mode: false })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={onPatch}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    fireEvent.click(view.getByRole('switch', { name: i18n.t('chat.researchModeToggle') }))
    await waitFor(() => expect(onPatch).toHaveBeenCalledWith({ research_mode: true }))
  })

  it('reflects an enabled research_mode state', () => {
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', research_mode: true })}
        models={[model]}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    const toggle = view.getByRole('switch', {
      name: i18n.t('chat.researchModeToggle'),
    }) as HTMLButtonElement
    expect(toggle.getAttribute('aria-checked')).toBe('true')
  })
})

describe('ChatSettingsModal model preference filtering', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en')
  })

  const textModels: Model[] = [
    { id: 'model-a', name: 'Model A', provider: 'mock' },
    { id: 'model-b', name: 'Model B', provider: 'mock' },
    { id: 'model-c', name: 'Model C', provider: 'mock' },
  ]
  const imageModels: ImageModel[] = [
    { id: 'img-a', name: 'Img A', price_rub: null },
    { id: 'img-b', name: 'Img B', price_rub: null },
  ]

  it('limits text options to model_preferences.text.available when set', () => {
    useAuthMock.mockReturnValue({
      user: {
        ...defaultAuthUser(),
        model_preferences: { text: { available: ['model-a', 'model-b'], default: 'model-a' } },
      },
    })
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', model: 'model-a' })}
        models={textModels}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    const select = view.getByLabelText(i18n.t('chat.modelAria')) as HTMLSelectElement
    const options = Array.from(select.options).map((option) => option.value)
    expect(options).toEqual(['model-a', 'model-b'])
    expect(options).not.toContain('model-c')
  })

  it('keeps the current text model selectable even when not in the preference list', () => {
    useAuthMock.mockReturnValue({
      user: {
        ...defaultAuthUser(),
        model_preferences: { text: { available: ['model-a'], default: 'model-a' } },
      },
    })
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', model: 'model-c' })}
        models={textModels}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    const select = view.getByLabelText(i18n.t('chat.modelAria')) as HTMLSelectElement
    expect(select.value).toBe('model-c')
    const options = Array.from(select.options).map((option) => option.value)
    expect(options).toContain('model-c')
  })

  it('limits image options to model_preferences.images.available when set', () => {
    useAuthMock.mockReturnValue({
      user: {
        ...defaultAuthUser(),
        model_preferences: { images: { available: ['img-b'], default: null } },
      },
    })
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', image_model: 'img-b' })}
        models={[textModels[0]]}
        modelsLoading={false}
        imageModels={imageModels}
        imageModelsLoading={false}
        imageModelsError={null}
        onReloadImageModels={() => {}}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    const select = view.getByLabelText(i18n.t('chat.imageModelAria')) as HTMLSelectElement
    const options = Array.from(select.options).map((option) => option.value)
    expect(options).toEqual(['', 'img-b'])
    expect(options).not.toContain('img-a')
  })

  it('keeps all models when no text preference is set', () => {
    useAuthMock.mockReturnValue({
      user: {
        ...defaultAuthUser(),
        model_preferences: {},
      },
    })
    const view = render(
      <ChatSettingsModal
        open
        onClose={() => {}}
        conversation={conversation({ mode: 'standard', model: 'model-a' })}
        models={textModels}
        modelsLoading={false}
        providerProfiles={[]}
        preset={null}
        presets={[]}
        projectAgents={[]}
        catalogAgents={[]}
        streaming={false}
        autoScroll
        onAutoScroll={() => {}}
        onPatch={async () => true}
        onSaveSummary={async () => true}
        onCompress={async () => null}
      />,
    )
    const select = view.getByLabelText(i18n.t('chat.modelAria')) as HTMLSelectElement
    const options = Array.from(select.options).map((option) => option.value)
    expect(options).toEqual(['model-a', 'model-b', 'model-c'])
  })
})
