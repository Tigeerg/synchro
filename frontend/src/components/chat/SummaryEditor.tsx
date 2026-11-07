import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MAX_SUMMARY_LENGTH } from '../../lib/constants'
import { Button } from '../ui/Button'
import { Textarea } from '../ui/Input'
import { PencilIcon } from '../ui/Icons'

interface SummaryEditorProps {
  summary: string | null
  onSave: (summary: string | null) => Promise<boolean>
}

/** Read-only view with an inline editor for the chat's saved summary. */
export function SummaryEditor({ summary, onSave }: SummaryEditorProps): JSX.Element {
  const { t } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(summary ?? '')
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!editing) {
      setDraft(summary ?? '')
    }
  }, [editing, summary])

  async function handleSave(): Promise<void> {
    setSaving(true)
    const next = draft.trim() ? draft.trim() : null
    const saved = await onSave(next)
    setSaving(false)
    if (saved) {
      setEditing(false)
    }
  }

  if (!editing) {
    return summary ? (
      <p className="max-h-40 overflow-y-auto whitespace-pre-wrap rounded-xl border border-white/[0.14] bg-ink-950/40 px-3 py-2.5 text-sm leading-6 text-slate-300">
        {summary}
      </p>
    ) : (
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm text-slate-400">{t('summary.noSummary')}</p>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setEditing(true)}
          icon={<PencilIcon className="h-3.5 w-3.5" />}
        >
          {t('summary.edit')}
        </Button>
      </div>
    )
  }

  return (
    <div className="space-y-2">
      <Textarea
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        maxLength={MAX_SUMMARY_LENGTH}
        rows={5}
        aria-label={t('summary.textAria')}
        placeholder={t('summary.placeholder')}
        className="min-h-[120px] bg-ink-950/60 text-sm"
      />
      <div className="flex items-center justify-between gap-2 text-[11px] text-slate-400">
        <span>{t('summary.emptyHint')}</span>
        <span>
          {draft.length} / {MAX_SUMMARY_LENGTH}
        </span>
      </div>
      <div className="flex items-center justify-end gap-2">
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
      </div>
    </div>
  )
}