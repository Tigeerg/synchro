import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { adminApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { ProviderBillingSnapshot } from '../../api/types'
import { formatDateTime, formatNumber, formatRub } from '../../lib/format'
import { Button } from '../ui/Button'
import { AlertIcon, ChartIcon, RefreshIcon } from '../ui/Icons'

const TOP_LIMIT = 5
/** Refresh always pulls the same recent window and per-day+model slices. */
const REFRESH_PAYLOAD: { period: string; group_by: string } = Object.freeze({
  period: '30d',
  group_by: 'day,model',
})

interface ModelCost {
  model: string
  cost: number
}

function rowModel(row: Record<string, unknown>): string {
  const raw = row['model'] ?? row['model_id'] ?? row['model_name']
  return typeof raw === 'string' && raw ? raw : 'unknown'
}

function rowCost(row: Record<string, unknown>): number {
  const raw = row['cost_rub'] ?? row['cost'] ?? row['amount_rub'] ?? 0
  const value = typeof raw === 'number' ? raw : Number(raw)
  return Number.isFinite(value) ? value : 0
}

function costRub(value: number | string): number {
  const numeric = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(numeric) ? numeric : 0
}

/** Aggregate day+model rows into the top models by cost. */
function topModels(snapshot: ProviderBillingSnapshot | null): ModelCost[] {
  if (!snapshot?.data) {
    return []
  }
  const byModel = new Map<string, number>()
  for (const row of snapshot.data) {
    const model = rowModel(row)
    const cost = rowCost(row)
    byModel.set(model, (byModel.get(model) ?? 0) + cost)
  }
  return [...byModel.entries()]
    .map(([model, cost]) => ({ model, cost }))
    .sort((a, b) => b.cost - a.cost)
    .slice(0, TOP_LIMIT)
}

/**
 * Compact owner card showing the provider's ACTUAL spend (facts pulled from the
 * owner's AITunnel account), distinct from our internal cost estimates.
 */
export function AdminProviderBillingCard(): JSX.Element {
  const { t } = useTranslation()
  const [snapshot, setSnapshot] = useState<ProviderBillingSnapshot | null>(null)
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const loadLatest = useCallback(async (): Promise<void> => {
    setLoading(true)
    setError(null)
    try {
      const result = await adminApi.providerBilling.list()
      const latest = result.items[0] ?? null
      setSnapshot(latest)
    } catch (reason: unknown) {
      setError(toUserMessage(reason))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadLatest()
  }, [loadLatest])

  async function handleRefresh(): Promise<void> {
    setRefreshing(true)
    setError(null)
    try {
      const result = await adminApi.providerBilling.refresh(REFRESH_PAYLOAD)
      setSnapshot(result)
    } catch (reason: unknown) {
      setError(toUserMessage(reason))
    } finally {
      setRefreshing(false)
    }
  }

  const periodLabel = snapshot
    ? snapshot.from_date && snapshot.to_date
      ? `${formatDateTime(snapshot.from_date)} – ${formatDateTime(snapshot.to_date)}`
      : snapshot.period_preset ?? ''
    : ''
  const models = topModels(snapshot)

  return (
    <section
      aria-labelledby="provider-billing-title"
      className="rounded-2xl border border-line bg-elevated/[0.05] p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <ChartIcon className="h-4 w-4 text-accent-soft" />
          <h3 id="provider-billing-title" className="text-sm font-semibold text-content">
            {t('admin.panel.overview.providerBilling.title')}
          </h3>
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => void handleRefresh()}
          loading={refreshing}
          aria-label={t('admin.panel.overview.providerBilling.refresh')}
        >
          <RefreshIcon className="h-4 w-4" />
          <span className="hidden sm:inline">{t('admin.panel.overview.providerBilling.refresh')}</span>
        </Button>
      </div>

      <p className="mt-1 text-xs text-content-muted">{t('admin.panel.overview.providerBilling.note')}</p>

      {error ? (
        <div
          role="alert"
          className="mt-3 flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/5 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : loading && snapshot == null ? (
        <p className="mt-4 text-sm text-content-muted" role="status">
          {t('admin.panel.overview.providerBilling.loading')}
        </p>
      ) : snapshot == null ? (
        <p className="mt-4 text-sm text-content-muted">
          {t('admin.panel.overview.providerBilling.empty')}
        </p>
      ) : (
        <>
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
            <div className="rounded-xl border border-line bg-elevated/[0.06] px-3 py-2">
              <p className="text-[11px] uppercase tracking-wide text-content-muted">
                {t('admin.panel.overview.providerBilling.cost')}
              </p>
              <p className="mt-0.5 text-lg font-semibold tabular-nums text-content">{formatRub(costRub(snapshot.cost_rub))}</p>
            </div>
            <div className="rounded-xl border border-line bg-elevated/[0.06] px-3 py-2">
              <p className="text-[11px] uppercase tracking-wide text-content-muted">
                {t('admin.panel.overview.providerBilling.requests')}
              </p>
              <p className="mt-0.5 text-lg font-semibold tabular-nums text-content">{formatNumber(snapshot.requests)}</p>
            </div>
          </div>

          {periodLabel ? (
            <p className="mt-2 text-xs text-content-muted">{periodLabel}</p>
          ) : null}

          {models.length > 0 ? (
            <div className="mt-3">
              <p className="text-xs text-content-muted">{t('admin.panel.overview.providerBilling.topModels')}</p>
              <ol className="mt-1 divide-y divide-line">
                {models.map((model) => (
                  <li key={model.model} className="flex items-center justify-between gap-3 py-1.5">
                    <span className="min-w-0 truncate text-sm text-content">{model.model}</span>
                    <span className="shrink-0 text-sm tabular-nums text-content">{formatRub(model.cost)}</span>
                  </li>
                ))}
              </ol>
            </div>
          ) : null}
        </>
      )}
    </section>
  )
}
