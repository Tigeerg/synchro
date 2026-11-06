import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MAX_SUMMARY_LENGTH } from '../../lib/constants'
import { BookIcon, PencilIcon } from '../ui/Icons'
import { Button } from '../ui/Button'
import { Textarea } from '../ui/Input'

interface SummaryPanelProps {
  summary: string | null
  open: boolean
  onSave: (summary: string | null) => Promise<boolean>
}

export function SummaryPanel({ summary, open, onSave }: SummaryPanelProps): JSX.Element | null {
  const { t } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(summary ?? '')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!open) {
      setEditing(false)
      setDraft(summary ?? '')
    }
  }, [open, summary])

  useEffect(() => {
    if (open && !editing) {
      setDraft(summary ?? '')
    }
  }, [editing, open, summary])

  if (!open) {
    return null
  }

  async function handleSave(): Promise<void> {
    setSaving(true)
    const nextSummary = draft.trim() ? draft.trim() : null
    const saved = await onSave(nextSummary)
    setSaving(false)
    if (saved) {
      setEditing(false)
    }
  }

  return (
    <section
      aria-label={t('summary.aria')}
      className="shrink-0 border-b border-white/[0.14] bg-ink-900/40 px-3 py-3 animate-fade-in sm:px-5"
    >
      <div className="mx-auto max-w-3xl">
        <div className="flex items-center gap-2">
          <BookIcon className="h-4 w-4 text-accent-soft" />
          <h2 className="text-sm font-medium text-slate-100">{t('summary.title')}</h2>
          <span className="text-[11px] text-slate-400">{t('summary.oldPart')}</span>
          <div className="ml-auto flex items-center gap-1.5">
            {editing ? (
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setDraft(summary ?? '')
                    setEditing(false)
                  }}
                  disabled={saving}
                >
                  {t('summary.cancel')}
                </Button>
                <Button size="sm" variant="primary" onClick={() => void handleSave()} loading={saving}>
                  {t('summary.save')}
                </Button>
              </>
            ) : (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setEditing(true)}
                icon={<PencilIcon className="h-3.5 w-3.5" />}
              >
                {t('summary.edit')}
              </Button>
            )}
          </div>
        </div>

        <div className="mt-2">
          {editing ? (
            <>
              <Textarea
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                maxLength={MAX_SUMMARY_LENGTH}
                rows={6}
                aria-label={t('summary.textAria')}
                placeholder={t('summary.placeholder')}
                className="min-h-[140px] bg-ink-950/60 text-sm"
              />
              <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-slate-400">
                <span>{t('summary.emptyHint')}</span>
                <span>
                  {draft.length} / {MAX_SUMMARY_LENGTH}
                </span>
              </div>
            </>
          ) : summary ? (
            <p className="max-h-52 overflow-y-auto whitespace-pre-wrap rounded-xl border border-white/[0.14] bg-ink-950/40 px-3 py-2.5 text-sm leading-6 text-slate-300">
              {summary}
            </p>
          ) : (
            <p className="rounded-xl border border-dashed border-white/[0.16] px-3 py-2.5 text-sm text-slate-400">
              {t('summary.noSummary')}
            </p>
          )}
        </div>
      </div>
    </section>
  )
}
