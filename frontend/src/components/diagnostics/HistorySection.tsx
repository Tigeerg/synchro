import { useTranslation } from 'react-i18next'
import type { ReactNode } from 'react'
import type { DiagnosticsHistory, DiagnosticsSample, DiagnosticsSnapshot } from '../../api/types'
import { formatNumber } from '../../lib/format'
import {
  formatCpuPercent,
  formatLoadPercent,
  formatValueLabel,
  HISTORY_HOURS,
  maxContainerCpu,
  percentValue,
  periodLabelKey,
  type ChartDomain,
  type HistoryPeriodHours,
} from '../../lib/diagnosticsChart'
import { cn } from '../../lib/cn'
import { TrendChart, type TrendLine } from './TrendChart'
import { metricTone, toneBorderClass, toneLabelKey, toneTextClass, type MetricTone } from '../../lib/metricTone'

interface HistoryCardProps {
  title: string
  domain: ChartDomain
  domainMax?: number
  lines: readonly TrendLine[]
  samples: readonly DiagnosticsSample[]
  periodHours: number
  summary: string
  note?: ReactNode
  tone?: MetricTone
}

function HistoryCard({ title, domain, domainMax, lines, samples, periodHours, summary, note, tone = 'neutral' }: HistoryCardProps): JSX.Element {
  const { t } = useTranslation()
  return (
    <div className={`rounded-2xl border bg-white/[0.04] p-4 ${toneBorderClass(tone)}`}>
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h4 className="text-sm font-semibold text-slate-100">{title}</h4>
        <span className="flex items-center gap-2 text-xs text-slate-400">
          <span className={toneTextClass(tone)}>{t(toneLabelKey(tone))}</span>
          <span>{summary}</span>
        </span>
      </div>
      <TrendChart
        samples={samples}
        lines={lines}
        domain={domain}
        domainMax={domainMax}
        periodHours={periodHours}
        ariaLabel={`${title} — ${summary}`}
      />
      {note ? <div className="mt-3 space-y-1 text-[11px] leading-relaxed text-slate-500">{note}</div> : null}
    </div>
  )
}

interface HistorySectionProps {
  history: DiagnosticsHistory | null
  loading: boolean
  error: string | null
  period: HistoryPeriodHours
  onPeriodChange: (hours: HistoryPeriodHours) => void
  snapshot: DiagnosticsSnapshot | null
}

