import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type {
  Agent,
  Conversation,
  ConversationStyle,
  ImageModel,
  Model,
  Preset,
  ProviderProfile,
  SpeechVoice,
  UpdateConversationRequest,
  UserPreset,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { presetRoleOptions } from '../../lib/presetRoles'
import { speechLocale } from '../../lib/speech'
import { userPresetKey } from '../../lib/userPresets'
import { useAuth } from '../../auth/AuthContext'
import type { SupportedLanguage } from '../../i18n/language'
import {
  readVoiceSettings,
  voiceMatchesLanguage,
  writeVoiceSettings,
  type VoiceSettings,
} from '../../lib/voiceSettings'
import { Button } from '../ui/Button'
import {
  ArchiveIcon,
  BookIcon,
  ChevronDownIcon,
  PencilIcon,
  PinIcon,
  SpeakerIcon,
} from '../ui/Icons'
import { Modal } from '../ui/Modal'
import { AutoscrollToggle } from './AutoscrollToggle'
import { ChatProviderSelect } from './ChatProviderSelect'
import { ResearchModeToggle } from './ResearchModeToggle'
import { ImageModelSelect } from './ImageModelSelect'
import { ModelSelect } from './ModelSelect'
import { SettingsRoleSection } from './SettingsRoleSection'
import { SettingsSection } from './SettingsSection'
import { SummaryEditor } from './SummaryEditor'
import { controlClassName } from '../ui/Input'

interface ChatSettingsModalProps {
  open: boolean
  onClose: () => void
  conversation: Conversation
  models: Model[]
  modelsLoading: boolean
  /** Image-model catalog for the chat's image model selector (Step 2.2.2). */
  imageModels?: ImageModel[]
  imageModelsLoading?: boolean
  imageModelsError?: string | null
  onReloadImageModels?: () => void
  providerProfiles: ProviderProfile[]
  preset: Preset | null
  presets: Preset[]
  /** The user's own presets, selectable via `preset_key: 'user:<id>'`. */
  userPresets?: UserPreset[]
  /** Opens the "my presets" manager to duplicate/create/edit user presets. */
  onManagePresets?: () => void
  projectAgents: Agent[]
  catalogAgents: Agent[]
  streaming: boolean
  autoScroll: boolean
  /** Flow mode hides the chat-specific blocks (summary/role/pin/archive). */
  flowMode?: boolean
  onAutoScroll: (value: boolean) => void
  onPatch: (patch: UpdateConversationRequest) => Promise<boolean>
  onSaveSummary: (summary: string | null) => Promise<boolean>
  /** Compress this conversation's history; returns the refreshed conversation or null on failure. */
  onCompress: () => Promise<Conversation | null>
  /** Flow voice-output state and the language the answer speech should use. */
  speechEnabled?: boolean
  speechSupported?: boolean
  onToggleSpeech?: () => void
  voices?: SpeechSynthesisVoice[]
  voiceLanguage?: SupportedLanguage
  /** Server-side neural voices when the server voice engine is selected. */
  serverVoices?: SpeechVoice[]
  serverVoicesLoading?: boolean
  onReloadServerVoices?: () => void
  /** Speak a short phrase to test the selected voice (server or browser). */
  onTestSpeech?: (text: string) => void
  /** Transient fallback/error notice shown near the voice controls. */
  noticeKey?: string | null
}

const FLOW_STYLES: Array<{ value: ConversationStyle; key: string }> = [
  { value: 'brief', key: 'chat.styleBrief' },
  { value: 'normal', key: 'chat.styleNormal' },
  { value: 'detailed', key: 'chat.styleDetailed' },
]

export function ChatSettingsModal({
  open,
  onClose,
  conversation,
  models,
  modelsLoading,
  imageModels = [],
  imageModelsLoading = false,
  imageModelsError = null,
  onReloadImageModels,
  providerProfiles,
  preset,
  presets,
  userPresets = [],
  onManagePresets,
  projectAgents,
  catalogAgents,
  streaming,
  autoScroll,
  flowMode = false,
  onAutoScroll,
  onPatch,
  onSaveSummary,
  onCompress,
  speechEnabled = false,
  speechSupported = true,
  onToggleSpeech = () => undefined,
  voices = [],
  voiceLanguage = 'ru',
  serverVoices = [],
  serverVoicesLoading = false,
  onReloadServerVoices,
  onTestSpeech = () => undefined,
  noticeKey = null,
}: ChatSettingsModalProps): JSX.Element {
  const { t } = useTranslation()
  const { user } = useAuth()
  const [compressing, setCompressing] = useState(false)
  const [compressKey, setCompressKey] = useState<
    'chat.compressDone' | 'chat.compressEmpty' | 'chat.compressError' | null
  >(null)
  const [voiceSettings, setVoiceSettings] = useState<VoiceSettings>(() => readVoiceSettings())

  const styleValue = conversation.style ?? 'normal'
  const [stylePrompt, setStylePrompt] = useState(conversation.style_prompt ?? '')

  // Account-level model preferences (Step 2.6.11): when the user has picked a
  // per-category set in the global settings, restrict the pickers to those
  // models (intersected with the models the current provider offers). The
  // currently selected model stays selectable even if it is not in the list.
  const preferredText = user?.model_preferences?.text
  const preferredImages = user?.model_preferences?.images
  const textModels = useMemo(() => {
    const available = preferredText?.available
    if (!available || available.length === 0) {
      return models
    }
    const base = models.filter((model) => available.includes(model.id))
    const keepCurrent =
      conversation.model && !base.some((model) => model.id === conversation.model)
    return keepCurrent
      ? [...base, ...models.filter((model) => model.id === conversation.model)]
      : base
  }, [models, preferredText, conversation.model])
  const imageModelItems = useMemo(() => {
    const available = preferredImages?.available
    if (!available || available.length === 0) {
      return imageModels
    }
    return imageModels.filter((item) => available.includes(item.id))
  }, [imageModels, preferredImages])

  const languageVoices = useMemo(() => {
    const locale = speechLocale(voiceLanguage)
    return voices.filter((voice) => voiceMatchesLanguage(voice, locale))
  }, [voiceLanguage, voices])

  const selectedVoiceURI = languageVoices.some(
    (voice) => voice.voiceURI === voiceSettings.voiceURI,
  )
    ? (voiceSettings.voiceURI ?? '')
    : ''

  function selectVoice(voiceURI: string): void {
    const next = { ...voiceSettings, voiceURI: voiceURI || null }
    setVoiceSettings(next)
    writeVoiceSettings(next)
  }

  function selectServerVoice(id: string): void {
    const next = { ...voiceSettings, serverVoice: id }
    setVoiceSettings(next)
    writeVoiceSettings(next)
  }

  function selectEngine(engine: VoiceSettings['engine']): void {
    const next = { ...voiceSettings, engine }
    setVoiceSettings(next)
    writeVoiceSettings(next)
  }

  async function handleCompress(): Promise<void> {
    if (compressing) {
      return
    }
    setCompressing(true)
    setCompressKey(null)
    try {
      const updated = await onCompress()
      if (updated) {
        const isEmpty = !updated.summary || !updated.summary.trim()
        setCompressKey(isEmpty ? 'chat.compressEmpty' : 'chat.compressDone')
      } else {
        setCompressKey('chat.compressError')
      }
    } finally {
      setCompressing(false)
    }
  }

  function handlePresetChange(key: string): void {
    if (!key) {
      void onPatch({ preset_key: null })
      return
    }
    const next = presets.find((item) => item.key === key)
    const compatible = next?.default_agent_keys.includes(conversation.agent_key ?? '')
    if (compatible) {
      void onPatch({ preset_key: key })
    } else {
      void onPatch({ preset_key: key, agent_key: null })
    }
  }

  function handleAgentChange(key: string): void {
    void onPatch({ agent_key: key || null })
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={t('chat.settingsTitle')}
      description={conversation.title || t('common.untitled')}
      size="lg"
      footer={
        <Button variant="secondary" onClick={onClose}>
          {t('common.done')}
        </Button>
      }
    >
      <div className="space-y-6">
        {!flowMode ? (
          <SettingsSection icon={<BookIcon className="h-4 w-4 text-accent-soft" />} title={t('summary.title')}>
            <SummaryEditor summary={conversation.summary} onSave={onSaveSummary} />
            <div className="mt-3 space-y-2 border-t border-line pt-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <p className="text-xs font-medium text-content">{t('chat.compressTitle')}</p>
                  <p className="mt-0.5 text-[11px] text-content-muted">{t('chat.compressHint')}</p>
                </div>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => void handleCompress()}
                  disabled={compressing || streaming}
                  loading={compressing}
                  aria-busy={compressing}
                >
                  {t('chat.compress')}
                </Button>
              </div>
              {compressing ? (
                <p role="status" className="rounded-xl border border-line bg-elevated/[0.06] px-3 py-2 text-sm text-content-muted">
                  {t('chat.compressing')}
                </p>
              ) : compressKey ? (
                <p
                  role={compressKey === 'chat.compressError' ? 'alert' : 'status'}
                  className={cn(
                    'rounded-xl border px-3 py-2 text-sm',
                    compressKey === 'chat.compressError'
                      ? 'border-red-500/20 bg-red-500/10 text-red-200'
                      : 'border-line bg-elevated/[0.06] text-content-muted',
                  )}
                >
                  {t(compressKey)}
                </p>
              ) : null}
            </div>
          </SettingsSection>
        ) : null}

        {!conversation.project_id ? (
          <SettingsSection title={t('chat.providerSelectLabel')}>
            <ChatProviderSelect
              profiles={providerProfiles}
              value={conversation.provider_profile_id}
              disabled={streaming}
              onChange={(providerProfileId) =>
                void onPatch({ provider_profile_id: providerProfileId })
              }
            />
          </SettingsSection>
        ) : null}

        <SettingsSection title={t('chat.modelLabel')}>
          <ModelSelect
            models={textModels}
            value={conversation.model}
            loading={modelsLoading}
            disabled={streaming}
            onChange={(model) => void onPatch({ model })}
          />
        </SettingsSection>

        <SettingsSection title={t('chat.imageModelLabel')}>
          <ImageModelSelect
            items={imageModelItems}
            value={conversation.image_model}
            loading={imageModelsLoading}
            error={imageModelsError}
            disabled={streaming}
            onRetry={onReloadImageModels}
            onChange={(imageModel) => void onPatch({ image_model: imageModel })}
          />
        </SettingsSection>

        {!flowMode && !conversation.project_id ? (
          <SettingsSection title={t('chat.presetLabel')}>
            <div className="space-y-3">
              <div className="flex min-w-0 items-center gap-1.5">
                <label
                  htmlFor="chat-preset-select"
                  className="shrink-0 text-[11px] uppercase tracking-wide text-content-muted"
                >
                  {t('chat.presetLabel')}
                </label>
                <div className="relative min-w-0">
                  <select
                    id="chat-preset-select"
                    value={conversation.preset_key ?? ''}
                    onChange={(event) => handlePresetChange(event.target.value)}
                    className="h-8 w-full min-w-0 appearance-none rounded-lg border border-line bg-surface-muted py-0 pl-2.5 pr-7 text-xs text-content transition-colors hover:border-line focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
                    disabled={streaming}
                  >
                    <option value="">{t('chat.presetNone')}</option>
                    {presets.map((item) => (
                      <option key={item.key} value={item.key}>
                        {item.name}
                      </option>
                    ))}
                    {userPresets.length > 0 ? (
                      <optgroup label={t('chat.userPresetsGroup')}>
                        {userPresets.map((item) => (
                          <option key={item.id} value={userPresetKey(item.id)}>
                            {item.name}
                          </option>
                        ))}
                      </optgroup>
                    ) : null}
                  </select>
                  <ChevronDownIcon className="pointer-events-none absolute right-1.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-content-muted" />
                </div>
                {onManagePresets ? (
                  <Button variant="secondary" size="sm" onClick={onManagePresets}>
                    <PencilIcon className="h-4 w-4" />
                    {t('chat.managePresets')}
                  </Button>
                ) : null}
              </div>
              {preset ? (
                <div className="space-y-1.5">
                  <label
                    htmlFor="chat-preset-agent-select"
                    className="block text-sm font-medium text-content"
                  >
                    {t('chat.agentLabel')}
                  </label>
                  <select
                    id="chat-preset-agent-select"
                    value={conversation.agent_key ?? ''}
                    onChange={(event) => handleAgentChange(event.target.value)}
                    className={cn(controlClassName, 'h-11 py-0')}
                    disabled={streaming}
                  >
                    <option value="">{t('chat.agentDefault')}</option>
                    {presetRoleOptions(preset.default_agent_keys, catalogAgents).map((agent) => (
                      <option key={agent.key} value={agent.key}>
                        {agent.name}
                      </option>
                    ))}
                  </select>
                </div>
              ) : null}
            </div>
          </SettingsSection>
        ) : null}

        {!flowMode ? (
          <SettingsRoleSection
            conversation={conversation}
            preset={preset}
            projectAgents={projectAgents}
            catalogAgents={catalogAgents}
            streaming={streaming}
            onPatch={onPatch}
          />
        ) : null}

        {!flowMode ? (
          <SettingsSection icon={<PinIcon className="h-4 w-4 text-accent-soft" />} title={t('chat.settingsPin')}>
            <div className="flex flex-wrap gap-2">
              <Button
                variant={conversation.pinned ? 'subtle' : 'secondary'}
                size="sm"
                onClick={() => void onPatch({ pinned: !conversation.pinned })}
                aria-pressed={conversation.pinned}
              >
                <PinIcon className="h-4 w-4" />
                {conversation.pinned ? t('chat.unpin') : t('chat.pin')}
              </Button>
              <Button
                variant={conversation.archived ? 'subtle' : 'secondary'}
                size="sm"
                onClick={() => void onPatch({ archived: !conversation.archived })}
                aria-pressed={conversation.archived}
              >
                <ArchiveIcon className="h-4 w-4" />
                {conversation.archived ? t('chat.unarchive') : t('chat.archive')}
              </Button>
            </div>
          </SettingsSection>
        ) : null}

        <SettingsSection
          title={t('chat.researchModeEnabled')}
          className="rounded-xl border border-line bg-app/40 p-3"
        >
          <ResearchModeToggle
            enabled={!!conversation.research_mode}
            disabled={streaming}
            onChange={(value) => void onPatch({ research_mode: value })}
          />
        </SettingsSection>

        <SettingsSection
          title={t('chat.autoScrollEnabled')}
          className="rounded-xl border border-line bg-app/40 p-3"
        >
          <AutoscrollToggle enabled={autoScroll} onChange={onAutoScroll} />
        </SettingsSection>

        {flowMode ? (
          <>
            <SettingsSection title={t('chat.flowStyleTitle')}>
              <div className="grid gap-2 sm:grid-cols-3">
                {FLOW_STYLES.map((entry) => {
                  const active = styleValue === entry.value
                  return (
                    <button
                      key={entry.value}
                      type="button"
                      aria-pressed={active}
                      disabled={streaming}
                      onClick={() => void onPatch({ style: entry.value })}
                      className={cn(
                        'rounded-lg border px-3 py-2 text-center text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60',
                        active
                          ? 'border-accent/30 bg-accent/[0.08] text-content'
                          : 'border-line bg-elevated/[0.05] text-content-muted hover:bg-elevated/[0.08]',
                      )}
                    >
                      {t(entry.key)}
                    </button>
                  )
                })}
              </div>
            </SettingsSection>

            <SettingsSection title={t('chat.flowStylePromptTitle')}>
              <div className="space-y-2 rounded-xl border border-line bg-app/40 p-3">
                <p className="text-[11px] leading-4 text-content-muted">
                  {t('chat.flowStylePromptHint')}
                </p>
                <textarea
                  value={stylePrompt}
                  onChange={(event) => setStylePrompt(event.target.value)}
                  maxLength={2000}
                  rows={4}
                  disabled={streaming}
                  placeholder={t('chat.flowStylePromptPlaceholder')}
                  className={cn(controlClassName, 'min-h-[96px] resize-y')}
                />
                <div className="flex justify-end">
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={streaming}
                    onClick={() =>
                      void onPatch({ style_prompt: stylePrompt.trim() || null })
                    }
                  >
                    {t('chat.flowStylePromptSave')}
                  </Button>
                </div>
              </div>
            </SettingsSection>

            <SettingsSection
              icon={<SpeakerIcon className="h-4 w-4 text-accent-soft" />}
              title={t('flow.voiceOutputTitle')}
            >
              <div className="space-y-3 rounded-xl border border-line bg-app/40 p-3">
                <button
                  type="button"
                  role="switch"
                  aria-checked={speechEnabled}
                  aria-label={t('flow.voiceOutputEnable')}
                  disabled={!speechSupported}
                  onClick={onToggleSpeech}
                  className="flex w-full items-center justify-between gap-3 rounded-lg px-2 py-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
                >
                  <span className="text-sm text-content">{t('flow.voiceOutputEnable')}</span>
                  <span
                    className={
                      speechEnabled
                        ? 'relative h-6 w-11 shrink-0 rounded-full bg-accent transition-colors'
                        : 'relative h-6 w-11 shrink-0 rounded-full bg-elevated/[0.14] transition-colors'
                    }
                  >
                    <span
                      className={
                        speechEnabled
                          ? 'absolute left-6 top-1 h-4 w-4 rounded-full bg-white transition-all'
                          : 'absolute left-1 top-1 h-4 w-4 rounded-full bg-white transition-all'
                      }
                    />
                  </span>
                </button>

                <div>
                  <label
                    htmlFor="flow-voice-engine"
                    className="block text-xs font-medium text-content-muted"
                  >
                    {t('settings.voiceEngine')}
                  </label>
                  <select
                    id="flow-voice-engine"
                    value={voiceSettings.engine}
                    onChange={(event) =>
                      selectEngine(event.target.value === 'server' ? 'server' : 'browser')
                    }
                    className="mt-1.5 w-full appearance-none rounded-lg border border-line bg-surface-muted px-2.5 py-2 text-sm text-content transition-colors focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
                  >
                    <option value="browser">{t('settings.voiceEngineBrowser')}</option>
                    <option value="server">{t('settings.voiceEngineServer')}</option>
                  </select>
                </div>

                {voiceSettings.engine === 'browser' ? (
                  <div>
                    <label
                      htmlFor="flow-voice-select"
                      className="block text-xs font-medium text-content-muted"
                    >
                      {t('flow.voiceSelect')}
                    </label>
                    <select
                      id="flow-voice-select"
                      value={selectedVoiceURI}
                      disabled={!speechSupported || languageVoices.length === 0}
                      onChange={(event) => selectVoice(event.target.value)}
                      className="mt-1.5 w-full appearance-none rounded-lg border border-line bg-surface-muted px-2.5 py-2 text-sm text-content transition-colors focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
                    >
                      <option value="">{t('flow.voiceDefault')}</option>
                      {languageVoices.map((voice) => (
                        <option key={voice.voiceURI} value={voice.voiceURI}>
                          {voice.name} ({voice.lang})
                        </option>
                      ))}
                    </select>
                    {!speechSupported ? (
                      <p className="mt-1.5 text-[11px] text-content-muted">
                        {t('flow.voice.unsupported')}
                      </p>
                    ) : null}
                  </div>
                ) : (
                  <div>
                    <label
                      htmlFor="flow-server-voice"
                      className="block text-xs font-medium text-content-muted"
                    >
                      {t('settings.serverVoice')}
                    </label>
                    <select
                      id="flow-server-voice"
                      value={voiceSettings.serverVoice}
                      disabled={serverVoicesLoading || serverVoices.length === 0}
                      onChange={(event) => selectServerVoice(event.target.value)}
                      className="mt-1.5 w-full appearance-none rounded-lg border border-line bg-surface-muted px-2.5 py-2 text-sm text-content transition-colors focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
                    >
                      <option value="">{t('settings.serverVoiceAuto')}</option>
                      {serverVoices.map((serverVoice) => (
                        <option key={serverVoice.id} value={serverVoice.id}>
                          {serverVoice.label}
                        </option>
                      ))}
                    </select>
                    {serverVoicesLoading ? (
                      <p className="mt-1.5 text-[11px] text-content-muted">
                        {t('settings.serverVoiceLoading')}
                      </p>
                    ) : serverVoices.length === 0 ? (
                      <div className="mt-1.5 flex items-center gap-2">
                        <p className="text-[11px] text-content-muted">
                          {t('settings.serverVoiceEmpty')}
                        </p>
                        {onReloadServerVoices ? (
                          <button
                            type="button"
                            onClick={onReloadServerVoices}
                            className="text-[11px] font-medium text-accent-soft underline underline-offset-2 hover:text-accent"
                          >
                            {t('settings.serverVoiceReload')}
                          </button>
                        ) : null}
                      </div>
                    ) : null}
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => onTestSpeech(t('settings.voiceSample'))}
                  >
                    {t('settings.serverVoiceTest')}
                  </Button>
                  {noticeKey ? (
                    <span role="status" className="text-[11px] text-content-muted">
                      {t(noticeKey)}
                    </span>
                  ) : null}
                </div>
              </div>
            </SettingsSection>
          </>
        ) : null}
      </div>
    </Modal>
  )
}