import { useCallback, useEffect, useRef, useState, type ClipboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import i18n from '../../i18n'
import type { BugReport, BugSeverity, BugStatus } from '../../api/types'
import { bugReportsApi } from '../../api/endpoints'
import { getLastRequestId } from '../../api/client'
import { toUserMessage } from '../../api/errors'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { AlertIcon, CloseIcon, PaperclipIcon } from '../ui/Icons'

const MAX_SCREENSHOTS = 5
const MAX_FILES = 5
const MAX_BYTES = 10 * 1024 * 1024
const MAX_FILE_BYTES = 25 * 1024 * 1024
const SEVERITIES: BugSeverity[] = ['low', 'medium', 'high', 'critical']
// Document types accepted alongside screenshots (a saved chat, a report, a zip).
const DOC_EXTENSIONS = ['pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'rtf', 'txt', 'md', 'csv', 'json', 'zip', 'odt', 'ods', 'odp']

function isDocument(file: File): boolean {
  const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
  return DOC_EXTENSIONS.includes(ext)
}

function statusClass(status: BugStatus): string {
  switch (status) {
    case 'fixed':
      return 'bg-emerald-400/15 text-emerald-300'
    case 'rejected':
      return 'bg-rose-400/15 text-rose-300'
    case 'in_progress':
      return 'bg-sky-400/15 text-sky-300'
    case 'triaged':
      return 'bg-amber-400/15 text-amber-300'
    default:
      return 'bg-elevated/[0.12] text-content-muted'
  }
}

interface AttachedFile {
  file: File
  /** Object URL for image previews; null for documents. */
  preview: string | null
  kind: 'image' | 'file'
}

function collectContext(): Record<string, unknown> {
  const version = typeof __APP_VERSION__ === 'string' ? __APP_VERSION__ : 'unknown'
  return {
    app_version: version,
    locale: i18n.language,
    user_agent: typeof navigator !== 'undefined' ? navigator.userAgent : null,
    url: typeof window !== 'undefined' ? window.location.pathname + window.location.search : null,
    viewport:
      typeof window !== 'undefined' ? `${window.innerWidth}x${window.innerHeight}` : null,
    timezone:
      typeof Intl !== 'undefined' ? Intl.DateTimeFormat().resolvedOptions().timeZone : null,
    last_request_id: getLastRequestId(),
  }
}

/**
 * "Report a problem" dialog (Step 2.11.1): free-text description with a few
 * optional fields, an explicit consent for masked server logs, and screenshots
 * that can be pasted straight from the clipboard with Ctrl+V.
 */
export function BugReportDialog({
  open,
  onClose,
}: {
  open: boolean
  onClose: () => void
}): JSX.Element {
  const { t } = useTranslation()
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [detailsOpen, setDetailsOpen] = useState(false)
  const [steps, setSteps] = useState('')
  const [expected, setExpected] = useState('')
  const [actual, setActual] = useState('')
  const [severity, setSeverity] = useState<BugSeverity>('medium')
  const [includeLogs, setIncludeLogs] = useState(false)
  const [files, setFiles] = useState<AttachedFile[]>([])
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [created, setCreated] = useState<BugReport | null>(null)
  const [mine, setMine] = useState<BugReport[]>([])
  const [mineOpen, setMineOpen] = useState(false)
  const filesRef = useRef(files)
  filesRef.current = files

  const reset = useCallback(() => {
    for (const item of filesRef.current) {
      if (item.preview) {
        URL.revokeObjectURL(item.preview)
      }
    }
    setTitle('')
    setDescription('')
    setSteps('')
    setExpected('')
    setActual('')
    setSeverity('medium')
    setIncludeLogs(false)
    setFiles([])
    setError(null)
    setCreated(null)
    setSubmitting(false)
    setDetailsOpen(false)
  }, [])

  useEffect(() => {
    if (!open) {
      reset()
    }
  }, [open, reset])

  // Re-issue #13: let the user see their own report history.
  useEffect(() => {
    if (!open) {
      return
    }
    let alive = true
    void bugReportsApi
      .listMine()
      .then((data) => {
        if (alive) {
          setMine(data.items)
        }
      })
      .catch(() => {
        // History is a convenience; a failed load must not block the form.
      })
    return () => {
      alive = false
    }
  }, [open])

  /**
   * Attach screenshots (images) and documents (a saved chat/report, a zip).
   * Images keep an object URL for a thumbnail; documents render as a chip.
   * Shared screenshot/file cap keeps a report small.
   */
  function addFiles(incoming: FileList | File[]): void {
    const accepted: AttachedFile[] = []
    for (const file of Array.from(incoming)) {
      const isImage = file.type.startsWith('image/')
      if (isImage) {
        if (file.size > MAX_BYTES) {
          setError(t('bugReport.fileTooLarge'))
          continue
        }
        accepted.push({ file, preview: URL.createObjectURL(file), kind: 'image' })
      } else if (isDocument(file)) {
        if (file.size > MAX_FILE_BYTES) {
          setError(t('bugReport.fileTooLarge'))
          continue
        }
        accepted.push({ file, preview: null, kind: 'file' })
      } else {
        continue
      }
    }
    if (accepted.length === 0) {
      return
    }
    setFiles((current) => [...current, ...accepted].slice(0, MAX_SCREENSHOTS + MAX_FILES))
  }

  function handlePaste(event: ClipboardEvent): void {
    const items = event.clipboardData?.items
    if (!items) {
      return
    }
    const pasted: File[] = []
    for (const item of Array.from(items)) {
      if (item.kind === 'file' && item.type.startsWith('image/')) {
        const file = item.getAsFile()
        if (file) {
          pasted.push(file)
        }
      }
    }
    if (pasted.length > 0) {
      event.preventDefault()
      addFiles(pasted)
    }
  }

  function removeFile(file: File): void {
    setFiles((current) => {
      const target = current.find((item) => item.file === file)
      if (target?.preview) {
        URL.revokeObjectURL(target.preview)
      }
      return current.filter((item) => item.file !== file)
    })
  }

  async function handleSubmit(): Promise<void> {
    const text = description.trim()
    if (!text) {
      setError(t('bugReport.descriptionRequired'))
      return
    }
    const resolvedTitle = title.trim() || text.split('\n')[0].slice(0, 120)
    setSubmitting(true)
    setError(null)
    try {
      const report = await bugReportsApi.create({
        title: resolvedTitle,
        description: text,
        steps: steps.trim() || null,
        expected: expected.trim() || null,
        actual: actual.trim() || null,
        severity,
        context: collectContext(),
        include_logs: includeLogs,
      })
      let latest = report
      for (const item of files) {
        latest = await bugReportsApi.uploadScreenshot(report.id, item.file, item.file.name)
      }
      setCreated(latest)
      void bugReportsApi
        .listMine()
        .then((data) => setMine(data.items))
        .catch(() => undefined)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSubmitting(false)
    }
  }

  const footer = created ? (
    <Button variant="primary" size="sm" onClick={onClose}>
      {t('bugReport.close')}
    </Button>
  ) : (
    <>
      <Button variant="ghost" size="sm" onClick={onClose} disabled={submitting}>
        {t('common.cancel')}
      </Button>
      <Button variant="primary" size="sm" onClick={() => void handleSubmit()} disabled={submitting}>
        {submitting ? t('bugReport.submitting') : t('bugReport.submit')}
      </Button>
    </>
  )

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={created ? t('bugReport.successTitle') : t('bugReport.title')}
      description={created ? undefined : t('bugReport.intro')}
      size="lg"
      footer={footer}
    >
      {created ? (
        <div className="space-y-2">
          <p className="text-sm text-content">{t('bugReport.successBody')}</p>
          <p className="rounded-xl border border-line bg-surface/60 px-3 py-2 font-mono text-sm text-content">
            {created.public_id}
          </p>
        </div>
      ) : (
        <div className="space-y-3" onPaste={handlePaste}>
          <label className="block space-y-1">
            <span className="text-xs font-medium text-content-muted">{t('bugReport.titleLabel')}</span>
            <input
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder={t('bugReport.titlePlaceholder')}
              maxLength={200}
              className="w-full rounded-lg border border-line bg-surface/80 px-3 py-2 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
          </label>

          <label className="block space-y-1">
            <span className="text-xs font-medium text-content-muted">
              {t('bugReport.descriptionLabel')}
            </span>
            <textarea
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder={t('bugReport.descriptionPlaceholder')}
              rows={4}
              maxLength={20_000}
              className="w-full resize-y rounded-lg border border-line bg-surface/80 px-3 py-2 text-sm text-content placeholder:text-content-muted focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
            />
          </label>

          {mine.length > 0 ? (
            <div className="rounded-xl border border-line bg-surface/40">
              <button
                type="button"
                onClick={() => setMineOpen((value) => !value)}
                aria-expanded={mineOpen}
                className="flex w-full items-center justify-between gap-2 px-3 py-2 text-xs font-medium text-content-muted hover:text-content focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent"
              >
                <span>{t('bugReport.myReports', { count: mine.length })}</span>
                <span aria-hidden="true">{mineOpen ? '−' : '+'}</span>
              </button>
              {mineOpen ? (
                <ul className="max-h-48 divide-y divide-line overflow-y-auto border-t border-line">
                  {mine.map((report) => (
                    <li key={report.id} className="flex items-center gap-2 px-3 py-2 text-xs">
                      <span className="shrink-0 font-mono text-content-muted">{report.public_id}</span>
                      <span className="min-w-0 flex-1 truncate text-content" title={report.title}>
                        {report.title}
                      </span>
                      <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] ${statusClass(report.status)}`}>
                        {t(`bugReport.status.${report.status}`)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}

          <button
            type="button"
            onClick={() => setDetailsOpen((value) => !value)}
            className="text-xs font-medium text-accent-soft hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {detailsOpen ? t('bugReport.hideDetails') : t('bugReport.showDetails')}
          </button>

          {detailsOpen ? (
            <div className="space-y-3 rounded-xl border border-line bg-surface/40 p-3">
              <label className="block space-y-1">
                <span className="text-xs text-content-muted">{t('bugReport.stepsLabel')}</span>
                <textarea
                  value={steps}
                  onChange={(event) => setSteps(event.target.value)}
                  rows={2}
                  maxLength={5_000}
                  className="w-full resize-y rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-sm text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
                />
              </label>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="block space-y-1">
                  <span className="text-xs text-content-muted">{t('bugReport.expectedLabel')}</span>
                  <textarea
                    value={expected}
                    onChange={(event) => setExpected(event.target.value)}
                    rows={2}
                    maxLength={5_000}
                    className="w-full resize-y rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-sm text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="text-xs text-content-muted">{t('bugReport.actualLabel')}</span>
                  <textarea
                    value={actual}
                    onChange={(event) => setActual(event.target.value)}
                    rows={2}
                    maxLength={5_000}
                    className="w-full resize-y rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-sm text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
                  />
                </label>
              </div>
              <label className="block space-y-1">
                <span className="text-xs text-content-muted">{t('bugReport.severityLabel')}</span>
                <select
                  value={severity}
                  onChange={(event) => setSeverity(event.target.value as BugSeverity)}
                  className="w-full rounded-lg border border-line bg-surface/80 px-3 py-1.5 text-sm text-content focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20"
                >
                  {SEVERITIES.map((value) => (
                    <option key={value} value={value}>
                      {t(`bugReport.severity.${value}`)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          ) : null}

          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-xs text-content-muted hover:border-accent/40 hover:text-content">
                <PaperclipIcon className="h-3.5 w-3.5" />
                {t('bugReport.addScreenshot')}
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp,.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.rtf,.txt,.md,.csv,.json,.zip,.odt,.ods,.odp"
                  multiple
                  className="hidden"
                  onChange={(event) => {
                    if (event.target.files) {
                      addFiles(event.target.files)
                    }
                    event.target.value = ''
                  }}
                />
              </label>
              <span className="text-[11px] text-content-muted">{t('bugReport.pasteHint')}</span>
            </div>
            {files.length > 0 ? (
              <div className="flex flex-wrap gap-2">
                {files.map((item) => (
                  <div key={`${item.file.name}-${item.file.size}-${item.kind}`} className="relative">
                    {item.preview ? (
                      <img
                        src={item.preview}
                        alt={t('bugReport.screenshotAlt')}
                        className="h-16 w-24 rounded-lg border border-line object-cover"
                      />
                    ) : (
                      <div className="flex h-16 w-24 flex-col items-center justify-center gap-1 overflow-hidden rounded-lg border border-line bg-surface/60 px-1 text-center">
                        <PaperclipIcon className="h-4 w-4 text-content-muted" />
                        <span className="w-full truncate text-[10px] text-content-muted" title={item.file.name}>
                          {item.file.name}
                        </span>
                      </div>
                    )}
                    <button
                      type="button"
                      onClick={() => removeFile(item.file)}
                      aria-label={t('bugReport.removeScreenshot')}
                      className="absolute -right-1.5 -top-1.5 flex h-5 w-5 items-center justify-center rounded-full border border-line bg-surface text-content-muted hover:text-red-300"
                    >
                      <CloseIcon className="h-3 w-3" />
                    </button>
                  </div>
                ))}
              </div>
            ) : null}
          </div>

          <label className="flex items-start gap-2 rounded-xl border border-line bg-surface/40 px-3 py-2 text-xs text-content-muted">
            <input
              type="checkbox"
              className="mt-0.5 h-4 w-4 accent-accent"
              checked={includeLogs}
              onChange={(event) => setIncludeLogs(event.target.checked)}
            />
            <span>
              {t('bugReport.logsConsent')}
              <span className="mt-0.5 block text-[11px] text-content-muted/80">
                {t('bugReport.logsHint')}
              </span>
            </span>
          </label>

          {error ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
            >
              <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          ) : null}
        </div>
      )}
    </Modal>
  )
}
