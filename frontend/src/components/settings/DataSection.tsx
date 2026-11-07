import { useRef, useState, type ChangeEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { exportApi, triggerBlobDownload } from '../../api/endpoints'
import { ApiError, toUserMessage } from '../../api/errors'
import type { ImportReport } from '../../api/types'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { CheckIcon, DownloadIcon, FolderIcon } from '../ui/Icons'

interface CountRow {
  labelKey: string
  value: number
}

export function DataSection(): JSX.Element {
  const { t } = useTranslation()
  const fileInputRef = useRef<HTMLInputElement>(null)

  const [downloading, setDownloading] = useState(false)
  const [exportError, setExportError] = useState<string | null>(null)

  const [pendingFile, setPendingFile] = useState<File | null>(null)
  const [importing, setImporting] = useState(false)
  const [importError, setImportError] = useState<string | null>(null)
  const [report, setReport] = useState<ImportReport | null>(null)

  async function handleExport(): Promise<void> {
    setDownloading(true)
    setExportError(null)
    try {
      const blob = await exportApi.download()
      const stamp = new Date().toISOString().slice(0, 10)
      triggerBlobDownload(blob, `synchro-export-${stamp}.synchro`)
    } catch (reason: unknown) {
      setExportError(toUserMessage(reason))
    } finally {
      setDownloading(false)
    }
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>): void {
    const file = event.target.files?.[0] ?? null
    // Reset the input value so selecting the same file again reopens the dialog.
    event.target.value = ''
    if (!file) {
      return
    }
    setImportError(null)
    setReport(null)
    setPendingFile(file)
  }

  function handleFileSelected(): void {
    fileInputRef.current?.click()
  }

  async function handleImportConfirm(): Promise<void> {
    if (!pendingFile) {
      return
    }
    setImporting(true)
    setImportError(null)
    setReport(null)
    try {
      const result = await exportApi.import(pendingFile)
      setReport(result)
    } catch (reason: unknown) {
      const message =
        reason instanceof ApiError
          ? reason.status === 413
            ? t('data.import.tooLarge')
            : reason.status === 422
              ? t('data.import.invalid')
              : reason.message
          : toUserMessage(reason)
      setImportError(message)
    } finally {
      setImporting(false)
      setPendingFile(null)
    }
  }

  const busy = downloading || importing

  const countRows: CountRow[] = report
    ? [
        { labelKey: 'data.report.projects', value: report.projects },
        { labelKey: 'data.report.conversations', value: report.conversations },
        { labelKey: 'data.report.messages', value: report.messages },
        { labelKey: 'data.report.branches', value: report.branches },
        { labelKey: 'data.report.flowNotes', value: report.flow_notes },
        { labelKey: 'data.report.files', value: report.files },
        { labelKey: 'data.report.providerProfiles', value: report.provider_profiles },
      ]
    : []

  return (
    <section
      aria-labelledby="data-title"
      aria-busy={busy || undefined}
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-center gap-2">
        <FolderIcon className="h-4 w-4 text-accent-soft" />
        <h2 id="data-title" className="text-sm font-semibold text-content">
          {t('data.title')}
        </h2>
      </div>
      <p className="mt-2 text-xs leading-5 text-content-muted">{t('data.description')}</p>
      <p className="mt-2 text-xs leading-5 text-content-muted">{t('data.keysWarning')}</p>

      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border border-line bg-app/40 p-4">
          <h3 className="text-sm font-semibold text-content">{t('data.export.title')}</h3>
          <p className="mt-1 text-xs leading-5 text-content-muted">
            {t('data.export.description')}
          </p>
          <Button
            variant="secondary"
            className="mt-3 w-full sm:w-auto"
            onClick={() => void handleExport()}
            loading={downloading}
            icon={<DownloadIcon className="h-4 w-4" />}
          >
            {downloading ? t('data.export.downloading') : t('data.export.button')}
          </Button>
          {exportError ? (
            <p role="alert" className="mt-3 text-xs leading-5 text-red-300">
              {exportError}
            </p>
          ) : null}
        </div>

        <div className="rounded-xl border border-line bg-app/40 p-4">
          <h3 className="text-sm font-semibold text-content">{t('data.import.title')}</h3>
          <p className="mt-1 text-xs leading-5 text-content-muted">
            {t('data.import.description')}
          </p>
          <input
            ref={fileInputRef}
            type="file"
            accept=".synchro,application/octet-stream,application/zip"
            className="sr-only"
            aria-hidden="true"
            tabIndex={-1}
            onChange={handleFileChange}
          />
          <Button
            variant="secondary"
            className="mt-3 w-full sm:w-auto"
            onClick={handleFileSelected}
            icon={<FolderIcon className="h-4 w-4" />}
          >
            {t('data.import.button')}
          </Button>
          {importError ? (
            <p role="alert" className="mt-3 text-xs leading-5 text-red-300">
              {importError}
            </p>
          ) : null}
        </div>
      </div>

      {report ? (
        <div role="status" className="mt-4 rounded-xl border border-line bg-app/40 p-4">
          <div className="flex items-center gap-2">
            <CheckIcon className="h-4 w-4 text-accent-soft" />
            <h3 className="text-sm font-semibold text-content">{t('data.import.success')}</h3>
          </div>
          <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-4">
            {countRows.map((row) => (
              <div
                key={row.labelKey}
                className="flex items-baseline justify-between gap-2 rounded-lg border border-line bg-elevated/[0.04] px-3 py-2"
              >
                <dt className="text-xs text-content-muted">{t(row.labelKey)}</dt>
                <dd className="text-sm font-semibold text-content">{row.value}</dd>
              </div>
            ))}
          </dl>

          <div className="mt-4">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-content-muted">
              {t('data.import.skipped')}
            </h4>
            {report.skipped.length > 0 ? (
              <ul className="mt-2 space-y-1">
                {report.skipped.map((item, index) => (
                  <li
                    key={index}
                    className="break-words text-xs leading-5 text-content-muted"
                  >
                    {item}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-xs leading-5 text-content-muted">
                {t('data.import.skippedEmpty')}
              </p>
            )}
          </div>
        </div>
      ) : null}

      <ConfirmDialog
        open={pendingFile !== null}
        title={t('data.import.confirmTitle')}
        description={`${pendingFile?.name ? `${pendingFile.name} — ` : ''}${t('data.import.confirm')}`}
        confirmLabel={t('data.import.confirmSubmit')}
        danger={false}
        loading={importing}
        onConfirm={() => void handleImportConfirm()}
        onClose={() => setPendingFile(null)}
      />
    </section>
  )
}