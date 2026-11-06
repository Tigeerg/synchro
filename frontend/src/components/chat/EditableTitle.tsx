import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PencilIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'

interface EditableTitleProps {
  title: string
  onSave: (title: string) => Promise<boolean>
}

export function EditableTitle({ title, onSave }: EditableTitleProps): JSX.Element {
  const { t } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(title)
  const [saving, setSaving] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!editing) {
      setDraft(title)
    }
  }, [editing, title])

  useEffect(() => {
    if (editing) {
      const timer = window.setTimeout(() => {
        inputRef.current?.focus()
        inputRef.current?.select()
      }, 0)
      return () => window.clearTimeout(timer)
    }
    return undefined
  }, [editing])

  async function save(): Promise<void> {
    if (saving) {
      return
    }
    const nextTitle = draft.trim()
    if (!nextTitle || nextTitle === title) {
      setDraft(title)
      setEditing(false)
      return
    }
    setSaving(true)
    const saved = await onSave(nextTitle)
    setSaving(false)
    if (!saved) {
      setDraft(title)
    }
    setEditing(false)
  }

  if (editing) {
    return (
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <input
          ref={inputRef}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              void save()
            } else if (event.key === 'Escape') {
              setDraft(title)
              setEditing(false)
            }
          }}
          onBlur={() => void save()}
          maxLength={200}
          disabled={saving}
          aria-label={t('chat.chatTitleAria')}
          className="min-w-0 flex-1 rounded-lg border border-accent/40 bg-ink-950/80 px-2 py-1 text-base font-semibold text-slate-100 focus:outline-none focus:ring-2 focus:ring-accent/25"
        />
        {saving ? <Spinner size="sm" /> : null}
      </div>
    )
  }

  return (
    <h1 className="min-w-0 flex-1">
      <button
        type="button"
        onClick={() => setEditing(true)}
        className="group flex min-w-0 max-w-full items-center gap-2 rounded-lg px-1 py-0.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        title={t('chat.editTitle')}
      >
        <span className="truncate text-base font-semibold text-slate-100 sm:text-lg">
          {title || t('common.untitled')}
        </span>
        <PencilIcon className="h-3.5 w-3.5 shrink-0 text-slate-400 opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" />
      </button>
    </h1>
  )
}
