import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { BugReport, BugSeverity, BugStatus } from '../../api/types'
import { bugReportsApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import { Button } from '../ui/Button'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon, DownloadIcon, RefreshIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

const STATUSES: BugStatus[] = ['new', 'triaged', 'in_progress', 'fixed', 'rejected']
const SEVERITIES: BugSeverity[] = ['low', 'medium', 'high', 'critical']

function formatDate(iso: string): string {
  const date = new Date(iso)
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(undefined, {
    dateStyle: 'short',
    timeStyle: 'short',
  })
}

/** Owner view of problem reports: filter, triage status/severity, export ZIP. */
export function AdminBugReportsView(): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<BugReport[]>([])
  const [status, setStatus] = useState('')
  const [severity, setSeverity] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)

  const aliveRef = useRef(true)

  const load = useCallback(async (): Promise<void> => {
    setError(null)
    try {
      const data = await bugReportsApi.admin.list({
        status: status || undefined,
        severity: severity || undefined,
      })
      if (aliveRef.current) {
        setItems(data.items)
      }
    } catch (caught) {
      if (aliveRef.current) {
        setError(toUserMessage(caught))
      }
    } finally {
      if (aliveRef.current) {
        setLoading(false)
      }
    }
  }, [status, severity])

  useEffect(() => {
    aliveRef.current = true
    return () => {
      aliveRef.current = false
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  async function patch(id: string, update: { status?: BugStatus; severity?: BugSeverity }): Promise<void> {
    try {
      const updated = await bugReportsApi.admin.update(id, update)
      setItems((current) => current.map((item) => (item.id === id ? updated : item)))
    } catch (caught) {
      setError(toUserMessage(caught))
    }
  }

  async function exportZip(): Promise<void> {
    setExporting(true)
    try {
      const blob = await bugReportsApi.admin.exportZip({
        status: status || undefined,
        severity: severity || undefined,
      })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = 'bug-reports.zip'
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setExporting(false)
    }
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-5xl space-y-4 px-3 py-4 sm:px-5">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={status}
            onChange={(event) => setStatus(event.target.value)}
            className="rounded-lg border border-line bg-surface/80 px-2.5 py-1.5 text-xs text-content"
            aria-label={t('bugReport.statusLabel')}
          >
            <option value="">{t('bugReport.allStatuses')}</option>
            {STATUSES.map((value) => (
              <option key={value} value={value}>
                {t(`bugReport.status.${value}`)}
              </option>
            ))}
          </select>
          <select
            value={severity}
            onChange={(event) => setSeverity(event.target.value)}
            className="rounded-lg border border-line bg-surface/80 px-2.5 py-1.5 text-xs text-content"
            aria-label={t('bugReport.severityLabel')}
          >
            <option value="">{t('bugReport.allSeverities')}</option>
            {SEVERITIES.map((value) => (
              <option key={value} value={value}>
                {t(`bugReport.severity.${value}`)}
              </option>
            ))}
          </select>
          <Button variant="ghost" size="sm" onClick={() => void load()} icon={<RefreshIcon className="h-4 w-4" />}>
            {t('common.retry')}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            className="ml-auto"
            onClick={() => void exportZip()}
            disabled={exporting}
            icon={<DownloadIcon className="h-4 w-4" />}
          >
            {t('bugReport.exportZip')}
          </Button>
        </div>

        {error ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        ) : null}

        {loading ? (
          <div className="flex justify-center py-10">
            <Spinner size="sm" label={t('tasks.loading')} />
          </div>
        ) : items.length === 0 ? (
          <EmptyState compact title={t('bugReport.emptyAdmin')} />
        ) : (
          <ul className="space-y-2">
            {items.map((item) => (
              <li key={item.id} className="rounded-xl border border-line bg-surface/60 px-3 py-2.5">
                <div className="flex flex-wrap items-start gap-2">
                  <span className="rounded bg-elevated/[0.08] px-1.5 py-0.5 font-mono text-[11px] text-content">
                    {item.public_id}
                  </span>
                  <span className="min-w-0 flex-1 break-words text-sm font-medium text-content">
                    {item.title}
                  </span>
                  <span className="text-[11px] text-content-muted">{formatDate(item.created_at)}</span>
                </div>
                <p className="mt-1 line-clamp-2 whitespace-pre-wrap break-words text-xs text-content-muted">
                  {item.description}
                </p>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <select
                    value={item.status}
                    onChange={(event) =>
                      void patch(item.id, { status: event.target.value as BugStatus })
                    }
                    aria-label={t('bugReport.statusLabel')}
                    className="rounded-lg border border-line bg-surface/80 px-2 py-1 text-xs text-content"
                  >
                    {STATUSES.map((value) => (
                      <option key={value} value={value}>
                        {t(`bugReport.status.${value}`)}
                      </option>
                    ))}
                  </select>
                  <select
                    value={item.severity ?? ''}
                    onChange={(event) =>
                      void patch(item.id, { severity: event.target.value as BugSeverity })
                    }
                    aria-label={t('bugReport.severityLabel')}
                    className="rounded-lg border border-line bg-surface/80 px-2 py-1 text-xs text-content"
                  >
                    <option value="" disabled>
                      {t('bugReport.severityLabel')}
                    </option>
                    {SEVERITIES.map((value) => (
                      <option key={value} value={value}>
                        {t(`bugReport.severity.${value}`)}
                      </option>
                    ))}
                  </select>
                  {item.context?.['last_request_id'] ? (
                    <span className="font-mono text-[10px] text-content-muted">
                      {t('bugReport.requestId')}: {String(item.context['last_request_id'])}
                    </span>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
