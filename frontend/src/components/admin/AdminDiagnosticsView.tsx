import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { adminApi } from '../../api/endpoints'
import { normalizeError, toUserMessage } from '../../api/errors'
import type {
  AnalyticsUser,
  DiagnosticsHistory,
  DiagnosticsLogService,
  DiagnosticsSnapshot,
  DiagnosticsWorkers,
} from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import { Button } from '../ui/Button'
import { shouldAutoRefresh } from '../../lib/autoRefresh'
import { HistorySection } from '../diagnostics/HistorySection'
import type { HistoryPeriodHours } from '../../lib/diagnosticsChart'
import { pointsForHours } from '../../lib/diagnosticsChart'
import { ActivityIcon, AlertIcon, RefreshIcon } from '../ui/Icons'
import {
  canSeeOwnerDiagnostics,
  formatBytes,
  formatLoadAverage,
  formatPercent,
  formatUpdatedAgo,
  formatUptime,
  isDiagnosticsStale,
  LOG_SERVICES,
  updatedAgeSeconds,
} from '../../lib/diagnostics'
import { cn } from '../../lib/cn'
import { formatDateTime, formatNumber } from '../../lib/format'
import { ClientsSection } from '../diagnostics/ClientsSection'
import { formatCpuPercent, percentValue, periodLabelKey } from '../../lib/diagnosticsChart'
import { metricTone, toneBorderClass, toneLabelKey, toneTextClass, type MetricTone } from '../../lib/metricTone'
import { nearestAnalyticsDays } from '../../lib/analytics'

const LOG_LINES = 200
const REFRESH_PERIOD_MS = 30_000
const LOG_RETRY_DELAY_MS = 2500
const LOG_FETCH_TIMEOUT_MS = 15_000

function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

interface CardProps {
  label: string
  value: string
  hint?: string
  tone?: MetricTone
}

function MetricCard({ label, value, hint, tone = 'neutral' }: CardProps): JSX.Element {
  const { t } = useTranslation()
  return (
    <div className={`rounded-2xl border bg-elevated/[0.05] p-4 ${toneBorderClass(tone)}`}>
      <p className="text-xs text-content-muted">{label}</p>
      <div className="mt-1 flex items-baseline gap-2">
        <p className={`text-lg font-semibold tabular-nums ${toneTextClass(tone)}`}>{value}</p>
        <span className={`text-[11px] font-medium ${toneTextClass(tone)}`}>{t(toneLabelKey(tone))}</span>
      </div>
      {hint ? <p className="mt-0.5 text-[11px] text-content-muted">{hint}</p> : null}
    </div>
  )
}

interface InfoRowProps {
  label: string
  value?: string
}

function InfoRow({ label, value }: InfoRowProps): JSX.Element {
  return (
    <div className="flex items-center justify-between gap-3 py-1.5">
      <span className="text-sm text-content-muted">{label}</span>
      <span className="truncate text-sm font-medium tabular-nums text-content">{value ?? '—'}</span>
    </div>
  )
}

/**
 * The full diagnostics screen content (toolbar, server snapshot, history and
 * clients). No page header is rendered here so the component can be embedded
 * as a tab inside the admin panel.
 */
