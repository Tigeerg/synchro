import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { adminApi } from '../api/endpoints'
import { normalizeError, toUserMessage } from '../api/errors'
import type { AnalyticsDaily, AnalyticsResponse } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { useShell } from '../components/layout/ShellContext'
import { QuotasSection } from '../components/diagnostics/QuotasSection'
import { Button } from '../components/ui/Button'
import { ActivityIcon, ChartIcon, ChevronLeftIcon, MenuIcon } from '../components/ui/Icons'
import { Tabs, tabPanelId } from '../components/ui/Tabs'
import {
  barRatio,
  canSeeOwnerAnalytics,
  formatTokens,
  sortByCostDesc,
  sumTokens,
  userName,
} from '../lib/analytics'
import { cn } from '../lib/cn'
import { formatDateTime, formatNumber, formatRub } from '../lib/format'

const TAB_KEYS = [
  { id: 'overview', key: 'analytics.tabs.overview' },
  { id: 'users', key: 'analytics.tabs.users' },
  { id: 'projects', key: 'analytics.tabs.projects' },
  { id: 'presets', key: 'analytics.tabs.presets' },
  { id: 'models', key: 'analytics.tabs.models' },
] as const
const TAB_IDS = TAB_KEYS.map((tab) => tab.id)
const DEFAULT_TAB = 'overview'

const PERIOD_OPTIONS: readonly { days: number; labelKey: string }[] = [
  { days: 7, labelKey: 'analytics.days7' },
  { days: 30, labelKey: 'analytics.days30' },
  { days: 90, labelKey: 'analytics.days90' },
  // `days: 0` means "all time" (no lower time bound) on the backend.
  { days: 0, labelKey: 'analytics.allTime' },
]
type Period = (typeof PERIOD_OPTIONS)[number]['days']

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

interface BarChartProps {
  items: readonly AnalyticsDaily[]
  title: string
  labelKey: 'dailyCost' | 'dailyMessages'
  getValue: (item: AnalyticsDaily) => number
  formatValue: (value: number) => string
}

function DailyBarChart({ items, title, labelKey, getValue, formatValue }: BarChartProps): JSX.Element {
  const { t } = useTranslation()
  const max = items.reduce((acc, item) => Math.max(acc, getValue(item)), 0)
  return (
    <div className="rounded-2xl border border-line bg-elevated/[0.05] p-4">
      <p className="text-sm font-semibold text-content">{title}</p>
      <div
        role="img"
        aria-label={t(`analytics.${labelKey}`)}
        className="mt-4 flex h-32 items-end gap-1"
      >
        {items.map((item) => (
          <div
            key={item.date}
            className="flex h-full flex-1 flex-col items-center justify-end gap-1"
          >
            <span
              className="w-full rounded-t bg-accent/70"
              style={{ height: `${barRatio(getValue(item), max) * 100}%` }}
              title={item.date}
            />
          </div>
        ))}
      </div>
      <div className="mt-2 flex items-center justify-between text-[11px] text-content-muted">
        <span>{formatValue(max)}</span>
        <span>{items.length > 0 ? items[items.length - 1].date : ''}</span>
      </div>
    </div>
  )
}

