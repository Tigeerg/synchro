import { useTranslation } from 'react-i18next'
import type { Conversation, ConversationUsage, UpdateConversationRequest } from '../../api/types'
import { usageCompactLabel, usageDetailLabel } from '../../lib/usage'
import { Button } from '../ui/Button'
import { GlobeIcon, MenuIcon, SettingsIcon } from '../ui/Icons'
import { ChatActionsMenu } from './ChatActionsMenu'
import { EditableTitle } from './EditableTitle'

interface ChatHeaderProps {
  conversation: Conversation
  usage?: ConversationUsage | null
  onOpenProject: () => void
  onOpenSettings: () => void
  onOpenSidebar: () => void
  onPatch: (patch: UpdateConversationRequest) => Promise<boolean>
  onExport: () => void
  onRequestDelete: () => void
  /** Opens the side-by-side second chat panel (xl+ screens only). */
  onOpenSplit?: () => void
  /** Whether another chat is available to show in the split panel. */
  canSplit?: boolean
  /** Whether the split panel is currently open, for aria-expanded. */
  splitOpen?: boolean
}

export function ChatHeader({
  conversation,
  usage,
  onOpenProject,
  onOpenSettings,
  onOpenSidebar,
  onPatch,
  onExport,
  onRequestDelete,
  onOpenSplit,
  canSplit = false,
  splitOpen = false,
}: ChatHeaderProps): JSX.Element {
  const { t } = useTranslation()
  const usageLabel = usage ? usageCompactLabel(usage) : null
  const usageDetail = usage ? usageDetailLabel(usage) : null

  return (
    <header className="relative z-30 shrink-0 border-b border-line bg-surface/55 backdrop-blur-xl">
      <div className="flex items-center gap-1.5 px-2.5 py-2 sm:gap-2 sm:px-4">
        <Button
          variant="ghost"
          size="icon"
          className="shrink-0 lg:hidden"
          onClick={onOpenSidebar}
          aria-label={t('common.openChats')}
        >
          <MenuIcon />
        </Button>

        <EditableTitle title={conversation.title} onSave={(title) => onPatch({ title })} />

        <div className="ml-auto flex shrink-0 items-center gap-2">
          {canSplit && onOpenSplit ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={onOpenSplit}
              aria-expanded={splitOpen}
              aria-label={t('chat.splitOpen')}
              title={t('chat.splitOpen')}
              className="hidden h-9 shrink-0 px-2.5 text-xs xl:inline-flex"
            >
              {t('chat.splitOpen')}
            </Button>
          ) : null}
          {usageLabel ? (
            <button
              type="button"
              onClick={onOpenSettings}
              title={usageDetail ?? undefined}
              aria-label={usageDetail ?? usageLabel}
              className="hidden shrink-0 items-center gap-1 rounded-lg border border-line bg-elevated/[0.06] px-2 py-1 text-[11px] text-content-muted transition-colors hover:bg-elevated/[0.1] hover:text-content sm:inline-flex"
            >
              <GlobeIcon className="h-3.5 w-3.5" />
              <span className="tabular-nums">{usageLabel}</span>
            </button>
          ) : null}
          <Button
            variant="ghost"
            size="icon"
            className="shrink-0"
            onClick={onOpenSettings}
            aria-label={t('chat.settingsAria')}
            aria-haspopup="dialog"
            title={t('chat.settingsTitle')}
          >
            <SettingsIcon />
          </Button>

          <ChatActionsMenu
            conversation={conversation}
            onOpenProject={onOpenProject}
            onExport={onExport}
            onRequestDelete={onRequestDelete}
          />
        </div>
      </div>
    </header>
  )
}
