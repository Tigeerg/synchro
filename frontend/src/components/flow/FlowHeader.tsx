import { useTranslation } from 'react-i18next'
import type { ConversationContext } from '../../api/types'
import { cn } from '../../lib/cn'
import { ContextUsageIndicator } from '../chat/ContextUsageIndicator'
import { Button } from '../ui/Button'
import {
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
  streaming: boolean
  /** Context-window fill shown in the header; null hides the indicator. */
  context?: ConversationContext | null
  notesOpen: boolean
  onOpenNotes: () => void
  onRequestReset: () => void
  onOpenSettings: () => void
  onOpenSidebar: () => void
  voiceSupported: boolean
  speechEnabled: boolean
  speaking: boolean
  onToggleSpeech: () => void
  onStopSpeaking: () => void
}

export function FlowHeader({
  streaming,
  context,
  notesOpen,
  onOpenNotes,
  onRequestReset,
  onOpenSettings,
  onOpenSidebar,
  voiceSupported,
  speechEnabled,
  speaking,
  onToggleSpeech,
  onStopSpeaking,
}: FlowHeaderProps): JSX.Element {
  const { t } = useTranslation()

  const speechLabel = !voiceSupported
    ? t('flow.voice.unsupported')
    : speechEnabled
      ? t('flow.voice.disable')
      : t('flow.voice.enable')

  return (
    <header className="shrink-0 border-b border-line bg-surface/95 lg:bg-surface/55 lg:backdrop-blur-xl">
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
          {context ? <ContextUsageIndicator context={context} /> : null}
          {streaming ? (
            <span className="mr-1 inline-flex shrink-0 items-center gap-1.5 text-[11px] text-accent-soft">
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-accent" />
              {t('chat.replying')}
            </span>
          ) : null}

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
            onClick={onOpenNotes}
            aria-expanded={notesOpen}
            aria-label={t('flow.notesOpen')}
            title={t('flow.notesOpen')}
            className={cn(notesOpen && 'bg-accent/10 text-accent-soft')}
          >
            <BookIcon />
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

      <span className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {speaking ? t('flow.voice.speaking') : ''}
      </span>
    </header>
  )
}
