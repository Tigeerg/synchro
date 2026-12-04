import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type {
  Conversation,
  ConversationContext,
  ConversationUsage,
  UpdateConversationRequest,
} from '../../api/types'
import { usageCompactLabel, usageDetailLabel, imageUsageCompactLabel, imageUsageDetailLabel } from '../../lib/usage'
import { Button } from '../ui/Button'
import { GlobeIcon, FolderIcon, ImageIcon, MenuIcon, SettingsIcon } from '../ui/Icons'
import { ChatActionsMenu } from './ChatActionsMenu'
import { ContextUsageIndicator } from './ContextUsageIndicator'
import { EditableTitle } from './EditableTitle'

interface ChatHeaderProps {
  conversation: Conversation
  usage?: ConversationUsage | null
  /** Context-window fill shown next to the usage; null hides the indicator. */
  context?: ConversationContext | null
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
  /** Toggles the right-side files panel (project tree or chat attachments). */
  onToggleFiles?: () => void
  /** Whether the files panel is currently open, for aria-expanded. */
  filesOpen?: boolean
  /**
   * Optional slot rendered in the actions row (e.g. the scheduled-prompt
   * launcher). Kept as a prop so the header stays free of feature wiring.
   */
  automations?: ReactNode
}

export function ChatHeader({
  conversation,
  usage,
  context,
  onOpenProject,
  onOpenSettings,
  onOpenSidebar,
  onPatch,
  onExport,
  onRequestDelete,
  onOpenSplit,
  canSplit = false,
  splitOpen = false,
  onToggleFiles,
  filesOpen = false,
  automations,
}: ChatHeaderProps): JSX.Element {
  const { t } = useTranslation()
  const usageLabel = usage ? usageCompactLabel(usage) : null
  const usageDetail = usage ? usageDetailLabel(usage) : null
  const imageUsageLabel = usage ? imageUsageCompactLabel(usage) : null
  const imageUsageDetail = usage ? imageUsageDetailLabel(usage) : null

  return (
    <header className="relative z-30 shrink-0 border-b border-line bg-surface/95 lg:bg-surface/55 lg:backdrop-blur-xl">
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
              variant={splitOpen ? 'secondary' : 'ghost'}
              size="sm"
              onClick={onOpenSplit}
              aria-expanded={splitOpen}
              aria-pressed={splitOpen}
              aria-label={splitOpen ? t('chat.splitClose') : t('chat.splitOpen')}
              title={splitOpen ? t('chat.splitClose') : t('chat.splitOpen')}
              className="hidden h-9 shrink-0 px-2.5 text-xs xl:inline-flex"
            >
              {splitOpen ? t('chat.splitClose') : t('chat.splitOpen')}
            </Button>
          ) : null}
          {onToggleFiles ? (
            <Button
              variant="ghost"
              size="sm"
              className="shrink-0"
              onClick={onToggleFiles}
              aria-expanded={filesOpen}
              aria-label={t('chat.filesButton')}
              title={t('chat.filesButton')}
              icon={<FolderIcon className="h-4 w-4" />}
            >
              {t('chat.filesButton')}
            </Button>
          ) : null}
          {context ? <ContextUsageIndicator context={context} /> : null}
          {automations}
          {usageLabel ? (
            <span
              title={usageDetail ?? undefined}
              aria-label={usageDetail ?? usageLabel}
              className="hidden shrink-0 items-center gap-1 px-1 py-1 text-[11px] text-content-muted sm:inline-flex"
            >
              <GlobeIcon className="h-3.5 w-3.5" />
              <span className="tabular-nums">{usageLabel}</span>
            </span>
          ) : null}
          {imageUsageLabel && imageUsageDetail ? (
            <span
              title={imageUsageDetail}
              aria-label={imageUsageDetail}
              className="hidden shrink-0 items-center gap-1 px-1 py-1 text-[11px] text-content-muted sm:inline-flex"
            >
              <ImageIcon className="h-3.5 w-3.5" />
              <span className="tabular-nums">{imageUsageLabel}</span>
            </span>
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
