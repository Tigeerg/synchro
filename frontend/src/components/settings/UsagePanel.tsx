import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { usageApi } from '../../api/endpoints'
import { isAbortError, toUserMessage } from '../../api/errors'
import type { UsageSummary } from '../../api/types'
import { formatNumber, formatRub } from '../../lib/format'
import { Button } from '../ui/Button'
import { AlertIcon, RefreshIcon } from '../ui/Icons'

interface UsageCards {
  input: string
  output: string
  cost: string
  messages: string
  imageGeneration: string
  tts: string | null
  stt: string | null
}

export function UsagePanel(): JSX.Element {
  const { t } = useTranslation()
  const [usage, setUsage] = useState<UsageSummary | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    setLoading(true)
    setError(null)
    try {
      const data = await usageApi.summary(signal)
      setUsage(data)
    } catch (caught) {
      if (!isAbortError(caught)) {
        setError(toUserMessage(caught))
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load])

  const cards: UsageCards = {
    input: usage ? formatNumber(usage.input_tokens) : '—',
    output: usage ? formatNumber(usage.output_tokens) : '—',
    cost: usage ? formatRub(usage.cost_rub) : '—',
    messages: usage ? formatNumber(usage.messages) : '—',
    imageGeneration: usage
      ? `${formatNumber(usage.image_count)} · ${formatRub(usage.image_cost_rub)}`
      : '—',
    tts:
      usage && (usage.tts_characters ?? 0) > 0
        ? t('usage.ttsValue', {
            count: formatNumber(usage.tts_characters ?? 0),
            cost: formatRub(usage.tts_cost_rub ?? 0),
          })
        : null,
    stt:
      usage && (usage.stt_seconds ?? 0) > 0
        ? t('usage.sttValue', {
            count: formatNumber(usage.stt_seconds ?? 0),
            cost: formatRub(usage.stt_cost_rub ?? 0),
          })
        : null,
  }

  const speechCards: { label: string; value: string }[] = []
  if (cards.tts != null) {
    speechCards.push({ label: t('usage.tts'), value: cards.tts })
  }
  if (cards.stt != null) {
    speechCards.push({ label: t('usage.stt'), value: cards.stt })
  }

  return (
    <section aria-labelledby="usage-title" className="rounded-2xl border border-line bg-elevated/[0.05] p-5">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 id="usage-title" className="text-sm font-semibold text-content">
            {t('usage.title')}
          </h2>
          <p className="mt-1 text-xs text-content-muted">{t('usage.subtitle')}</p>
        </div>
        <Button
          variant="ghost"
          size="icon"
          onClick={() => void load()}
          aria-label={t('usage.refreshAria')}
          title={t('usage.refresh')}
        >
          <RefreshIcon />
        </Button>
      </div>

      {error ? (
        <div
          role="alert"
          className="mt-4 flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}

      <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        {[
          { label: t('usage.inputTokens'), value: cards.input },
          { label: t('usage.outputTokens'), value: cards.output },
          { label: t('usage.cost'), value: cards.cost },
          { label: t('usage.messages'), value: cards.messages },
          { label: t('usage.imageGeneration'), value: cards.imageGeneration },
        ].map((card) => (
          <div key={card.label} className="rounded-xl border border-line bg-app/40 p-3">
            <p className="text-[11px] leading-4 text-content-muted">{card.label}</p>
            <p className="mt-1.5 text-lg font-semibold tabular-nums text-content">
              {loading && !usage ? (
                <span className="inline-block h-6 w-16 animate-pulse rounded bg-elevated/[0.07]" />
              ) : (
                card.value
              )}
            </p>
          </div>
        ))}
      </div>

      {speechCards.length > 0 ? (
        <div className="mt-2.5 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          {speechCards.map((card) => (
            <div key={card.label} className="rounded-xl border border-line bg-app/40 p-3">
              <p className="text-[11px] leading-4 text-content-muted">{card.label}</p>
              <p className="mt-1.5 text-lg font-semibold tabular-nums text-content">{card.value}</p>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  )
}
