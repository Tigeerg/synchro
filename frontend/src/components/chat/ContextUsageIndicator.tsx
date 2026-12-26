import { useTranslation } from 'react-i18next'
import type { ConversationContext, ConversationContextParts } from '../../api/types'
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
const PART_KEYS: (keyof ConversationContextParts)[] = [
  'system',
  'memory',
  'recent',
  'attachments',
  'rules',
]

interface ContextUsageIndicatorProps {
  context: ConversationContext
}

/**
 * Context-fill indicator for the chat header (Step 2.6.8): a compact ring
 * beside `12K / 128K`. Clicking it opens a small "what the model sees" panel
 * with the server-provided per-part breakdown (system, memory, history,
 * attachments, project rules). Thresholds and tone follow the design system
 * and the numeric label is never colour-only.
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
    <details className="relative hidden shrink-0 sm:block">
      <summary
        title={tooltip}
        aria-label={ariaLabel}
        className="flex cursor-pointer list-none items-center gap-1.5 rounded-lg px-1 py-1 text-[11px] text-content-muted outline-none hover:bg-elevated/50 focus-visible:ring-2 focus-visible:ring-accent/40 [&::-webkit-details-marker]:hidden"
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
      </summary>
      <div
        role="group"
        aria-label={t('chat.contextPanelTitle')}
        className="absolute right-0 top-full z-50 mt-2 w-64 rounded-xl border border-line bg-surface p-3 text-left shadow-xl"
      >
        <p className="text-xs font-semibold text-content">
          {t('chat.contextPanelTitle')}
        </p>
        <p className="mt-1 text-[11px] leading-4 text-content-muted">
          {t('chat.contextEstimateNote')}
        </p>
        <dl className="mt-2 space-y-1.5">
          {PART_KEYS.map((key) => (
            <div
              key={key}
              className="flex items-center justify-between gap-3 text-[11px]"
            >
              <dt className="text-content-muted">{t(`chat.contextParts.${key}`)}</dt>
              <dd className="tabular-nums text-content">
                {formatTokens(Math.max(0, context.parts[key] ?? 0))}
              </dd>
            </div>
          ))}
        </dl>
        <div className="mt-2 flex items-center justify-between gap-3 border-t border-line pt-2 text-[11px] font-medium text-content">
          <span>{t('chat.contextTotal')}</span>
          <span className="tabular-nums">
            {usedLabel} / {limitLabel} ({percentLabel}%)
          </span>
        </div>
      </div>
    </details>
  )
}
