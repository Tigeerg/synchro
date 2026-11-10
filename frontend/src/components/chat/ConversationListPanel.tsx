import { useTranslation } from 'react-i18next'
import type { Conversation, Preset, UserPreset } from '../../api/types'
import { conversationOrigin } from '../../lib/conversations'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { SearchIcon, SparklesIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'
import { ConversationItem } from './ConversationItem'

interface ConversationListPanelProps {
  conversations: Conversation[]
  presets: Preset[]
  /** The user's own presets, used to label `user:<id>` chats. Optional. */
  userPresets?: UserPreset[]
  loading: boolean
  error: string | null
  hasActiveFilters: boolean
  onRetry: () => void
  onResetFilters: () => void
  onNavigate: () => void
}

export function ConversationListPanel({
  conversations,
  presets,
  userPresets,
  loading,
  error,
  hasActiveFilters,
  onRetry,
  onResetFilters,
  onNavigate,
}: ConversationListPanelProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <>
      {error ? (
        <div
          role="alert"
          className="mx-1 mb-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-200"
        >
          <p>{error}</p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-1.5 font-medium text-red-100 underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {t('common.retry')}
          </button>
        </div>
      ) : null}

      {loading && conversations.length === 0 ? (
        <div className="space-y-1.5 px-1" aria-label={t('common.loadingChats')}>
          {Array.from({ length: 5 }, (_, index) => (
            <div key={index} className="rounded-xl bg-elevated/[0.06] px-3 py-3">
              <div className="h-3 w-3/4 animate-pulse rounded bg-elevated/10" />
              <div className="mt-2 h-2.5 w-1/2 animate-pulse rounded bg-elevated/[0.06]" />
            </div>
          ))}
        </div>
      ) : conversations.length === 0 && !error ? (
        <EmptyState
          compact
          icon={hasActiveFilters ? <SearchIcon /> : <SparklesIcon />}
          title={hasActiveFilters ? t('filters.noResultsTitle') : t('filters.noChatsTitle')}
          description={
            hasActiveFilters ? t('filters.noResultsText') : t('filters.noChatsText')
          }
          action={
            hasActiveFilters ? (
              <Button size="sm" variant="secondary" onClick={onResetFilters}>
                {t('filters.resetFilters')}
              </Button>
            ) : null
          }
        />
      ) : (
        <nav aria-label={t('common.chatList')} className="space-y-1">
          {conversations.map((conversation) => (
            <ConversationItem
              key={conversation.id}
              conversation={conversation}
              origin={conversationOrigin(conversation, presets, userPresets)}
              onNavigate={onNavigate}
            />
          ))}
          {loading ? (
            <div className="flex justify-center py-2">
              <Spinner size="sm" label={t('common.loadingChats')} />
            </div>
          ) : null}
        </nav>
      )}
    </>
  )
}
