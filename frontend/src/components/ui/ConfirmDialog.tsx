import { useTranslation } from 'react-i18next'
import { Button } from './Button'
import { Modal } from './Modal'

interface ConfirmDialogProps {
  open: boolean
  title: string
  description: string
  confirmLabel?: string
  cancelLabel?: string
  danger?: boolean
  loading?: boolean
  onConfirm: () => void
  onClose: () => void
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel,
  cancelLabel,
  danger = true,
  loading = false,
  onConfirm,
  onClose,
}: ConfirmDialogProps): JSX.Element {
  const { t } = useTranslation()
  const resolvedConfirmLabel = confirmLabel ?? t('common.delete')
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
          <Button variant={danger ? 'danger' : 'primary'} onClick={onConfirm} loading={loading}>
            {resolvedConfirmLabel}
          </Button>
        </>
      }
    >
      <p className="text-sm leading-6 text-content-muted">{description}</p>
    </Modal>
  )
}
