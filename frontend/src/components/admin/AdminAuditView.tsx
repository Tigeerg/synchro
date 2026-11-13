import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { adminApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { AdminAuditEntry, AdminAuditQuery } from '../../api/types'
import { formatDateTime, formatNumber } from '../../lib/format'
import { Button } from '../ui/Button'
import { Input } from '../ui/Input'
import { AlertIcon, ChevronLeftIcon, RefreshIcon, UserIcon } from '../ui/Icons'

const LIMIT_OPTIONS = [20, 50, 100]

interface Filters {
  action: string
  from: string
  to: string
}

/** Human-readable rendering of the `details` payload. */
function detailsText(details: unknown): string {
  if (details == null || details === '') {
    return ''
  }
  if (typeof details === 'string') {
    return details
  }
  if (typeof details === 'number' || typeof details === 'boolean') {
    return String(details)
  }
  try {
    return JSON.stringify(details)
  } catch {
    return ''
  }
}

/**
 * Admin tab «Аудит» (Step A5.3): read-only log of admin actions with filters,
 * limit and pagination. Renders a table on wide screens and cards on mobile.
 */
export function AdminAuditView(): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<AdminAuditEntry[] | null>(null)
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [filters, setFilters] = useState<Filters>({ action: '', from: '', to: '' })
  const [limit, setLimit] = useState(20)
  const [offset, setOffset] = useState(0)

  function buildQuery(nextOffset = offset, nextLimit = limit): AdminAuditQuery {
    const query: AdminAuditQuery = { limit: nextLimit, offset: nextOffset }
    const action = filters.action.trim()
    if (action) {
      query.action = action
    }
    if (filters.from) {
      query.from = new Date(filters.from + 'T00:00:00').toISOString()
    }
    if (filters.to) {
      query.to = new Date(filters.to + 'T23:59:59').toISOString()
    }
    return query
  }

  function load(nextOffset = 0, quiet = false, nextLimit = limit): void {
    if (!quiet) {
      setLoading(true)
    }
    setError(null)
    adminApi.audit
      .list(buildQuery(nextOffset, nextLimit))
      .then((result) => {
        setItems(result.items)
        setTotal(result.total)
        setOffset(nextOffset)
        setLoading(false)
      })
      .catch((reason: unknown) => {
        setError(toUserMessage(reason))
        setLoading(false)
      })
  }

  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function applyFilters(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault()
    load(0, false)
  }

  function changeLimit(value: number): void {
    setLimit(value)
    load(0, false, value)
  }

  const hasPrev = offset > 0
  const hasNext = items != null && offset + items.length < total
  const pageFrom = total === 0 ? 0 : offset + 1
  const pageTo = items ? offset + items.length : 0
  const totalPages = limit > 0 ? Math.max(1, Math.ceil(total / limit)) : 1
  const currentPage = Math.floor(offset / limit) + 1

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-5xl space-y-4 px-3 py-5 sm:px-6 sm:py-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-content">{t('admin.audit.title')}</h2>
            <p className="mt-1 text-sm text-content-muted">{t('admin.audit.description')}</p>
          </div>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => load(0, false)}
            icon={<RefreshIcon className="h-4 w-4" />}
          >
            {t('admin.audit.refresh')}
          </Button>
        </div>

        {/* Filters */}
        <form
          onSubmit={(event) => applyFilters(event)}
          className="flex flex-wrap items-end gap-2 rounded-2xl border border-line bg-surface p-3 sm:p-4"
        >
          <div className="min-w-[160px] flex-1">
            <Input
              label={t('admin.audit.filterAction')}
              type="text"
              value={filters.action}
              onChange={(event) => setFilters((current) => ({ ...current, action: event.target.value }))}
              placeholder={t('admin.audit.filterActionPlaceholder')}
            />
          </div>
          <div className="min-w-[140px]">
            <Input
              label={t('admin.audit.filterFrom')}
              type="date"
              value={filters.from}
              onChange={(event) => setFilters((current) => ({ ...current, from: event.target.value }))}
            />
          </div>
          <div className="min-w-[140px]">
            <Input
              label={t('admin.audit.filterTo')}
              type="date"
              value={filters.to}
              onChange={(event) => setFilters((current) => ({ ...current, to: event.target.value }))}
            />
          </div>
          <div className="min-w-[110px]">
            <label htmlFor="adm-audit-limit" className="block text-sm font-medium text-content">
              {t('admin.audit.limitLabel')}
            </label>
            <select
              id="adm-audit-limit"
              value={limit}
              onChange={(event) => changeLimit(Number(event.target.value))}
              className="h-11 w-full rounded-xl border border-line bg-surface/80 px-3 py-0 text-sm text-content transition-colors hover:border-line focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            >
              {LIMIT_OPTIONS.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>
          <Button type="submit" variant="secondary" size="md">
            {t('admin.audit.apply')}
          </Button>
        </form>

        {error ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-2xl border border-red-500/20 bg-red-500/5 px-4 py-3 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        ) : null}

        {loading && items == null ? (
          <p className="py-10 text-center text-sm text-content-muted" aria-live="polite">
            {t('admin.audit.loading')}
          </p>
        ) : items && items.length === 0 ? (
          <div className="flex flex-col items-center gap-2 rounded-2xl border border-line bg-elevated/[0.05] px-4 py-12 text-center">
            <UserIcon className="h-8 w-8 text-content-muted" />
            <p className="text-sm text-content-muted">{t('admin.audit.empty')}</p>
          </div>
        ) : items ? (
          <>
            {/* Desktop table */}
            <div className="hidden overflow-hidden rounded-2xl border border-line sm:block">
              <table className="w-full text-left text-sm" data-testid="audit-table">
                <thead className="bg-elevated/[0.06] text-xs uppercase tracking-wide text-content-muted">
                  <tr>
                    <th scope="col" className="px-3 py-2.5 font-medium">
                      {t('admin.audit.colTime')}
                    </th>
                    <th scope="col" className="px-3 py-2.5 font-medium">
                      {t('admin.audit.colActor')}
                    </th>
                    <th scope="col" className="px-3 py-2.5 font-medium">
                      {t('admin.audit.colAction')}
                    </th>
                    <th scope="col" className="px-3 py-2.5 font-medium">
                      {t('admin.audit.colTarget')}
                    </th>
                    <th scope="col" className="px-3 py-2.5 font-medium">
                      {t('admin.audit.colDetails')}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {items.map((entry) => (
                    <tr key={entry.id} className="align-top hover:bg-elevated/[0.05]">
                      <td className="whitespace-nowrap px-3 py-2.5 text-content-muted">
                        {formatDateTime(entry.created_at)}
                      </td>
                      <td className="max-w-[180px] truncate px-3 py-2.5 text-content">
                        {entry.actor_email || entry.actor_id}
                      </td>
                      <td className="px-3 py-2.5">
                        <code className="rounded bg-elevated/[0.06] px-1.5 py-0.5 font-mono text-xs text-content">
                          {entry.action}
                        </code>
                      </td>
                      <td className="px-3 py-2.5 text-content-muted">
                        {entry.target_type + (entry.target_id ? ` · ${entry.target_id}` : '')}
                      </td>
                      <td className="max-w-[220px] truncate px-3 py-2.5 text-xs text-content-muted">
                        {detailsText(entry.details)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile cards */}
            <ul className="space-y-3 sm:hidden" data-testid="audit-cards">
              {items.map((entry) => (
                <li key={entry.id} className="rounded-xl border border-line bg-surface p-3">
                  <div className="flex items-center justify-between gap-2">
                    <code className="rounded bg-elevated/[0.06] px-1.5 py-0.5 font-mono text-xs text-content">
                      {entry.action}
                    </code>
                    <span className="shrink-0 text-xs text-content-muted">
                      {formatDateTime(entry.created_at)}
                    </span>
                  </div>
                  <p className="mt-2 truncate text-sm text-content">{entry.actor_email || entry.actor_id}</p>
                  <p className="mt-0.5 text-xs text-content-muted">
                    {entry.target_type}
                    {entry.target_id ? ` · ${entry.target_id}` : ''}
                  </p>
                  {detailsText(entry.details) ? (
                    <p className="mt-2 break-words text-xs leading-5 text-content-muted">
                      {detailsText(entry.details)}
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
          </>
        ) : null}

        {/* Pagination */}
        {items && items.length > 0 ? (
          <div className="flex flex-wrap items-center justify-between gap-3 text-sm text-content-muted">
            <span data-testid="audit-count">
              {t('admin.audit.pageInfo', {
                from: formatNumber(pageFrom),
                to: formatNumber(pageTo),
                total: formatNumber(total),
              })}
            </span>
            <div className="flex items-center gap-1">
              <Button
                variant="ghost"
                size="icon"
                disabled={!hasPrev}
                onClick={() => load(offset - limit, false)}
                aria-label={t('admin.audit.prevPage')}
                title={t('admin.audit.prevPage')}
                className="h-8 w-8"
              >
                <ChevronLeftIcon className="h-4 w-4" />
              </Button>
              <span className="px-1 text-xs" data-testid="audit-page">
                {t('admin.audit.pageOf', { page: formatNumber(currentPage), pages: formatNumber(totalPages) })}
              </span>
              <Button
                variant="ghost"
                size="icon"
                disabled={!hasNext}
                onClick={() => load(offset + limit, false)}
                aria-label={t('admin.audit.nextPage')}
                title={t('admin.audit.nextPage')}
                className="h-8 w-8"
              >
                <ChevronLeftIcon className="h-4 w-4 rotate-180" />
              </Button>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  )
}

