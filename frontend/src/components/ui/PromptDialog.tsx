import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button } from './Button'
import { Modal } from './Modal'

interface PromptDialogProps {
  open: boolean
  title: string
  label: string
  placeholder?: string
  initialValue?: string
  confirmLabel?: string
  cancelLabel?: string
  loading?: boolean
  /** Failure of the last submit, shown inside this dialog (BUG-035). */
  error?: string | null
  onConfirm: (value: string) => void
  onClose: () => void
}

export function PromptDialog({
  open,
  title,
  label,
  placeholder,
  initialValue = '',
  confirmLabel,
  cancelLabel,
  loading = false,
  error = null,
  onConfirm,
  onClose,
}: PromptDialogProps): JSX.Element {
  const { t } = useTranslation()
  const [value, setValue] = useState(initialValue)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (open) {
      setValue(initialValue ?? '')
      const id = window.setTimeout(() => inputRef.current?.select(), 0)
      return () => window.clearTimeout(id)
    }
  }, [open, initialValue])

  const submit = (): void => {
    const trimmed = value.trim()
    if (trimmed && !loading) {
      onConfirm(trimmed)
    }
  }

  const resolvedConfirmLabel = confirmLabel ?? t('common.save')
  const resolvedCancelLabel = cancelLabel ?? t('common.cancel')

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!loading) {
          onClose()
        }
      }}
      title={title}
      size="sm"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={loading}>
            {resolvedCancelLabel}
          </Button>
          <Button
            variant="primary"
            onClick={submit}
            loading={loading}
            disabled={!value.trim()}
          >
            {resolvedConfirmLabel}
          </Button>
        </>
      }
    >
      {error ? (
        <p
          role="alert"
          className="mb-3 rounded-lg border border-red-500/25 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          {error}
        </p>
      ) : null}
      <label className="block">
        <span className="sr-only">{label}</span>
        <input
          ref={inputRef}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && value.trim() && !loading) {
              event.preventDefault()
              submit()
            }
          }}
          placeholder={placeholder}
          className="w-full rounded-lg border border-line bg-elevated/[0.06] px-3 py-2 text-sm text-content placeholder:text-content-muted focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-accent"
        />
      </label>
    </Modal>
  )
}
