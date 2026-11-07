import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { cn } from '../../lib/cn'
import { CheckIcon, CopyIcon } from './Icons'

interface CopyButtonProps {
  text: string
  label?: string
  copiedLabel?: string
  className?: string
  showLabel?: boolean
}

export function CopyButton({
  text,
  label,
  copiedLabel,
  className,
  showLabel = false,
}: CopyButtonProps): JSX.Element {
  const { t } = useTranslation()
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')
  const timerRef = useRef<number | null>(null)

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current)
      }
    }
  }, [])

  async function handleCopy(): Promise<void> {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error('Clipboard API is unavailable')
      }
      await navigator.clipboard.writeText(text)
      setState('copied')
    } catch {
      setState('failed')
    }
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current)
    }
    timerRef.current = window.setTimeout(() => setState('idle'), 2200)
  }

  const currentLabel =
    state === 'copied'
      ? copiedLabel ?? t('common.copied')
      : state === 'failed'
        ? t('common.copyManually')
        : label ?? t('common.copy')

  return (
    <button
      type="button"
      onClick={() => void handleCopy()}
      className={cn(
        'inline-flex h-9 items-center justify-center gap-2 rounded-xl border border-line bg-elevated/[0.08] px-3 text-sm text-content transition-colors hover:bg-elevated/[0.12] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
        !showLabel && 'w-9 px-0',
        className,
      )}
      aria-label={currentLabel}
      title={currentLabel}
    >
      {state === 'copied' ? <CheckIcon className="h-4 w-4 text-mint" /> : <CopyIcon className="h-4 w-4" />}
      {showLabel ? <span aria-live="polite">{currentLabel}</span> : <span className="sr-only">{currentLabel}</span>}
    </button>
  )
}
