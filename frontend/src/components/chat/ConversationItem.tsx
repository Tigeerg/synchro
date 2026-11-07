import { useTranslation } from 'react-i18next'
import { NavLink } from 'react-router-dom'
import type { Conversation } from '../../api/types'
import { cn } from '../../lib/cn'
import { conversationOrigin, type ConversationOrigin } from '../../lib/conversations'
import { messagesLabel, formatRelativeDate } from '../../lib/format'
import { ArchiveIcon, FolderIcon, PinIcon, SparklesIcon } from '../ui/Icons'

interface ConversationItemProps {
  conversation: Conversation
  origin?: ConversationOrigin | null
  onNavigate?: () => void
}

export function ConversationItem({
  conversation,
  origin,
  onNavigate,
}: ConversationItemProps): JSX.Element {
  const { t } = useTranslation()
  // Callers with the preset catalog pass a resolved label; the fallback still
  // keeps project chats and raw preset keys visible elsewhere.
  const resolvedOrigin = origin === undefined ? conversationOrigin(conversation, []) : origin

  return (
    <NavLink
      to={`/c/${conversation.id}`}
      onClick={onNavigate}
      className={({ isActive }) =>
        cn(
          'block rounded-xl border px-3 py-2.5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
          isActive
            ? 'border-accent/25 bg-accent/[0.08]'
            : 'border-transparent hover:border-line hover:bg-elevated/[0.07]',
          conversation.archived && !isActive && 'opacity-70',
        )
      }
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-sm font-medium text-content">
              {conversation.title || t('common.untitled')}
            </span>
            {conversation.pinned ? (
              <PinIcon
                className="h-3.5 w-3.5 shrink-0 text-accent-soft"
                aria-label={t('chat.pinnedBadge')}
              />
            ) : null}
            {conversation.archived ? (
              <ArchiveIcon
                className="h-3.5 w-3.5 shrink-0 text-content-muted"
                aria-label={t('chat.archivedBadge')}
              />
            ) : null}
          </div>
          <div className="mt-1 flex items-center gap-1.5 text-[11px] text-content-muted">
            <span className="truncate">{conversation.model}</span>
            <span aria-hidden="true">·</span>
            <span className="shrink-0">{messagesLabel(conversation.message_count)}</span>
            <span aria-hidden="true">·</span>
            <span className="shrink-0">{formatRelativeDate(conversation.updated_at)}</span>
          </div>
          {resolvedOrigin ? (
            <div
              className={cn(
                'mt-1 flex items-center gap-1 text-[10px]',
                resolvedOrigin.kind === 'project' ? 'text-accent-soft/80' : 'text-mint/80',
              )}
            >
              {resolvedOrigin.kind === 'project' ? (
                <FolderIcon className="h-3 w-3 shrink-0" />
              ) : (
                <SparklesIcon className="h-3 w-3 shrink-0" />
              )}
              <span className="truncate">{resolvedOrigin.label}</span>
            </div>
          ) : null}
        </div>
      </div>
    </NavLink>
  )
}