export function AdminAnalyticsPage(): JSX.Element {
  const { t } = useTranslation()
  const { user } = useAuth()
  const { openSidebar } = useShell()
  const [days, setDays] = useState<Period>(30)
  const [data, setData] = useState<AnalyticsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const isOwner = canSeeOwnerAnalytics(user)
  const [searchParams, setSearchParams] = useSearchParams()
  const [tab, setTab] = useState<string>(() => {
    const fromUrl = searchParams.get('tab')
    return fromUrl && (TAB_IDS as readonly string[]).includes(fromUrl) ? fromUrl : DEFAULT_TAB
  })

  function selectTab(next: string): void {
    setTab(next)
    setSearchParams(next === DEFAULT_TAB ? {} : { tab: next }, { replace: true })
  }

  useEffect(() => {
    if (!isOwner) {
      return
    }
    let cancelled = false
    setLoading(true)
    setError(null)

    adminApi
      .analytics({ days })
      .then((result) => {
        if (!cancelled) {
          setData(result)
          setLoading(false)
        }
      })
      .catch((reason: unknown) => {
        if (cancelled) {
          return
        }
        const normalized = normalizeError(reason)
        setError(normalized.status === 403 ? t('analytics.noAccessText') : toUserMessage(reason))
        setLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [days, isOwner, t])

  if (!isOwner) {
    return (
      <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 px-4">
        <ChartIcon className="h-10 w-10 text-content-muted" />
        <h1 className="text-lg font-semibold text-content">{t('analytics.noAccessTitle')}</h1>
        <p className="max-w-sm text-center text-sm text-content-muted">{t('analytics.noAccessText')}</p>
        <Link
          to="/"
          className="mt-2 rounded-xl px-4 py-2 text-sm text-accent-soft hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {t('analytics.backToChats')}
        </Link>
      </div>
    )
  }

  const totals = data?.totals

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex items-center gap-1.5 border-b border-line px-3 py-2.5 sm:gap-2 sm:px-5">
        <Button
          variant="ghost"
          size="icon"
          className="shrink-0 lg:hidden"
          onClick={openSidebar}
          aria-label={t('common.openChats')}
        >
          <MenuIcon />
        </Button>
        <Link
          to="/"
          className="inline-flex shrink-0 items-center gap-1 rounded-xl px-2 text-sm text-content-muted transition-colors hover:bg-elevated/5 hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ChevronLeftIcon className="h-4 w-4 shrink-0" />
          <span className="whitespace-nowrap">{t('analytics.backToChats')}</span>
        </Link>
        <h1 className="min-w-0 truncate text-base font-semibold text-content">{t('analytics.title')}</h1>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-4xl space-y-4 px-3 py-5 sm:px-6 sm:py-8">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-content">{t('analytics.title')}</h2>
              <p className="mt-1 text-sm text-content-muted">{t('analytics.description')}</p>
            </div>
            <div role="group" aria-label={t('analytics.periodLabel')} className="flex rounded-xl border border-line p-0.5">
              {PERIOD_OPTIONS.map((option) => {
                const active = option.days === days
                return (
                  <button
                    key={option.days}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setDays(option.days)}
                    className={cn(
                      'rounded-[10px] px-3 py-1.5 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                      active
                        ? 'bg-accent/[0.14] text-content'
                        : 'text-content-muted hover:text-content',
                    )}
                  >
                    {t(option.labelKey)}
                  </button>
                )
              })}
            </div>
          </div>

          <Tabs
            idBase="ana"
            label={t('analytics.tabs.label')}
            tabs={TAB_KEYS.map((tab) => ({ id: tab.id, label: t(tab.key) }))}
            active={tab}
            onChange={selectTab}
          />
          <div className="flex justify-end">
            <Link
              to="/admin/diagnostics"
              className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-xs font-medium text-content-muted transition-colors hover:text-accent-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <ActivityIcon className="h-3.5 w-3.5" />
              {t('analytics.tabs.diagnostics')}
            </Link>
          </div>

          {loading && totals == null ? (
            <p className="py-8 text-center text-sm text-content-muted">{t('analytics.loading')}</p>
          ) : error ? (
            <div
              role="alert"
              className="rounded-2xl border border-red-500/20 bg-red-500/5 p-4 text-sm text-red-200"
            >
              <p className="font-medium">{t('analytics.errorTitle')}</p>
              <p className="mt-1 text-sm">{error}</p>
            </div>
          ) : totals ? (
            <div>
              <div
                role="tabpanel"
                id={tabPanelId('ana', 'overview')}
                aria-labelledby="ana-tab-overview"
                tabIndex={0}
                hidden={tab !== 'overview'}
                className="space-y-5"
              >
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-5">
                  <MetricCard label={t('analytics.cardCost')} value={formatRub(totals.cost_rub)} />
                  <MetricCard
                    label={t('analytics.cardInputTokens')}
                    value={formatNumber(totals.input_tokens)}
                  />
                  <MetricCard
                    label={t('analytics.cardOutputTokens')}
                    value={formatNumber(totals.output_tokens)}
                  />
                  <MetricCard label={t('analytics.cardMessages')} value={formatNumber(totals.messages)} />
                  <MetricCard label={t('analytics.cardUsers')} value={formatNumber(totals.users)} />
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <DailyBarChart
                    items={data!.daily}
                    title={t('analytics.dailyCost')}
                    labelKey="dailyCost"
                    getValue={(item) => item.cost_rub}
                    formatValue={(value) => formatRub(value)}
                  />
                  <DailyBarChart
                    items={data!.daily}
                    title={t('analytics.dailyMessages')}
                    labelKey="dailyMessages"
                    getValue={(item) => item.messages}
                    formatValue={(value) => formatNumber(value)}
                  />
                </div>

                <QuotasSection />
              </div>

              <div
                role="tabpanel"
                id={tabPanelId('ana', 'users')}
                aria-labelledby="ana-tab-users"
                tabIndex={0}
                hidden={tab !== 'users'}
              >
                <AnalyticsUsersTable />
              </div>
              <div
                role="tabpanel"
                id={tabPanelId('ana', 'projects')}
                aria-labelledby="ana-tab-projects"
                tabIndex={0}
                hidden={tab !== 'projects'}
              >
                <AnalyticsProjectsTable />
              </div>
              <div
                role="tabpanel"
                id={tabPanelId('ana', 'presets')}
                aria-labelledby="ana-tab-presets"
                tabIndex={0}
                hidden={tab !== 'presets'}
              >
                <AnalyticsPresetsTable />
              </div>
              <div
                role="tabpanel"
                id={tabPanelId('ana', 'models')}
                aria-labelledby="ana-tab-models"
                tabIndex={0}
                hidden={tab !== 'models'}
              >
                <AnalyticsModelsTable />
              </div>
            </div>
          ) : (
            <p className="py-8 text-center text-sm text-content-muted">{t('analytics.empty')}</p>
          )}
        </div>
      </div>
    </div>
  )

  function AnalyticsUsersTable(): JSX.Element {
    const rows = data ? sortByCostDesc(data.users, (u) => u.cost_rub, (u) => userName(u.email, u.display_name)) : []
    if (rows.length === 0) {
      return <EmptySection title={t('analytics.usersTitle')} text={t('analytics.usersEmpty')} />
    }
    return (
      <section aria-labelledby="analytics-users" className="rounded-2xl border border-line bg-elevated/[0.05]">
        <h3 id="analytics-users" className="border-b border-line px-4 py-3 text-sm font-semibold text-content">
          {t('analytics.usersTitle')}
        </h3>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-sm">
            <thead>
              <tr className="border-b border-line text-[11px] uppercase tracking-wide text-content-muted">
                <th scope="col" className="px-4 py-2 font-medium">{t('analytics.colUser')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colCost')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colTokens')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colMessages')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colLastActivity')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.user_id} className="border-b border-line last:border-0">
                  <td className="px-4 py-2.5">
                    <p className="font-medium text-content">{userName(row.email, row.display_name)}</p>
                    <p className="text-xs text-content-muted">{row.email}</p>
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content">{formatRub(row.cost_rub)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content-muted">
                    {formatTokens(sumTokens(row.input_tokens, row.output_tokens))}
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content-muted">{formatNumber(row.messages)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content-muted">
                    {row.last_activity ? formatDateTime(row.last_activity) : t('analytics.never')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    )
  }

  function AnalyticsPresetsTable(): JSX.Element {
    const rows = data ? sortByCostDesc(data.presets, (p) => p.cost_rub, (p) => p.preset_key) : []
    if (rows.length === 0) {
      return <EmptySection title={t('analytics.presetsTitle')} text={t('analytics.presetsEmpty')} />
    }
    return (
      <section aria-labelledby="analytics-presets" className="rounded-2xl border border-line bg-elevated/[0.05]">
        <h3 id="analytics-presets" className="border-b border-line px-4 py-3 text-sm font-semibold text-content">
          {t('analytics.presetsTitle')}
        </h3>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] text-left text-sm">
            <thead>
              <tr className="border-b border-line text-[11px] uppercase tracking-wide text-content-muted">
                <th scope="col" className="px-4 py-2 font-medium">{t('analytics.colPreset')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colCost')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colMessages')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colAvgCost')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.preset_key} className="border-b border-line last:border-0">
                  <td className="px-4 py-2.5 font-medium text-content">{row.preset_key}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content">{formatRub(row.cost_rub)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content-muted">{formatNumber(row.messages)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content-muted">
                    {formatRub(row.avg_cost_per_message)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    )
  }

  function AnalyticsProjectsTable(): JSX.Element {
    const rows = data ? sortByCostDesc(data.projects, (p) => p.cost_rub, (p) => p.name || t('analytics.noProject')) : []
    if (rows.length === 0) {
      return <EmptySection title={t('analytics.projectsTitle')} text={t('analytics.projectsEmpty')} />
    }
    return (
      <section aria-labelledby="analytics-projects" className="rounded-2xl border border-line bg-elevated/[0.05]">
        <h3 id="analytics-projects" className="border-b border-line px-4 py-3 text-sm font-semibold text-content">
          {t('analytics.projectsTitle')}
        </h3>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] text-left text-sm">
            <thead>
              <tr className="border-b border-line text-[11px] uppercase tracking-wide text-content-muted">
                <th scope="col" className="px-4 py-2 font-medium">{t('analytics.colProject')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colPreset')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colCost')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colMessages')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.project_id ?? 'none'} className="border-b border-line last:border-0">
                  <td className="px-4 py-2.5 font-medium text-content">{row.name || t('analytics.noProject')}</td>
                  <td className="px-4 py-2.5 text-content-muted">{row.preset_key ?? t('analytics.never')}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content">{formatRub(row.cost_rub)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content-muted">{formatNumber(row.messages)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    )
  }

  function AnalyticsModelsTable(): JSX.Element {
    const rows = data ? sortByCostDesc(data.models, (m) => m.cost_rub, (m) => m.model) : []
    if (rows.length === 0) {
      return <EmptySection title={t('analytics.modelsTitle')} text={t('analytics.modelsEmpty')} />
    }
    return (
      <section aria-labelledby="analytics-models" className="rounded-2xl border border-line bg-elevated/[0.05]">
        <h3 id="analytics-models" className="border-b border-line px-4 py-3 text-sm font-semibold text-content">
          {t('analytics.modelsTitle')}
        </h3>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] text-left text-sm">
            <thead>
              <tr className="border-b border-line text-[11px] uppercase tracking-wide text-content-muted">
                <th scope="col" className="px-4 py-2 font-medium">{t('analytics.colModel')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colMessages')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colTokens')}</th>
                <th scope="col" className="px-4 py-2 text-right font-medium">{t('analytics.colCost')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.model} className="border-b border-line last:border-0">
                  <td className="px-4 py-2.5 font-medium text-content">{row.model || 'unknown'}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content-muted">{formatNumber(row.messages)}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content-muted">
                    {formatTokens(sumTokens(row.input_tokens, row.output_tokens))}
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-content">{formatRub(row.cost_rub)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    )
  }

  function EmptySection({ title, text }: { title: string; text: string }): JSX.Element {
    return (
      <section className="rounded-2xl border border-line bg-elevated/[0.05] p-5">
        <h3 className="text-sm font-semibold text-content">{title}</h3>
        <p className="mt-1 text-sm text-content-muted">{text}</p>
      </section>
    )
  }
}