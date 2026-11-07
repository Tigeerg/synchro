import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { projectsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { ProjectUsage, ProjectUsageConversation } from '../../api/types'
import { cn } from '../../lib/cn'
import { formatNumber, formatRub } from '../../lib/format'
import { formatTokens, sortByCostDesc, sumTokens } from '../../lib/analytics'
import {
  DEFAULT_USAGE_PERIOD_DAYS,
  MAX_USAGE_CONVERSATIONS,
  PROJECT_USAGE_PERIODS,
} from '../../lib/projectUsage'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { Spinner } from '../ui/Spinner'

interface ProjectUsageSectionProps {
  projectId: string
}

function MetricCard({ label, value }: { label: string; value: string }): JSX.Element {
  return (
    <div className="rounded-2xl border border-line bg-elevated/[0.05] p-4">
      <p className="text-xs text-content-muted">{label}</p>
      <p className="mt-1 text-xl font-semibold tabular-nums text-content">{value}</p>
    </div>
  )
}

export function ProjectUsageSection({ projectId }: ProjectUsageSectionProps): JSX.Element {
  const { t } = useTranslation()
  const [days, setDays] = useState(DEFAULT_USAGE_PERIOD_DAYS)
  const [data, setData] = useState<ProjectUsage | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [showAll, setShowAll] = useState(false)
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    setShowAll(false)
    projectsApi
      .usage(projectId, days)
      .then((result) => {
        if (!cancelled) {
          setData(result)
          setLoading(false)
        }
      })
      .catch((caught: unknown) => {
        if (cancelled) {
          return
        }
        setError(toUserMessage(caught))
        setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [projectId, days, retry])

  const totals = data?.totals

  const conversations: ProjectUsageConversation[] = data ? sortByCostDesc(
    data.by_conversation,
    (chat) => chat.cost_rub,
    (chat) => chat.title,
  ) : []

  const shown = showAll ? conversations : conversations.slice(0, MAX_USAGE_CONVERSATIONS)
  const hiddenCount = conversations.length - shown.length

  return (
    <section
      aria-labelledby="project-usage-title"
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="project-usage-title" className="text-sm font-semibold text-content">
          {t('project.usageTitle')}
        </h2>
        <div
          role="group"
          aria-label={t('project.usagePeriod')}
          className="flex rounded-xl border border-line p-0.5"
        >
          {PROJECT_USAGE_PERIODS.map((option) => {
            const active = option.days === days
            return (
              <button
                key={option.days}
                type="button"
                aria-pressed={active}
                onClick={() => setDays(option.days)}
                className={cn(
                  'rounded-[10px] px-2.5 py-1 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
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

      <div className="mt-4">
        {loading && totals == null ? (
          <div className="flex justify-center py-8">
            <Spinner size="sm" label={t('project.usageLoading')} />
          </div>
        ) : error && totals == null ? (
          <div
            role="alert"
            className="rounded-xl border border-red-500/20 bg-red-500/5 p-3 text-sm text-red-200"
          >
            <p>{t('project.usageError')}</p>
            <p className="mt-1">{error}</p>
            <Button
              variant="secondary"
              size="sm"
              className="mt-3"
              onClick={() => setRetry((value) => value + 1)}
            >
              {t('common.retry')}
            </Button>
          </div>
        ) : totals ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <MetricCard label={t('project.usageMessages')} value={formatNumber(totals.messages)} />
              <MetricCard
                label={t('project.usageInput')}
                value={formatNumber(totals.input_tokens)}
              />
              <MetricCard
                label={t('project.usageOutput')}
                value={formatNumber(totals.output_tokens)}
              />
              <MetricCard label={t('project.usageCost')} value={formatRub(totals.cost_rub)} />
            </div>

            {conversations.length === 0 ? (
              <EmptyState compact title={t('project.usageByChat')} description={t('project.usageEmpty')} />
            ) : (
              <div>
                <h3 className="text-sm font-semibold text-content">{t('project.usageByChat')}</h3>
                <ul className="mt-2 divide-y divide-line">
                  {shown.map((chat) => (
                    <li key={chat.conversation_id} className="flex items-center gap-3 py-2.5">
                      <span className="min-w-0 flex-1 truncate text-sm font-medium text-content">
                        {chat.title || t('common.untitled')}
                      </span>
                      <span className="shrink-0 text-xs tabular-nums text-content-muted">
                        {formatNumber(chat.messages)}
                      </span>
                      <span className="w-16 shrink-0 text-right text-xs tabular-nums text-content-muted">
                        {formatTokens(sumTokens(chat.input_tokens, chat.output_tokens))}
                      </span>
                      <span className="w-20 shrink-0 text-right text-sm tabular-nums text-content">
                        {formatRub(chat.cost_rub)}
                      </span>
                    </li>
                  ))}
                </ul>
                {hiddenCount > 0 ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    className="mt-2"
                    onClick={() => setShowAll((value) => !value)}
                  >
                    {showAll
                      ? t('project.usageLess')
                      : t('project.usageMore', { count: hiddenCount })}
                  </Button>
                ) : null}
              </div>
            )}
          </div>
        ) : (
          <EmptyState compact title={t('project.usageByChat')} description={t('project.usageEmpty')} />
        )}
      </div>
    </section>
  )
}