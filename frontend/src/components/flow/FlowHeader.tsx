import { useTranslation } from 'react-i18next'
import type { Conversation } from '../../api/types'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import {
  ArrowUpRightIcon,
  BookIcon,
  FlowIcon,
  MenuIcon,
  RefreshIcon,
  SettingsIcon,
  SpeakerIcon,
  SpeakerOffIcon,
  StopIcon,
} from '../ui/Icons'

interface FlowHeaderProps {
  conversation: Conversation
  streaming: boolean
  notesOpen: boolean
  onOpenNotes: () => void
  onRequestReset: () => void
  onOpenPromote: () => void
  onOpenSettings: () => void
  onOpenSidebar: () => void
  voiceSupported: boolean
  speechEnabled: boolean
  speaking: boolean
  onToggleSpeech: () => void
  onStopSpeaking: () => void
}

export function FlowHeader({
  conversation,
  streaming,
  notesOpen,
  onOpenNotes,
  onRequestReset,
  onOpenPromote,
  onOpenSettings,
  onOpenSidebar,
  voiceSupported,
  speechEnabled,
  speaking,
  onToggleSpeech,
  onStopSpeaking,
}: FlowHeaderProps): JSX.Element {
  const { t } = useTranslation()
  const canPromote = conversation.message_count > 0 && !streaming

  const speechLabel = !voiceSupported
    ? t('flow.voice.unsupported')
    : speechEnabled
      ? t('flow.voice.disable')
      : t('flow.voice.enable')

  return (
    <header className="shrink-0 border-b border-line bg-surface/55 backdrop-blur-xl">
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

        <div className="flex min-w-0 items-center gap-2">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-accent/25 bg-gradient-to-br from-accent/20 to-mint/10 text-accent-soft">
            <FlowIcon className="h-4 w-4" />
          </span>
          <div className="min-w-0">
            <h1 className="truncate text-sm font-semibold text-content">{t('flow.title')}</h1>
            <p className="hidden truncate text-[11px] text-content-muted sm:block">{t('flow.subtitle')}</p>
          </div>
        </div>

        <div className="ml-auto flex shrink-0 items-center gap-0.5">
          {speaking ? (
            <Button
              variant="ghost"
              size="icon"
              onClick={onStopSpeaking}
              aria-label={t('flow.voice.stop')}
              title={t('flow.voice.stop')}
              className="text-amber-200 hover:bg-amber-400/10"
            >
              <StopIcon />
            </Button>
          ) : null}

          <Button
            variant="ghost"
            size="icon"
            onClick={onToggleSpeech}
            disabled={!voiceSupported}
            aria-pressed={voiceSupported ? speechEnabled : undefined}
            aria-label={speechLabel}
            title={speechLabel}
            className={cn(speechEnabled && 'bg-accent/10 text-accent-soft')}
          >
            {voiceSupported ? <SpeakerIcon /> : <SpeakerOffIcon />}
          </Button>

          <Button
            variant="ghost"
            size="icon"
            onClick={onOpenSettings}
            aria-label={t('flow.settingsAria')}
            title={t('flow.settingsAria')}
            className="text-content-muted"
          >
            <SettingsIcon />
          </Button>

          <Button
            variant="ghost"
            size="icon"
            onClick={onRequestReset}
            disabled={streaming}
            aria-label={t('flow.reset')}
            title={t('flow.reset')}
            className="text-content-muted hover:bg-red-500/10 hover:text-red-300"
          >
            <RefreshIcon />
          </Button>
        </div>
      </div>

      <div className="flex items-center gap-1.5 overflow-x-auto px-3 pb-2 no-scrollbar sm:px-5">
        <Button
          variant="ghost"
          size="sm"
          onClick={onOpenNotes}
          aria-expanded={notesOpen}
          icon={<BookIcon className="h-3.5 w-3.5" />}
          className="h-8 shrink-0 px-2 text-xs"
        >
          {t('flow.notesOpen')}
        </Button>

        <Button
          variant="subtle"
          size="sm"
          onClick={onOpenPromote}
          disabled={!canPromote}
          icon={<ArrowUpRightIcon className="h-3.5 w-3.5" />}
          className="h-8 shrink-0 px-2 text-xs"
          title={canPromote ? t('flow.promote') : t('flow.promoteDisabled')}
        >
          {t('flow.promote')}
        </Button>

        {streaming ? (
          <span className="ml-auto inline-flex shrink-0 items-center gap-1.5 text-[11px] text-accent-soft">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
            {t('chat.replying')}
          </span>
        ) : null}

        <span
          className="sr-only"
          role="status"
          aria-live="polite"
          aria-atomic="true"
        >
          {speaking ? t('flow.voice.speaking') : ''}
        </span>
      </div>
    </header>
  )
}