export function HistorySection({
  history,
  loading,
  error,
  period,
  onPeriodChange,
  snapshot,
}: HistorySectionProps): JSX.Element {
  const { t } = useTranslation()

  const samples = history?.samples ?? []
  const peaks = history?.peaks
  const hasData = history != null && samples.length > 0
  const hostCpu = snapshot ? snapshot.host.cpu_count : 0

  const dash = '—'
  const cpuCur = snapshot ? formatCpuPercent(snapshot.host.cpu_percent) : dash
  const cpuPeak = peaks ? formatCpuPercent(peaks.cpu_percent) : dash
  const memCur = snapshot
    ? formatValueLabel(percentValue(snapshot.host.memory.used_bytes, snapshot.host.memory.total_bytes), 'percent')
    : dash
  const memPeak = peaks ? formatValueLabel(peaks.memory_percent, 'percent') : dash
  const diskCur = snapshot
    ? formatValueLabel(percentValue(snapshot.host.disk.used_bytes, snapshot.host.disk.total_bytes), 'percent')
    : dash
  const diskPeak = peaks ? formatValueLabel(peaks.disk_percent, 'percent') : dash
  const containerCpuCur = snapshot ? formatValueLabel(maxContainerCpu(snapshot.containers), 'percent') : dash
  const containerCpuPeak = peaks ? formatValueLabel(peaks.container_cpu_max, 'percent') : dash
  const loadTuple: readonly [number, number, number] = snapshot
    ? snapshot.host.load
    : [peaks?.load1 ?? 0, peaks?.load5 ?? 0, peaks?.load15 ?? 0]

  const cpuPct = snapshot ? snapshot.host.cpu_percent : (peaks?.cpu_percent ?? 0)
  const memPct = snapshot
    ? percentValue(snapshot.host.memory.used_bytes, snapshot.host.memory.total_bytes)
    : (peaks?.memory_percent ?? 0)
  const diskPct = snapshot
    ? percentValue(snapshot.host.disk.used_bytes, snapshot.host.disk.total_bytes)
    : (peaks?.disk_percent ?? 0)
  const containerCpuPct = snapshot ? maxContainerCpu(snapshot.containers) : (peaks?.container_cpu_max ?? 0)

  const accent = '#22d3ee'
  const violet = '#a78bfa'
  const amber = '#fbbf24'
  const rose = '#fb7185'

  const cpuLoadLines: readonly TrendLine[] = [
    { key: 'cpu-load', color: accent, getValue: (s) => s.cpu_percent },
  ]
  const memoryLines: readonly TrendLine[] = [
    { key: 'memory', color: accent, getValue: (s) => s.memory_percent },
    { key: 'swap', color: violet, getValue: (s) => s.swap_percent },
  ]
  const diskLines: readonly TrendLine[] = [
    { key: 'disk', color: amber, getValue: (s) => s.disk_percent },
  ]
  const containerCpuLines: readonly TrendLine[] = [
    { key: 'cpu', color: rose, getValue: (s) => s.container_cpu_max },
  ]

  return (
    <section aria-labelledby="diagnostics-history" className="rounded-2xl border border-white/[0.14] bg-white/[0.05]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.08] px-4 py-3">
        <h3 id="diagnostics-history" className="text-sm font-semibold text-slate-100">
          {t('diagHist.title')}
        </h3>
        <div
          role="group"
          aria-label={t('diagHist.periodLabel')}
          className="flex rounded-xl border border-white/[0.14] p-0.5"
        >
          {HISTORY_HOURS.map((hours) => {
            const active = hours === period
            return (
              <button
                key={hours}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => onPeriodChange(hours)}
                className={cn(
                  'rounded-[10px] px-3 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  active
                    ? 'bg-accent/[0.14] text-slate-50'
                    : 'text-slate-400 hover:text-slate-200',
                )}
              >
                {t(periodLabelKey(hours))}
              </button>
            )
          })}
        </div>
      </div>

      <div className="p-4">
        {error ? (
          <p role="alert" className="text-sm text-red-200">
            {t('diagHist.errorTitle')}: {error}
          </p>
        ) : !history && loading ? (
          <p className="text-sm text-slate-400">{t('diagHist.loading')}</p>
        ) : !hasData ? (
          <p className="text-sm text-slate-400">{t('diagHist.empty')}</p>
        ) : (
          <>
          <div className="grid gap-4 md:grid-cols-2">
            <HistoryCard
              title={t('diagHist.cardLoad')}
              domain="percent"
              lines={cpuLoadLines}
              samples={samples}
              periodHours={period}
              summary={t('diagHist.currentPeak', { cur: cpuCur, peak: cpuPeak })}
              tone={metricTone(cpuPct, 'cpu')}
              note={
                <>
                  <p>{t('diagHist.cpuAvgNote')}</p>
                  <p>{t('diagHist.loadSecondary', { load: formatLoadPercent(loadTuple, hostCpu) })}</p>
                </>
              }
            />
            <HistoryCard
              title={t('diagHist.cardMemory')}
              domain="percent"
              lines={memoryLines}
              samples={samples}
              periodHours={period}
              summary={t('diagHist.currentPeak', { cur: memCur, peak: memPeak })}
              tone={metricTone(memPct, 'memory')}
            />
            <HistoryCard
              title={t('diagHist.cardDisk')}
              domain="percent"
              lines={diskLines}
              samples={samples}
              periodHours={period}
              summary={t('diagHist.currentPeak', { cur: diskCur, peak: diskPeak })}
              tone={metricTone(diskPct, 'disk')}
            />
            <HistoryCard
              title={t('diagHist.cardCpu')}
              domain="percent"
              lines={containerCpuLines}
              samples={samples}
              periodHours={period}
              summary={t('diagHist.currentPeak', { cur: containerCpuCur, peak: containerCpuPeak })}
              tone={metricTone(containerCpuPct, 'cpu')}
            />
          </div>
          {hostCpu > 0 ? (
            <p className="mt-3 text-[11px] text-slate-500">
              {t('diagHist.cpuCapacity', { cpu: formatNumber(hostCpu) })}
            </p>
          ) : null}
          </>
        )}
      </div>
    </section>
  )
}