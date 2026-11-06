import { useEffect, useRef, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { cn } from '../../lib/cn'
import { MAX_MESSAGE_LENGTH } from '../../lib/constants'
import { Button } from '../ui/Button'
import { MicIcon, SendIcon, StopIcon } from '../ui/Icons'

interface ComposerProps {
  value: string
  onChange: (value: string) => void
  onSend: () => void
  onStop: () => void
  streaming: boolean
  disabled?: boolean
  micVisible?: boolean
  micSupported?: boolean
  listening?: boolean
  micError?: string | null
  onToggleMic?: () => void
}

const MAX_TEXTAREA_HEIGHT = 200

export function Composer({
  value,
  onChange,
  onSend,
  onStop,
  streaming,
  disabled = false,
  micVisible = false,
  micSupported = false,
  listening = false,
  micError = null,
  onToggleMic,
}: ComposerProps): JSX.Element {
  const { t } = useTranslation()
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const canSend = Boolean(value.trim()) && !streaming && !disabled
  const micLabel = !micSupported
    ? t('flow.voice.micUnsupported')
    : listening
      ? t('flow.voice.micStop')
      : t('flow.voice.micStart')

  useEffect(() => {
    const textarea = textareaRef.current
    if (!textarea) {
      return
    }
    textarea.style.height = 'auto'
    textarea.style.height = `${Math.min(textarea.scrollHeight, MAX_TEXTAREA_HEIGHT)}px`
  }, [value])

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>): void {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) {
      return
    }
    event.preventDefault()
    if (canSend) {
      onSend()
    }
  }

  return (
    <div className="border-t border-white/[0.06] bg-gradient-to-t from-ink-950 via-ink-950/95 to-ink-950/70">
      <form
        className="mx-auto w-full max-w-3xl px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3 sm:px-6"
        onSubmit={(event) => {
          event.preventDefault()
          if (canSend) {
            onSend()
          }
        }}
      >
        {micError ? (
          <p
            role="alert"
            className="mb-2 rounded-xl border border-amber-400/20 bg-amber-400/10 px-3 py-2 text-xs leading-5 text-amber-100"
          >
            {micError}
          </p>
        ) : null}
        <div className="rounded-2xl border border-white/[0.09] bg-ink-900/90 p-1.5 shadow-[0_18px_50px_-30px_rgba(0,0,0,0.9)] transition-colors focus-within:border-accent/40">
          <label htmlFor="composer" className="sr-only">
            {t('composer.label')}
          </label>
          <textarea
            id="composer"
            ref={textareaRef}
            value={value}
            onChange={(event) => onChange(event.target.value)}
            onKeyDown={handleKeyDown}
            rows={1}
            maxLength={MAX_MESSAGE_LENGTH}
            disabled={streaming || disabled}
            placeholder={
              streaming ? t('composer.streamingPlaceholder') : t('composer.placeholder')
            }
            className="max-h-[200px] min-h-[44px] w-full resize-none bg-transparent px-3 py-2.5 text-[15px] leading-6 text-slate-100 placeholder:text-slate-500 focus:outline-none disabled:cursor-not-allowed"
          />
          <div className="flex items-center justify-between gap-2 px-1 pb-0.5">
            <div className="flex min-w-0 items-center gap-1">
              {micVisible && onToggleMic ? (
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={onToggleMic}
                  disabled={!micSupported || streaming || disabled}
                  aria-pressed={listening}
                  aria-label={micLabel}
                  title={micLabel}
                  className={cn(
                    'h-8 w-8 shrink-0 rounded-lg',
                    listening && 'bg-amber-400/10 text-amber-200',
                  )}
                >
                  <MicIcon className={cn('h-4 w-4', listening && 'animate-pulse')} />
                </Button>
              ) : null}
              <p className="hidden px-2 text-[11px] text-slate-500 sm:block" aria-live="polite">
                {listening
                  ? t('flow.voice.listening')
                  : streaming
                    ? t('composer.typing')
                    : t('composer.hint')}
              </p>
              <p className="px-2 text-[11px] text-slate-500 sm:hidden" aria-live="polite">
                {listening
                  ? t('flow.voice.listeningShort')
                  : streaming
                    ? t('composer.typingShort')
                    : ''}
              </p>
            </div>
            {streaming ? (
              <Button
                variant="danger"
                size="sm"
                onClick={onStop}
                icon={<StopIcon className="h-3.5 w-3.5" />}
                aria-label={t('composer.stopAria')}
                className="rounded-xl"
              >
                {t('composer.stop')}
              </Button>
            ) : (
              <Button
                type="submit"
                variant="primary"
                size="sm"
                disabled={!canSend}
                aria-label={t('composer.sendAria')}
                className="h-9 w-9 rounded-xl p-0"
              >
                <SendIcon className="h-4 w-4" />
              </Button>
            )}
          </div>
        </div>
      </form>
    </div>
  )
}
