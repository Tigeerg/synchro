import { useTranslation } from 'react-i18next'
import type { ProjectDetail } from '../../api/types'
import type { ConversationsState } from '../../hooks/useConversations'
import { formatNumber } from '../../lib/format'
import { ConversationItem } from '../chat/ConversationItem'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon, PlusIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

interface ProjectConversationsSectionProps {
  project: ProjectDetail
  conversations: ConversationsState
  agentKey: string
  creating: boolean
  createError: string | null
  onAgentKeyChange: (key: string) => void
  onCreate: () => void
  onAddExisting: () => void
}

export function ProjectConversationsSection({
  project,
  conversations,
  agentKey,
  creating,
  createError,
  onAgentKeyChange,
  onCreate,
  onAddExisting,
}: ProjectConversationsSectionProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <section aria-labelledby="project-conversations-title">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="project-conversations-title" className="text-sm font-semibold text-slate-100">
          {t('project.conversationsTitle')}
        </h2>
        <span className="text-[11px] text-slate-400">
          {t('common.chatCount', {
            count: conversations.total,
            formattedCount: formatNumber(conversations.total),
          })}
        </span>
      </div>

      <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="space-y-1.5 sm:w-64">
          <label htmlFor="project-agent-select" className="block text-xs text-slate-400">
            {t('project.agentLabel')}
          </label>
          <select
            id="project-agent-select"
            value={agentKey}
            onChange={(event) => onAgentKeyChange(event.target.value)}
            className="h-10 w-full rounded-xl border border-white/10 bg-ink-900/80 px-3 text-sm text-slate-100 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
          >
            {project.agents.map((agent) => (
              <option key={agent.key} value={agent.key}>
                {agent.name}
              </option>
            ))}
          </select>
        </div>
        <Button
          variant="primary"
          onClick={onCreate}
          loading={creating}
          icon={<PlusIcon />}
        >
          {t('project.newDialog')}
        </Button>
        <Button variant="secondary" onClick={onAddExisting} icon={<PlusIcon />}>
          {t('project.addExisting')}
        </Button>
      </div>

      {createError ? (
        <p
          role="alert"
          className="mt-3 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          {createError}
        </p>
      ) : null}

      {conversations.error && conversations.items.length > 0 ? (
        <p
          role="alert"
          className="mt-3 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          {conversations.error}
        </p>
      ) : null}

      <div className="mt-4">
        {conversations.loading && conversations.items.length === 0 ? (
          <div className="flex justify-center py-8">
            <Spinner size="sm" label={t('project.loadingChats')} />
          </div>
        ) : conversations.error && conversations.items.length === 0 ? (
          <EmptyState
            compact
            icon={<AlertIcon />}
            title={t('project.chatsErrorTitle')}
            description={conversations.error}
            action={
              <Button variant="secondary" size="sm" onClick={() => void conversations.refresh()}>
                {t('common.retry')}
              </Button>
            }
          />
        ) : conversations.items.length === 0 ? (
          <EmptyState
            compact
            title={t('project.emptyConversationsTitle')}
            description={t('project.emptyConversationsText')}
          />
        ) : (
          <nav aria-label={t('project.conversationsTitle')} className="space-y-1">
            {conversations.items.map((conversation) => (
              <ConversationItem key={conversation.id} conversation={conversation} />
            ))}
          </nav>
        )}
        {conversations.hasMore ? (
          <div className="mt-3 flex justify-center">
            <Button
              variant="secondary"
              size="sm"
              loading={conversations.loadingMore}
              onClick={() => void conversations.loadMore()}
            >
              {t('project.loadMore')}
            </Button>
          </div>
        ) : null}
      </div>
    </section>
  )
}
