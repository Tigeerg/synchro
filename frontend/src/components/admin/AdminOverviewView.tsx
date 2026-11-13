import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { adminApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { AnalyticsResponse, DiagnosticsSnapshot, ProviderBillingSnapshot } from '../../api/types'
import { AdminProviderBillingCard } from './AdminProviderBillingCard'
import { Button } from '../ui/Button'
import { ActivityIcon, ChartIcon, RefreshIcon, UserIcon } from '../ui/Icons'
import {
  formatTokens,
  sortByCostDesc,
  sumTokens,
  userName,
} from '../../lib/analytics'
import {
  formatBytes,
} from '../../lib/diagnostics'
import { percentValue } from '../../lib/diagnosticsChart'
import {
  metricTone,
  toneBorderClass,
  toneLabelKey,
  toneTextClass,
  type MetricTone,
} from '../../lib/metricTone'
import { formatNumber, formatRub } from '../../lib/format'

const OVERVIEW_DAYS = 7
const TOP_LIMIT = 5

interface CardProps {
  label: string
  value: string
  hint?: string
}

function MetricCard({ label, value, hint }: CardProps): JSX.Element {
  return (
    <div className="rounded-2xl border border-line bg-elevated/[0.05] p-4">
      <p className="text-xs text-content-muted">{label}</p>
      <p className="mt-1 text-xl font-semibold tabular-nums text-content">{value}</p>
      {hint ? <p className="mt-0.5 text-[11px] text-content-muted">{hint}</p> : null}
    </div>
  )
}

interface HealthCardProps {
  label: string
  value: string
  percent: number
  kind: 'cpu' | 'memory' | 'disk'
}

function HealthCard({ label, value, percent, kind }: HealthCardProps): JSX.Element {
  const { t } = useTranslation()
  const tone: MetricTone = metricTone(percent, kind)
  return (
    <div className={`rounded-2xl border bg-elevated/[0.05] p-4 ${toneBorderClass(tone)}`}>
      <p className="text-xs text-content-muted">{label}</p>
      <div className="mt-1 flex items-baseline gap-2">
        <p className={`text-lg font-semibold tabular-nums ${toneTextClass(tone)}`}>{value}</p>
        <span className={`text-[11px] font-medium ${toneTextClass(tone)}`}>{t(toneLabelKey(tone))}</span>
      </div>
      <div
        role="progressbar"
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={label}
        className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-elevated/[0.08]"
      >
        <div
          className={`h-full rounded-full ${toneTextClass(tone).replace('text-', 'bg-')}`}
          style={{ width: `${Math.min(100, percent)}%` }}
        />
      </div>
    </div>
  )
}

/**
 * "Pullt" for the owner: a one-screen summary built from existing analytics and
 * diagnostics endpoints (no new backend). Composes metric cards, quick server
 * health, container status and top consumers.
 */
export function AdminOverviewView(): JSX.Element {
  const { t } = useTranslation()
  const [analytics, setAnalytics] = useState<AnalyticsResponse | null>(null)
  const [snap, setSnap] = useState<DiagnosticsSnapshot | null>(null)
  const [billing, setBilling] = useState<ProviderBillingSnapshot | null>(null)
  const [billingUnavailable, setBillingUnavailable] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async (): Promise<void> => {
    setLoading(true)
    setError(null)
    // The provider spend ("facts") is fetched independently: a failure there
    // must not take down the whole overview — we quietly fall back to our
    // estimate for the cost card.
    const billingPromise = adminApi.providerBilling
      .refresh({ period: '7d', group_by: 'day,model' })
      .then((result) => {
        setBilling(result)
        setBillingUnavailable(false)
      })
      .catch(() => {
        setBillingUnavailable(true)
      })
    try {
      const [analyticsResult, diagnosticsResult] = await Promise.all([
        adminApi.analytics({ days: OVERVIEW_DAYS }),
        adminApi.diagnostics(),
      ])
      setAnalytics(analyticsResult)
      setSnap(diagnosticsResult)
    } catch (reason: unknown) {
      setError(toUserMessage(reason))
    } finally {
      setLoading(false)
    }
    await billingPromise
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const totals = analytics?.totals

  const runningContainers = snap
    ? snap.containers.filter((c) => c.state?.toLowerCase() === 'running').length
    : 0
  const containerCount = snap?.containers.length ?? 0

  const topModels = analytics ? sortByCostDesc(analytics.models, (m) => m.cost_rub, (m) => m.model).slice(0, TOP_LIMIT) : []
  const topUsers = analytics ? sortByCostDesc(analytics.users, (u) => u.cost_rub, (u) => userName(u.email, u.display_name)).slice(0, TOP_LIMIT) : []

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-4xl space-y-4 px-3 py-5 sm:px-6 sm:py-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-content">{t('admin.panel.overview.title')}</h2>
            <p className="mt-1 text-sm text-content-muted">{t('admin.panel.overview.description')}</p>
          </div>
          <Button variant="secondary" size="sm" onClick={() => void load()} aria-label={t('admin.panel.refresh')} title={t('admin.panel.refresh')}>
            <RefreshIcon className="h-4 w-4" />
            <span className="hidden sm:inline">{t('admin.panel.refresh')}</span>
          </Button>
        </div>

        {loading && totals == null && snap == null ? (
          <p className="py-8 text-center text-sm text-content-muted" role="status">{t('admin.panel.loading')}</p>
        ) : error ? (
          <div role="alert" className="rounded-2xl border border-red-500/20 bg-red-500/5 p-4 text-sm text-red-200">
            <p className="font-medium">{t('admin.panel.errorTitle')}</p>
            <p className="mt-1 text-sm">{error}</p>
          </div>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <MetricCard
                label={t('admin.panel.overview.users')}
                value={formatNumber(analytics?.users.length ?? 0)}
                hint={totals ? t('admin.panel.overview.activeUsers', { count: formatNumber(totals.users) }) : undefined}
              />
              <MetricCard
                label={t('admin.panel.overview.cost')}
                value={billing ? formatRub(billing.cost_rub) : formatRub(totals?.cost_rub ?? 0)}
                hint={
                  billing
                    ? t('admin.panel.overview.ourEstimateHint', {
                        value: formatRub(totals?.cost_rub ?? 0),
                      })
                    : billingUnavailable
                      ? t('admin.panel.overview.estimateHint')
                      : undefined
                }
              />
              <MetricCard
                label={t('admin.panel.overview.tokens')}
                value={formatTokens(sumTokens(totals?.input_tokens ?? 0, totals?.output_tokens ?? 0))}
              />
              <MetricCard label={t('admin.panel.overview.messages')} value={formatNumber(totals?.messages ?? 0)} />
            </div>

            <section aria-labelledby="overview-health" className="rounded-2xl border border-line bg-elevated/[0.05] p-4">
              <div className="flex items-center gap-2">
                <ActivityIcon className="h-4 w-4 text-accent-soft" />
                <h3 id="overview-health" className="text-sm font-semibold text-content">{t('admin.panel.overview.health')}</h3>
              </div>
              {snap ? (
                <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <HealthCard
                    label={t('admin.panel.overview.cpu')}
                    value={`${formatNumber(snap.host.cpu_percent)}%`}
                    percent={snap.host.cpu_percent}
                    kind="cpu"
                  />
                  <HealthCard
                    label={t('admin.panel.overview.memory')}
                    value={formatBytes(snap.host.memory.used_bytes)}
                    percent={percentValue(snap.host.memory.used_bytes, snap.host.memory.total_bytes)}
                    kind="memory"
                  />
                  <HealthCard
                    label={t('admin.panel.overview.disk')}
                    value={formatBytes(snap.host.disk.used_bytes)}
                    percent={percentValue(snap.host.disk.used_bytes, snap.host.disk.total_bytes)}
                    kind="disk"
                  />
                </div>
              ) : (
                <p className="mt-3 text-sm text-content-muted">{t('admin.panel.overview.healthEmpty')}</p>
              )}
            </section>

            <section aria-labelledby="overview-containers" className="rounded-2xl border border-line bg-elevated/[0.05] p-4">
              <h3 id="overview-containers" className="text-sm font-semibold text-content">{t('admin.panel.overview.containers')}</h3>
              {snap && containerCount > 0 ? (
                <>
                  <p className="mt-1 text-sm text-content-muted">
                    {t('admin.panel.overview.containersRunning', {
                      running: formatNumber(runningContainers),
                      total: formatNumber(containerCount),
                    })}
                  </p>
                  <ul className="mt-3 flex flex-wrap gap-2">
                    {snap.containers.map((container) => {
                      const running = container.state?.toLowerCase() === 'running'
                      return (
                        <li
                          key={container.name}
                          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs ${
                            running ? 'border-emerald-500/40 text-emerald-400' : 'border-red-500/40 text-red-400'
                          }`}
                        >
                          <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${running ? 'bg-emerald-400' : 'bg-red-400'}`} />
                          {container.name}
                        </li>
                      )
                    })}
                  </ul>
                </>
              ) : (
                <p className="mt-3 text-sm text-content-muted">{t('admin.panel.overview.containersEmpty')}</p>
              )}
            </section>

            <AdminProviderBillingCard />

            <div className="grid gap-3 sm:grid-cols-2">
              <section aria-labelledby="overview-top-models" className="rounded-2xl border border-line bg-elevated/[0.05]">
                <div className="flex items-center gap-2 border-b border-line px-4 py-3">
                  <ChartIcon className="h-4 w-4 text-accent-soft" />
                  <h3 id="overview-top-models" className="text-sm font-semibold text-content">{t('admin.panel.overview.topModels')}</h3>
                </div>
                {topModels.length === 0 ? (
                  <p className="px-4 py-5 text-sm text-content-muted">{t('admin.panel.overview.noData')}</p>
                ) : (
                  <ol className="divide-y divide-line">
                    {topModels.map((model) => (
                      <li key={model.model} className="flex items-center justify-between gap-3 px-4 py-2.5">
                        <span className="min-w-0 truncate text-sm font-medium text-content">{model.model || 'unknown'}</span>
                        <span className="shrink-0 text-right text-sm tabular-nums text-content">
                          {formatRub(model.cost_rub)}
                        </span>
                      </li>
                    ))}
                  </ol>
                )}
              </section>

              <section aria-labelledby="overview-top-users" className="rounded-2xl border border-line bg-elevated/[0.05]">
                <div className="flex items-center gap-2 border-b border-line px-4 py-3">
                  <UserIcon className="h-4 w-4 text-accent-soft" />
                  <h3 id="overview-top-users" className="text-sm font-semibold text-content">{t('admin.panel.overview.topUsers')}</h3>
                </div>
                {topUsers.length === 0 ? (
                  <p className="px-4 py-5 text-sm text-content-muted">{t('admin.panel.overview.noData')}</p>
                ) : (
                  <ol className="divide-y divide-line">
                    {topUsers.map((user) => (
                      <li key={user.user_id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                        <span className="min-w-0">
                          <span className="block truncate text-sm font-medium text-content">
                            {userName(user.email, user.display_name)}
                          </span>
                          <span className="block truncate text-xs text-content-muted">{user.email}</span>
                        </span>
                        <span className="shrink-0 text-right text-sm tabular-nums text-content">
                          {formatRub(user.cost_rub)}
                        </span>
                      </li>
                    ))}
                  </ol>
                )}
              </section>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
