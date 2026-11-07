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
import { providerKindKey } from '../../lib/providers'
import { usageDetailLabel } from '../../lib/usage'
import { Button } from '../ui/Button'
import { ArchiveIcon, BookIcon, GlobeIcon, PinIcon, TagIcon } from '../ui/Icons'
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
  onAutoScroll: (value: boolean) => void
  onPatch: (patch: UpdateConversationRequest) => Promise<boolean>
  onSaveSummary: (summary: string | null) => Promise<boolean>
  onEditTags: () => void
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
  onAutoScroll,
  onPatch,
  onSaveSummary,
  onEditTags,
}: ChatSettingsModalProps): JSX.Element {
  const { t } = useTranslation()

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
        <SettingsSection icon={<BookIcon className="h-4 w-4 text-accent-soft" />} title={t('summary.title')}>
          <SummaryEditor summary={conversation.summary} onSave={onSaveSummary} />
        </SettingsSection>

        <SettingsSection title={t('chat.modelLabel')}>
          <ModelSelect
            models={models}
            value={conversation.model}
            loading={modelsLoading}
            disabled={streaming}
            onChange={(model) => void onPatch({ model })}
          />
        </SettingsSection>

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

        <SettingsRoleSection
          conversation={conversation}
          preset={preset}
          projectAgents={projectAgents}
          catalogAgents={catalogAgents}
          streaming={streaming}
          onPatch={onPatch}
        />

        <SettingsSection icon={<TagIcon className="h-4 w-4 text-accent-soft" />} title={t('chat.tags')} className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            {conversation.tags.length === 0 ? (
              <span className="text-sm text-slate-400">{t('tags.empty')}</span>
            ) : (
              conversation.tags.map((tag) => (
                <span
                  key={tag.id}
                  className="inline-flex shrink-0 items-center gap-1 rounded-md border border-white/[0.14] bg-white/[0.06] px-2 py-0.5 text-xs text-slate-300"
                  title={tag.name}
                >
                  <span
                    className="h-1.5 w-1.5 rounded-full"
                    style={{ backgroundColor: tag.color }}
                  />
                  {tag.name}
                </span>
              ))
            )}
            <Button variant="ghost" size="sm" onClick={onEditTags}>
              {t('chat.editTags')}
            </Button>
          </div>
        </SettingsSection>

        <SettingsSection title={t('chat.settingsUsage')}>
          {usage ? (
            <div className="flex items-center gap-2 text-sm text-slate-300">
              <span className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-white/[0.14] bg-white/[0.06] px-2 py-1">
                <GlobeIcon className="h-3.5 w-3.5" />
                {usageDetailLabel(usage)}
              </span>
              {provider ? (
                <span className="text-xs text-slate-400">
                  {t('chat.providerTitle', {
                    name: provider.name,
                    kind: t(providerKindKey(provider.kind)),
                  })}
                </span>
              ) : null}
            </div>
          ) : (
            <p className="text-sm text-slate-400">{t('chat.settingsUsageEmpty')}</p>
          )}
        </SettingsSection>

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

        <SettingsSection
          title={t('chat.autoScrollEnabled')}
          className="rounded-xl border border-white/[0.14] bg-ink-950/40 p-3"
        >
          <AutoscrollToggle enabled={autoScroll} onChange={onAutoScroll} />
        </SettingsSection>
      </div>
    </Modal>
  )
}