export function AdminDiagnosticsView(): JSX.Element {
  const { t } = useTranslation()
  const { user } = useAuth()

  const [snap, setSnap] = useState<DiagnosticsSnapshot | null>(null)
  const [snapLoading, setSnapLoading] = useState(true)
  const [snapError, setSnapError] = useState<string | null>(null)
  const [workers, setWorkers] = useState<DiagnosticsWorkers | null>(null)
  const [workersLoading, setWorkersLoading] = useState(true)
  const [workersError, setWorkersError] = useState<string | null>(null)

  const [history, setHistory] = useState<DiagnosticsHistory | null>(null)
  const [histLoading, setHistLoading] = useState(true)
  const [histError, setHistError] = useState<string | null>(null)
  const [period, setPeriod] = useState<HistoryPeriodHours>(24)

  const [service, setService] = useState<DiagnosticsLogService>('backend')
  const [logText, setLogText] = useState<string | null>(null)
  const [logLoading, setLogLoading] = useState(false)
  const [logError, setLogError] = useState<string | null>(null)
  const [logEmpty, setLogEmpty] = useState(false)

  const [clients, setClients] = useState<AnalyticsUser[] | null>(null)
  const [clientsLoading, setClientsLoading] = useState(true)
  const [clientsError, setClientsError] = useState<string | null>(null)
  const [clientsFallback, setClientsFallback] = useState(false)
  const [clientsFallbackDays, setClientsFallbackDays] = useState<number | null>(null)

  const [downloading, setDownloading] = useState(false)
  const [bundleError, setBundleError] = useState<string | null>(null)

  const [autoOn, setAutoOn] = useState(true)
  const fetchInFlightRef = useRef(false)
  const historyInFlightRef = useRef(false)
  const logRequestIdRef = useRef(0)
  const logInFlightRef = useRef(false)
  const requestLogsRef = useRef<() => void>(() => undefined)
  const lastSnapshotAtRef = useRef(0)

  const isOwner = canSeeOwnerDiagnostics(user)

  async function fetchSnapshot(): Promise<void> {
    if (fetchInFlightRef.current) {
      return
    }
    fetchInFlightRef.current = true
    setSnapLoading(true)
    setSnapError(null)
    setWorkersLoading(true)
    setWorkersError(null)
    try {
      setSnap(await adminApi.diagnostics())
      lastSnapshotAtRef.current = Date.now()
    } catch (reason: unknown) {
      const normalized = normalizeError(reason)
      setSnapError(normalized.status === 403 ? t('diagnostics.noAccessText') : toUserMessage(reason))
    }
    try {
      setWorkers(await adminApi.diagnosticsWorkers())
    } catch (reason: unknown) {
      setWorkersError(toUserMessage(reason))
    } finally {
      fetchInFlightRef.current = false
      setSnapLoading(false)
      setWorkersLoading(false)
    }
  }

  async function fetchHistory(hours: HistoryPeriodHours): Promise<void> {
    if (historyInFlightRef.current) {
      return
    }
    historyInFlightRef.current = true
    setHistLoading(true)
    setHistError(null)
    setHistory(null)
    try {
      setHistory(await adminApi.diagnosticsHistory(hours, pointsForHours(hours)))
    } catch (reason: unknown) {
      setHistError(toUserMessage(reason))
    } finally {
      historyInFlightRef.current = false
      setHistLoading(false)
    }
  }

  function fetchLogs(
    nextService: DiagnosticsLogService,
    mode: 'initial' | 'retry' = 'initial',
  ): void {
    if (logInFlightRef.current) {
      return
    }
    const requestId = ++logRequestIdRef.current
    logInFlightRef.current = true
    setLogLoading(true)
    setLogError(null)
    if (mode === 'initial') {
      setLogEmpty(false)
    }
    const controller = new AbortController()
    const timeout = window.setTimeout(() => controller.abort(), LOG_FETCH_TIMEOUT_MS)
    adminApi
      .diagnosticsLogs(nextService, LOG_LINES, controller.signal)
      .then((result) => {
        if (logRequestIdRef.current !== requestId) {
          return
        }
        setLogText(result.text)
        setLogEmpty(result.text.trim().length === 0)
      })
      .catch((reason: unknown) => {
        if (logRequestIdRef.current !== requestId) {
          return
        }
        const normalized = normalizeError(reason)
        const notReady = normalized.status === 404
        if (mode === 'initial' && notReady) {
          // The log file does not exist yet: retry once shortly after.
          setLogText(null)
          setLogEmpty(true)
          window.setTimeout(() => {
            if (logRequestIdRef.current === requestId) {
              fetchLogs(nextService, 'retry')
            }
          }, LOG_RETRY_DELAY_MS)
        } else {
          setLogText(null)
          if (notReady) {
            setLogEmpty(true)
            setLogError(null)
          } else {
            // Timeout, network or server error — show the real failure.
            setLogEmpty(false)
            setLogError(toUserMessage(reason))
          }
        }
      })
      .finally(() => {
        window.clearTimeout(timeout)
        if (logRequestIdRef.current === requestId) {
          setLogLoading(false)
        }
        logInFlightRef.current = false
      })
    requestLogsRef.current = () => fetchLogs(nextService)
  }

  async function fetchClients(hours: HistoryPeriodHours): Promise<void> {
    setClientsLoading(true)
    setClientsError(null)
    try {
      const result = await adminApi.analytics({ hours })
      setClients(result.users)
      setClientsFallback(false)
      setClientsFallbackDays(null)
    } catch (reason: unknown) {
      const normalized = normalizeError(reason)
      if (normalized.status === 400 || normalized.status === 422) {
        // The backend does not support the `hours` param yet: fall back to days.
        const days = nearestAnalyticsDays(hours)
        try {
          const result = await adminApi.analytics({ days })
          setClients(result.users)
          setClientsFallback(true)
          setClientsFallbackDays(days)
        } catch (reason2: unknown) {
          setClientsError(toUserMessage(reason2))
        }
      } else {
        setClientsError(toUserMessage(reason))
      }
    } finally {
      setClientsLoading(false)
    }
  }

  useEffect(() => {
    if (isOwner) {
      void fetchSnapshot()
    }
    // Load once on mount; refresh happens through the explicit button.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOwner])

  useEffect(() => {
    if (!isOwner) {
      return
    }
    const maybeRefresh = (): void => {
      if (
        shouldAutoRefresh({
          running: autoOn,
          visible: document.visibilityState === 'visible',
          inFlight: fetchInFlightRef.current,
          lastRunAt: lastSnapshotAtRef.current,
          now: Date.now(),
          periodMs: REFRESH_PERIOD_MS,
        })
      ) {
        void fetchSnapshot()
        void fetchHistory(period)
        requestLogsRef.current()
      }
    }
    const intervalId = window.setInterval(maybeRefresh, REFRESH_PERIOD_MS)
    document.addEventListener('visibilitychange', maybeRefresh)
    return () => {
      window.clearInterval(intervalId)
      document.removeEventListener('visibilitychange', maybeRefresh)
    }
    // Re-register when the user pauses/resumes or changes the period; refs keep
    // fetch state stable.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoOn, isOwner, period])

  useEffect(() => {
    if (isOwner) {
      void fetchHistory(period)
    }
  }, [period, isOwner])

  useEffect(() => {
    if (isOwner) {
      void fetchClients(period)
    }
  }, [period, isOwner])

  useEffect(() => {
    if (isOwner) {
      fetchLogs(service)
    }
  }, [service, isOwner])

  if (!isOwner) {
    return (
      <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 px-4">
        <AlertIcon className="h-10 w-10 text-content-muted" />
        <h1 className="text-lg font-semibold text-content">{t('diagnostics.noAccessTitle')}</h1>
        <p className="max-w-sm text-center text-sm text-content-muted">{t('diagnostics.noAccessText')}</p>
        <Link
          to="/"
          className="mt-2 rounded-xl px-4 py-2 text-sm text-accent-soft hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {t('diagnostics.backToChats')}
        </Link>
      </div>
    )
  }

  const stale = snap ? isDiagnosticsStale(snap, Date.now()) : false
  const updatedSeconds = snap ? updatedAgeSeconds(snap.collected_at, Date.now()) : null

  function handleRefresh(): void {
    void fetchSnapshot()
    fetchLogs(service)
  }

  async function handleDownload(): Promise<void> {
    setDownloading(true)
    setBundleError(null)
    try {
      const blob = await adminApi.diagnosticsBundle()
      const stamp = new Date().toISOString().slice(0, 10)
      triggerBlobDownload(blob, `synchro-diagnostics-${stamp}.zip`)
    } catch (reason: unknown) {
      setBundleError(toUserMessage(reason))
    } finally {
      setDownloading(false)
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div
        role="toolbar"
        aria-label={t('diagnostics.title')}
        className="flex flex-wrap items-center gap-2 border-b border-line bg-elevated/[0.02] px-3 py-2 sm:px-5"
      >
        <div className="flex shrink-0 items-center gap-1.5 rounded-xl border border-line bg-elevated/[0.05] px-2 py-1">
          <span
            aria-live="polite"
            className={cn('text-xs', autoOn ? 'text-accent-soft' : 'text-content-muted')}
          >
            {autoOn ? t('diagnostics.autoRefreshOn') : t('diagnostics.autoRefreshOff')}
          </span>
          <button
            type="button"
            aria-pressed={autoOn}
            onClick={() => setAutoOn((value) => !value)}
            className="rounded-lg px-2 py-0.5 text-xs font-medium text-content transition-colors hover:bg-elevated/[0.08] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {autoOn ? t('diagnostics.autoPause') : t('diagnostics.autoResume')}
          </button>
        </div>
        <span role="status" aria-live="polite" className="hidden min-w-0 text-xs text-content-muted sm:inline">
          {updatedSeconds != null ? formatUpdatedAgo(updatedSeconds) : t('diagnostics.notUpdatedYet')}
        </span>
        <div className="ml-auto flex shrink-0 items-center gap-2">
          <Button
            variant="secondary"
            size="sm"
            onClick={handleRefresh}
            aria-label={t('diagnostics.refresh')}
            title={t('diagnostics.refresh')}
          >
            <RefreshIcon className="h-4 w-4" />
            <span className="hidden sm:inline">{t('diagnostics.refresh')}</span>
          </Button>
          <Button
            variant="primary"
            size="sm"
            loading={downloading}
            icon={<span aria-hidden="true">↓</span>}
            onClick={() => void handleDownload()}
            aria-label={downloading ? t('diagnostics.downloading') : t('diagnostics.downloadPackage')}
            title={downloading ? t('diagnostics.downloading') : t('diagnostics.downloadPackage')}
          >
            <span className="hidden sm:inline">
              {downloading ? t('diagnostics.downloading') : t('diagnostics.downloadPackage')}
            </span>
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-4xl space-y-4 px-3 py-5 sm:px-6 sm:py-8">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3">
              <ActivityIcon className="h-6 w-6 text-accent-soft" />
              <div>
                <h2 className="text-lg font-semibold text-content">{t('diagnostics.title')}</h2>
                <p className="mt-1 text-sm text-content-muted">{t('diagnostics.description')}</p>
              </div>
            </div>
          </div>

          {stale ? (
            <div
              role="alert"
              className="rounded-2xl border border-amber-500/25 bg-amber-500/10 px-4 py-3 text-sm text-amber-200"
            >
              <span className="font-medium">{t('diagnostics.stale')}</span>
              {snap ? ` · ${t('diagnostics.collectedAt', { time: formatDateTime(snap.collected_at) })}` : null}
            </div>
          ) : null}

          {bundleError ? (
            <div role="alert" className="rounded-2xl border border-red-500/20 bg-red-500/5 p-4 text-sm text-red-200">
              {t('diagnostics.downloadError')}: {bundleError}
            </div>
          ) : null}

          {snapLoading && snap == null ? (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-5" role="status" aria-label={t('diagnostics.loading')}>
                {[0, 1, 2, 3, 4].map((i) => (
                  <div key={i} className="h-24 animate-pulse rounded-2xl border border-line bg-elevated/[0.04]" />
                ))}
              </div>
              <p className="py-2 text-center text-sm text-content-muted">{t('diagnostics.loading')}</p>
            </div>
          ) : snapError ? (
            <div role="alert" className="rounded-2xl border border-red-500/20 bg-red-500/5 p-4 text-sm text-red-200">
              <p className="font-medium">{t('diagnostics.errorTitle')}</p>
              <p className="mt-1 text-sm">{snapError}</p>
            </div>
          ) : snap ? (
            <div className="space-y-5">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-5">
                <MetricCard
                  label={t('diagnostics.cardLoad')}
                  value={formatCpuPercent(snap.host.cpu_percent)}
                  tone={metricTone(snap.host.cpu_percent, 'cpu')}
                  hint={`${t('diagnostics.loadAvg', { load: formatLoadAverage(snap.host.load) })} · ${t('diagnostics.loadCap', { cpu: formatNumber(snap.host.cpu_count) })}`}
                />
                <MetricCard
                  label={t('diagnostics.cardMemory')}
                  value={formatBytes(snap.host.memory.used_bytes)}
                  tone={metricTone(percentValue(snap.host.memory.used_bytes, snap.host.memory.total_bytes), 'memory')}
                  hint={t('diagnostics.sizeOf', {
                    total: formatBytes(snap.host.memory.total_bytes),
                    percent: formatPercent(snap.host.memory.used_bytes, snap.host.memory.total_bytes),
                  })}
                />
                <MetricCard
                  label={t('diagnostics.cardSwap')}
                  value={formatBytes(snap.host.memory.swap_used_bytes)}
                  hint={formatBytes(snap.host.memory.swap_total_bytes)}
                />
                <MetricCard
                  label={t('diagnostics.cardDisk')}
                  value={formatBytes(snap.host.disk.used_bytes)}
                  tone={metricTone(percentValue(snap.host.disk.used_bytes, snap.host.disk.total_bytes), 'disk')}
                  hint={t('diagnostics.sizeOf', {
                    total: formatBytes(snap.host.disk.total_bytes),
                    percent: formatPercent(snap.host.disk.used_bytes, snap.host.disk.total_bytes),
                  })}
                />
                <MetricCard label={t('diagnostics.cardUptime')} value={formatUptime(snap.host.uptime_seconds)} />
              </div>

              <section aria-labelledby="diagnostics-workers" className="rounded-2xl border border-line bg-elevated/[0.05]">
                <h3 id="diagnostics-workers" className="border-b border-line px-4 py-3 text-sm font-semibold text-content">
                  {t('diagnostics.workersTitle')}
                </h3>
                {workersLoading && workers == null ? (
                  <p className="px-4 py-5 text-sm text-content-muted">{t('diagnostics.workersLoading')}</p>
                ) : workersError ? (
                  <p role="alert" className="px-4 py-5 text-sm text-red-200">
                    {t('diagnostics.workersError')}: {workersError}
                  </p>
                ) : workers ? (
                  <div className="space-y-3 p-4">
                    {workers.warning ? (
                      <div
                        role="alert"
                        className="rounded-xl border border-amber-500/25 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
                      >
                        {workers.warning}
                      </div>
                    ) : null}
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                      {[
                        {
                          label: t('diagnostics.workersActive'),
                          value: `${workers.active} / ${workers.limit}`,
                        },
                        {
                          label: t('diagnostics.workersWaiting'),
                          value: String(workers.waiting),
                        },
                        {
                          label: t('diagnostics.workersPeak'),
                          value: String(workers.peak_active),
                        },
                        {
                          label: t('diagnostics.workersRejected'),
                          value: String(workers.rejected),
                        },
                      ].map((item) => (
                        <div key={item.label} className="rounded-xl border border-line bg-app/40 px-3 py-2">
                          <p className="text-[11px] text-content-muted">{item.label}</p>
                          <p className="mt-0.5 text-base font-semibold tabular-nums text-content">
                            {item.value}
                          </p>
                        </div>
                      ))}
                    </div>
                    <p className="text-[11px] leading-4 text-content-muted">
                      {t('diagnostics.workersLimitNote', {
                        limit: workers.limit,
                        memory: workers.memory_limit_mb,
                        timeout: workers.queue_timeout_seconds,
                      })}
                    </p>
                  </div>
                ) : null}
              </section>

              <section aria-labelledby="diagnostics-containers" className="rounded-2xl border border-line bg-elevated/[0.05]">
                <h3 id="diagnostics-containers" className="border-b border-line px-4 py-3 text-sm font-semibold text-content">
                  {t('diagnostics.containersTitle')}
                </h3>
                {snap.containers.length === 0 ? (
                  <p className="px-4 py-5 text-sm text-content-muted">{t('diagnostics.containersEmpty')}</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[520px] text-left text-sm">
                      <thead>
                        <tr className="border-b border-line text-[11px] uppercase tracking-wide text-content-muted">
                          <th scope="col" className="px-4 py-2 font-medium">{t('diagnostics.colName')}</th>
                          <th scope="col" className="px-4 py-2 text-right font-medium">{t('diagnostics.colCpu')}</th>
                          <th scope="col" className="px-4 py-2 text-right font-medium">{t('diagnostics.colMemory')}</th>
                          <th scope="col" className="px-4 py-2 text-right font-medium">{t('diagnostics.colState')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {snap.containers.map((container) => (
                          <tr key={container.name} className="border-b border-line last:border-0">
                            <td className="px-4 py-2.5 font-medium text-content">{container.name}</td>
                            <td className="px-4 py-2.5 text-right tabular-nums text-content-muted">
                              {Number.isFinite(container.cpu_percent) ? `${container.cpu_percent.toFixed(1)}%` : '—'}
                            </td>
                            <td className="px-4 py-2.5 text-right tabular-nums text-content-muted">{container.memory || '—'}</td>
                            <td className="px-4 py-2.5 text-right text-content-muted">{container.state || '—'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </section>

              <div className="grid gap-3 sm:grid-cols-2">
                <section aria-labelledby="diagnostics-app" className="rounded-2xl border border-line bg-elevated/[0.05] p-4">
                  <h3 id="diagnostics-app" className="text-sm font-semibold text-content">{t('diagnostics.appTitle')}</h3>
                  <div className="mt-2 divide-y divide-line">
                    <InfoRow label={t('diagnostics.appVersion')} value={snap.app.version} />
                    <InfoRow label={t('diagnostics.appMigration')} value={snap.app.migration} />
                    <InfoRow label={t('diagnostics.appProvider')} value={snap.app.provider} />
                  </div>
                </section>

                <section aria-labelledby="diagnostics-db" className="rounded-2xl border border-line bg-elevated/[0.05] p-4">
                  <h3 id="diagnostics-db" className="text-sm font-semibold text-content">{t('diagnostics.dbTitle')}</h3>
                  <div className="mt-2 divide-y divide-line">
                    <InfoRow label={t('diagnostics.dbSize')} value={formatBytes(snap.db.size_bytes)} />
                    <InfoRow label={t('diagnostics.dbUsers')} value={String(snap.db.users)} />
                    <InfoRow label={t('diagnostics.dbConversations')} value={String(snap.db.conversations)} />
                    <InfoRow label={t('diagnostics.dbMessages')} value={String(snap.db.messages)} />
                  </div>
                </section>
              </div>

              <section aria-labelledby="diagnostics-logs" className="rounded-2xl border border-line bg-elevated/[0.05]">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
                  <h3 id="diagnostics-logs" className="text-sm font-semibold text-content">{t('diagnostics.logsTitle')}</h3>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => requestLogsRef.current()}
                      aria-label={t('diagnostics.logsReload')}
                      title={t('diagnostics.logsReload')}
                    >
                      <RefreshIcon className="h-4 w-4" />
                      <span className="hidden sm:inline">{t('diagnostics.logsReload')}</span>
                    </Button>
                    <div
                      role="tablist"
                      aria-label={t('diagnostics.logsTitle')}
                      className="flex rounded-xl border border-line p-0.5"
                    >
                      {LOG_SERVICES.map((value) => {
                        const active = value === service
                        return (
                          <button
                            key={value}
                            type="button"
                            role="tab"
                            aria-selected={active}
                            onClick={() => setService(value)}
                            className={cn(
                              'rounded-[10px] px-3 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                              active ? 'bg-accent/[0.14] text-content' : 'text-content-muted hover:text-content',
                            )}
                          >
                            {t(`diagnostics.service${cap(value)}`)}
                          </button>
                        )
                      })}
                    </div>
                  </div>
                </div>
                {logLoading ? (
                  <p className="px-4 py-5 text-sm text-content-muted">{t('diagnostics.logsLoading')}</p>
                ) : logError ? (
                  <div role="alert" className="px-4 py-5">
                    <p className="text-sm text-red-200">
                      {t('diagnostics.logsError')}: {logError}
                    </p>
                    <Button
                      variant="secondary"
                      size="sm"
                      className="mt-3"
                      onClick={() => requestLogsRef.current()}
                      aria-label={t('diagnostics.logsReload')}
                    >
                      <RefreshIcon className="h-4 w-4" />
                      {t('diagnostics.logsReload')}
                    </Button>
                  </div>
                ) : logEmpty && !logLoading ? (
                  <div className="flex flex-col items-center gap-2 px-4 py-8 text-center">
                    <p className="text-sm text-content-muted">{t('diagnostics.logsNotCollected')}</p>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => requestLogsRef.current()}
                      aria-label={t('diagnostics.logsReload')}
                    >
                      <RefreshIcon className="h-4 w-4" />
                      {t('diagnostics.logsReload')}
                    </Button>
                  </div>
                ) : logText ? (
                  <pre className="max-h-80 overflow-auto whitespace-pre break-normal px-4 py-3 font-mono text-xs leading-relaxed text-content-muted">
                    {logText}
                  </pre>
                ) : (
                  <p className="px-4 py-5 text-sm text-content-muted">{t('diagnostics.logsEmpty')}</p>
                )}
              </section>
            </div>
          ) : (
            <p className="py-8 text-center text-sm text-content-muted">{t('diagnostics.loading')}</p>
          )}

          <HistorySection
            history={history}
            loading={histLoading}
            error={histError}
            period={period}
            onPeriodChange={setPeriod}
            snapshot={snap}
          />

          <ClientsSection
            users={clients ?? []}
            loading={clientsLoading}
            error={clientsError}
            periodLabel={t(periodLabelKey(period))}
            fallbackUsed={clientsFallback}
            fallbackDays={clientsFallbackDays}
          />
        </div>
      </div>
    </div>
  )
}

function cap(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1)
}
