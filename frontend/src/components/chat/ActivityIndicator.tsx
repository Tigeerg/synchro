import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * "Still working" indicator for an in-flight reply: a pulsing dot, the current
 * phase (thinking / running a tool / writing) and elapsed seconds. It keeps
 * moving even while the model is silent on the wire, so the chat never looks
 * frozen.
 */
export function ActivityIndicator({
  active,
  label,
}: {
  active: boolean
  label: string
}): JSX.Element | null {
  const { t } = useTranslation()
  const [seconds, setSeconds] = useState(0)

  useEffect(() => {
    if (!active) {
      setSeconds(0)
      return
    }
    setSeconds(0)
    const timer = window.setInterval(() => {
      setSeconds((value) => value + 1)
    }, 1000)
    return () => window.clearInterval(timer)
  }, [active])

  if (!active) {
    return null
  }

  return (
    <div
      className="flex items-center gap-2 px-0.5 pb-1 text-xs text-content-muted"
      aria-live="polite"
    >
      <span className="relative flex h-2 w-2 shrink-0">
        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-accent-soft opacity-60" />
        <span className="relative inline-flex h-2 w-2 rounded-full bg-accent-soft" />
      </span>
      <span className="min-w-0 truncate">{label}</span>
      <span className="tabular-nums text-content-muted/70">
        {t('chat.activityElapsed', { seconds })}
      </span>
    </div>
  )
}
