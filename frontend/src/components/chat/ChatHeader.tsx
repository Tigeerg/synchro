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
import { usageCompactLabel, usageDetailLabel } from '../../lib/usage'
import { Button } from '../ui/Button'
import {
  ArchiveIcon,
  BookIcon,
  FolderIcon,
  GlobeIcon,
  MenuIcon,
  PinIcon,
  TagIcon,
  TrashIcon,
} from '../ui/Icons'
import { ChatActionsMenu } from './ChatActionsMenu'
import { ChatPresetBadges } from './ChatPresetBadges'
import { ChatProjectBadges } from './ChatProjectBadges'
import { ChatProviderSelect } from './ChatProviderSelect'
import { EditableTitle } from './EditableTitle'
import { ModelSelect } from './ModelSelect'

interface ChatHeaderProps {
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
  summaryOpen: boolean
  onToggleSummary: () => void
  onOpenTags: () => void
  onOpenProject: () => void
  onOpenSidebar: () => void
  onPatch: (patch: UpdateConversationRequest) => Promise<boolean>
  onRequestDelete: () => void
}

export function ChatHeader({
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
  summaryOpen,
  onToggleSummary,
  onOpenTags,
  onOpenProject,
  onOpenSidebar,
  onPatch,
  onRequestDelete,
}: ChatHeaderProps): JSX.Element {
  const { t } = useTranslation()
  const visibleTags = conversation.tags.slice(0, 4)
  const hiddenTags = conversation.tags.length - visibleTags.length

  return (
    <header className="shrink-0 border-b border-white/[0.14] bg-ink-900/55 backdrop-blur-xl">
      <div className="flex items-center gap-1.5 px-2.5 py-2 sm:gap-2 sm:px-4">
        <Button
          variant="ghost"
          size="icon"
          className="lg:hidden"
          onClick={onOpenSidebar}
          aria-label={t('common.openChats')}
        >
          <MenuIcon />
        </Button>

        <EditableTitle title={conversation.title} onSave={(title) => onPatch({ title })} />

        <div className="flex shrink-0 items-center gap-0.5">
          {conversation.mode !== 'flow' ? (
            <>
              <Button
                variant="ghost"
                size="icon"
                onClick={onOpenProject}
                aria-label={t('chat.projectAction')}
                title={t('chat.projectAction')}
                className="sm:hidden"
              >
                <FolderIcon />
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={onOpenProject}
                icon={<FolderIcon className="h-4 w-4" />}
                aria-label={t('chat.projectAction')}
                title={t('chat.projectAction')}
                className="hidden px-2.5 sm:inline-flex"
              >
                {t('chat.projectAction')}
              </Button>
            </>
          ) : null}

          <Button
            variant="ghost"
            size="icon"
            onClick={onToggleSummary}
            aria-expanded={summaryOpen}
            aria-label={summaryOpen ? t('chat.hideSummary') : t('chat.showSummary')}
            className={cn(summaryOpen && 'bg-accent/10 text-accent-soft')}
            title={t('chat.summaryTooltip')}
          >
            <BookIcon />
          </Button>

          <Button
            variant="ghost"
            size="icon"
            onClick={() => void onPatch({ pinned: !conversation.pinned })}
            aria-label={conversation.pinned ? t('chat.unpinChat') : t('chat.pinChat')}
            aria-pressed={conversation.pinned}
            className={cn('hidden sm:inline-flex', conversation.pinned && 'bg-accent/10 text-accent-soft')}
            title={conversation.pinned ? t('chat.unpin') : t('chat.pin')}
          >
            <PinIcon />
          </Button>

          <Button
            variant="ghost"
            size="icon"
            onClick={() => void onPatch({ archived: !conversation.archived })}
            aria-label={conversation.archived ? t('chat.unarchiveChat') : t('chat.archiveChat')}
            aria-pressed={conversation.archived}
            className={cn('hidden sm:inline-flex', conversation.archived && 'bg-white/10 text-slate-100')}
            title={conversation.archived ? t('chat.unarchive') : t('chat.archive')}
          >
            <ArchiveIcon />
          </Button>

          <Button
            variant="ghost"
            size="icon"
            onClick={onRequestDelete}
            aria-label={t('chat.deleteChat')}
            className="hidden text-slate-400 hover:bg-red-500/10 hover:text-red-300 sm:inline-flex"
            title={t('chat.deleteChat')}
          >
            <TrashIcon />
          </Button>

          <ChatActionsMenu
            conversation={conversation}
            onPatch={onPatch}
            onOpenTags={onOpenTags}
            onOpenProject={onOpenProject}
            onRequestDelete={onRequestDelete}
          />
        </div>
      </div>

      <div className="flex items-center gap-2 overflow-x-auto px-3 pb-2 no-scrollbar sm:px-5">
        {conversation.project_id ? (
          <>
            {conversation.project_name ? (
              <ChatProjectBadges
                projectId={conversation.project_id}
                projectName={conversation.project_name}
                agentKey={conversation.agent_key}
                agents={projectAgents}
                catalogAgents={catalogAgents}
                disabled={streaming}
                onAgentChange={(agentKey) => void onPatch({ agent_key: agentKey })}
              />
            ) : null}
            {provider ? (
              <span
                className="inline-flex max-w-[160px] shrink-0 items-center gap-1 rounded-full border border-white/[0.16] bg-white/[0.06] px-2 py-0.5 text-[10px] text-slate-300"
                aria-label={t('chat.providerAria', { name: provider.name })}
                title={t('chat.providerTitle', {
                  name: provider.name,
                  kind: t(providerKindKey(provider.kind)),
                })}
              >
                <GlobeIcon className="h-3 w-3 shrink-0" />
                <span className="truncate">{provider.name}</span>
              </span>
            ) : null}
            <span className="h-4 w-px shrink-0 bg-white/10" aria-hidden="true" />
          </>
        ) : conversation.preset_key ? (
          <>
            <ChatPresetBadges
              presetName={preset?.name ?? conversation.preset_key}
              defaultAgentKeys={preset?.default_agent_keys ?? []}
              agentKey={conversation.agent_key}
              catalogAgents={catalogAgents}
              disabled={streaming}
              onAgentChange={(agentKey) => void onPatch({ agent_key: agentKey })}
            />
            <span className="h-4 w-px shrink-0 bg-white/10" aria-hidden="true" />
          </>
        ) : null}

        {!conversation.project_id ? (
          <>
            <ChatProviderSelect
              profiles={providerProfiles}
              value={conversation.provider_profile_id}
              disabled={streaming}
              onChange={(providerProfileId) =>
                void onPatch({ provider_profile_id: providerProfileId })
              }
            />
            <span className="h-4 w-px shrink-0 bg-white/10" aria-hidden="true" />
          </>
        ) : null}

        <ModelSelect
          models={models}
          value={conversation.model}
          loading={modelsLoading}
          disabled={streaming}
          onChange={(model) => void onPatch({ model })}
        />

        <span className="h-4 w-px shrink-0 bg-white/10" aria-hidden="true" />

        <Button
          variant="ghost"
          size="sm"
          onClick={onOpenTags}
          icon={<TagIcon className="h-3.5 w-3.5" />}
          className="h-8 shrink-0 px-2 text-xs"
        >
          {t('chat.tags')}
          {conversation.tags.length > 0 ? (
            <span className="text-slate-400">{conversation.tags.length}</span>
          ) : null}
        </Button>

        {visibleTags.map((tag) => (
          <span
            key={tag.id}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-white/[0.14] bg-white/[0.06] px-1.5 py-0.5 text-[10px] text-slate-300"
            title={tag.name}
          >
            <span className="h-1.5 w-1.5 rounded-full" style={{ backgroundColor: tag.color }} />
            {tag.name}
          </span>
        ))}
        {hiddenTags > 0 ? <span className="text-[10px] text-slate-400">+{hiddenTags}</span> : null}

        {conversation.archived ? (
          <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-amber-400/20 bg-amber-400/10 px-2 py-0.5 text-[10px] text-amber-200">
            <ArchiveIcon className="h-3 w-3" />
            {t('chat.archivedBadge')}
          </span>
        ) : null}
        {conversation.pinned ? (
          <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-accent/20 bg-accent/10 px-2 py-0.5 text-[10px] text-accent-soft">
            <PinIcon className="h-3 w-3" />
            {t('chat.pinnedBadge')}
          </span>
        ) : null}
        {usage ? (
          <span
            className="inline-flex shrink-0 items-center whitespace-nowrap text-[11px] text-slate-400"
            title={usageDetailLabel(usage)}
            aria-label={t('chat.usageAria', { value: usageCompactLabel(usage) })}
          >
            {usageCompactLabel(usage)}
          </span>
        ) : null}
        {streaming ? (
          <span
            className={cn(
              'inline-flex shrink-0 items-center gap-1.5 text-[11px] text-accent-soft',
              !usage && 'ml-auto',
            )}
          >
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
            {t('chat.replying')}
          </span>
        ) : null}
      </div>
    </header>
  )
}
