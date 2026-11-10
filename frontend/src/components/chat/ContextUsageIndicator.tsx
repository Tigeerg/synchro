import { useTranslation } from 'react-i18next'
import type { ConversationContext } from '../../api/types'
import { cn } from '../../lib/cn'
import {
  contextPercent,
  contextTone,
  formatFillPercent,
  formatTokens,
  type ContextTone,
} from '../../lib/contextWindow'

const STROKE_TONE: Record<ContextTone, string> = {
  ok: 'text-mint',
  warn: 'text-warning',
  danger: 'text-danger',
}

const RING_RADIUS = 7.5
const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS

interface ContextUsageIndicatorProps {
  context: ConversationContext
}

/**
 * Compact context-fill indicator for the chat header (Step 2.6.8): a small SVG
 * ring beside `12K / 128K`. Colors follow the frozen thresholds (green < 60%,
 * amber 60–85%, red > 85%) using design-system tokens, and the label always
 * carries a numeric figure so the state is never colour-only. Renders nothing
 * when the limit is unusable — errors are handled by the parent (hide).
 */
export function ContextUsageIndicator({
  context,
}: ContextUsageIndicatorProps): JSX.Element | null {
  const { t } = useTranslation()

  const used = Math.max(0, context.used_tokens)
  const limit = context.limit_tokens > 0 ? context.limit_tokens : 0
  if (limit <= 0) {
    return null
  }

  const percent = contextPercent(used, limit)
  const tone = contextTone(percent)
  const usedLabel = formatTokens(used)
  const limitLabel = formatTokens(limit)
  const percentLabel = formatFillPercent(percent)
  const tooltip = t('chat.contextTooltip', {
    percent: percentLabel,
    used: usedLabel,
    limit: limitLabel,
  })
  const ariaLabel = t('chat.contextAria', {
    percent: percentLabel,
    used: usedLabel,
    limit: limitLabel,
  })
  const dashOffset = RING_CIRCUMFERENCE * (1 - percent / 100)

  return (
    <span
      title={tooltip}
      aria-label={ariaLabel}
      className="hidden shrink-0 items-center gap-1.5 px-1 text-[11px] text-content-muted sm:inline-flex"
    >
      <svg
        viewBox="0 0 18 18"
        aria-hidden="true"
        className={cn('h-[18px] w-[18px] -rotate-90', STROKE_TONE[tone])}
      >
        <circle
          cx="9"
          cy="9"
          r={RING_RADIUS}
          fill="none"
          strokeWidth="1.75"
          className="stroke-current opacity-20"
        />
        <circle
          cx="9"
          cy="9"
          r={RING_RADIUS}
          fill="none"
          strokeWidth="1.75"
          strokeDasharray={RING_CIRCUMFERENCE.toFixed(2)}
          strokeDashoffset={dashOffset.toFixed(2)}
          strokeLinecap="round"
          className="stroke-current transition-[stroke-dashoffset] duration-300"
        />
      </svg>
      <span className="tabular-nums">
        {usedLabel} / {limitLabel}
      </span>
    </span>
  )
}
