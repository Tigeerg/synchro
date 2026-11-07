import { useTranslation } from 'react-i18next'
import type { AnalyticsUser } from '../../api/types'
import { formatNumber, formatRub } from '../../lib/format'
import { formatTokens, topClients, sumTokens, userName } from '../../lib/analytics'

interface ClientsSectionProps {
  users: readonly AnalyticsUser[]
  loading: boolean
  error: string | null
  /** Localized label of the selected period, e.g. "24 часа". */
  periodLabel: string
  /** The backend did not accept the `hours` param yet; a `days` period was used. */
  fallbackUsed: boolean
  /** Days used by the fallback request, when it applies. */
  fallbackDays: number | null
}

/** Compact per-client AI-usage table: top consumers over the selected period. */
export function ClientsSection({
  users,
  loading,
  error,
  periodLabel,
  fallbackUsed,
  fallbackDays,
}: ClientsSectionProps): JSX.Element {
  const { t } = useTranslation()
  const rows = topClients(users)

  return (
    <section aria-labelledby="diagnostics-clients" className="rounded-2xl border border-white/[0.14] bg-white/[0.05]">
      <div className="flex flex-wrap items-baseline justify-between gap-1 border-b border-white/[0.08] px-4 py-3">
        <h3 id="diagnostics-clients" className="text-sm font-semibold text-slate-100">
          {t('diagClients.title')}
        </h3>
        <p className="text-xs text-slate-400">
          {t('diagClients.subtitle')} · {t('diagClients.periodLabel', { period: periodLabel })}
        </p>
      </div>

      <div className="p-4">
        {error ? (
          <p role="alert" className="text-sm text-red-200">
            {t('diagClients.errorTitle')}: {error}
          </p>
        ) : loading && rows.length === 0 ? (
          <p className="text-sm text-slate-400">{t('diagClients.loading')}</p>
        ) : rows.length === 0 ? (
          <p className="text-sm text-slate-400">{t('diagClients.empty')}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[520px] text-left text-sm">
              <thead>
                <tr className="border-b border-white/[0.08] text-[11px] uppercase tracking-wide text-slate-500">
                  <th scope="col" className="px-4 py-2 font-medium">{t('diagClients.colClient')}</th>
                  <th scope="col" className="px-4 py-2 text-right font-medium">{t('diagClients.colMessages')}</th>
                  <th scope="col" className="px-4 py-2 text-right font-medium">{t('diagClients.colTokens')}</th>
                  <th scope="col" className="px-4 py-2 text-right font-medium">{t('diagClients.colCost')}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => {
                  const isLeader = index === 0
                  return (
                    <tr
                      key={row.user_id}
                      className={isLeader ? 'border-b border-white/[0.08] bg-accent/[0.08] last:border-0' : 'border-b border-white/[0.05] last:border-0'}
                    >
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <p className="font-medium text-slate-200">{userName(row.email, row.display_name)}</p>
                          {isLeader ? (
                            <span className="rounded-full bg-accent/[0.18] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-accent-soft">
                              {t('diagClients.leader')}
                            </span>
                          ) : null}
                        </div>
                        <p className="text-xs text-slate-500">{row.email}</p>
                      </td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-slate-300">{formatNumber(row.messages)}</td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-slate-300">
                        {formatTokens(sumTokens(row.input_tokens, row.output_tokens))}
                      </td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-slate-200">{formatRub(row.cost_rub)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}

        {fallbackUsed && fallbackDays != null ? (
          <p className="mt-3 text-[11px] text-slate-500">
            {t('diagClients.fallbackNote', { days: formatNumber(fallbackDays) })}
          </p>
        ) : null}
      </div>
    </section>
  )
}