import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type {
  Agent,
  Conversation,
  ConversationUsage,
  Model,
  Preset,
  ProviderProfile,
  UpdateConversationRequest,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { providerKindKey } from '../../lib/providers'
import { usageDetailLabel } from '../../lib/usage'
import { Button } from '../ui/Button'
import { ArchiveIcon, BookIcon, GlobeIcon, PinIcon } from '../ui/Icons'
import { Modal } from '../ui/Modal'
import { AutoscrollToggle } from './AutoscrollToggle'
import { ChatProviderSelect } from './ChatProviderSelect'
import { ModelSelect } from './ModelSelect'
import { SettingsRoleSection } from './SettingsRoleSection'
import { SettingsSection } from './SettingsSection'
import { SummaryEditor } from './SummaryEditor'

interface ChatSettingsModalProps {
  open: boolean
  onClose: () => void
  conversation: Conversation
  models: Model[]
  modelsLoading: boolean
  provider: ProviderProfile | null
  providerProfiles: ProviderProfile[]
  preset: Preset | null
  projectAgents: Agent[]
  catalogAgents: Agent[]
  streaming: boolean
  usage: ConversationUsage | null
  autoScroll: boolean
  /** Flow mode hides the chat-specific blocks (summary/role/pin/archive). */
  flowMode?: boolean
  onAutoScroll: (value: boolean) => void
  onPatch: (patch: UpdateConversationRequest) => Promise<boolean>
  onSaveSummary: (summary: string | null) => Promise<boolean>
  /** Compress this conversation's history; returns the refreshed conversation or null on failure. */
  onCompress: () => Promise<Conversation | null>
}

export function ChatSettingsModal({
  open,
  onClose,
  conversation,
  models,
  modelsLoading,
  provider,
  providerProfiles,
  preset,
  projectAgents,
  catalogAgents,
  streaming,
  usage,
  autoScroll,
  flowMode = false,
  onAutoScroll,
  onPatch,
  onSaveSummary,
  onCompress,
}: ChatSettingsModalProps): JSX.Element {
  const { t } = useTranslation()
  const [compressing, setCompressing] = useState(false)
  const [compressKey, setCompressKey] = useState<
    'chat.compressDone' | 'chat.compressEmpty' | 'chat.compressError' | null
  >(null)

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
            models={models}
            value={conversation.model}
            loading={modelsLoading}
            disabled={streaming}
            onChange={(model) => void onPatch({ model })}
          />
        </SettingsSection>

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

        <SettingsSection title={t('chat.settingsUsage')}>
          {usage ? (
            <div className="flex items-center gap-2 text-sm text-content-muted">
              <span className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-line bg-elevated/[0.06] px-2 py-1">
                <GlobeIcon className="h-3.5 w-3.5" />
                {usageDetailLabel(usage)}
              </span>
              {provider ? (
                <span className="text-xs text-content-muted">
                  {t('chat.providerTitle', {
                    name: provider.name,
                    kind: t(providerKindKey(provider.kind)),
                  })}
                </span>
              ) : null}
            </div>
          ) : (
            <p className="text-sm text-content-muted">{t('chat.settingsUsageEmpty')}</p>
          )}
        </SettingsSection>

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
          title={t('chat.autoScrollEnabled')}
          className="rounded-xl border border-line bg-app/40 p-3"
        >
          <AutoscrollToggle enabled={autoScroll} onChange={onAutoScroll} />
        </SettingsSection>
      </div>
    </Modal>
  )
}