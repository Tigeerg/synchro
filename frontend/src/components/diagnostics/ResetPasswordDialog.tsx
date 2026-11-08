import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { adminApi } from '../../api/endpoints'
import { normalizeError, toUserMessage } from '../../api/errors'
import type { AdminPasswordResetResponse } from '../../api/types'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { CopyButton } from '../ui/CopyButton'
import { Input } from '../ui/Input'
import { Modal } from '../ui/Modal'

const MIN_PASSWORD_LENGTH = 10
type ResetMode = 'generate' | 'custom'

interface ResetPasswordDialogProps {
  open: boolean
  onClose: () => void
  userId: string
  email: string
}

/**
 * Owner-only "reset password" flow for one user. Defaults to server-side
 * generation; the owner may pick a password of their own (min 10 chars).
 * The returned password is held in state only while the dialog is open and is
 * cleared once it closes.
 */
export function ResetPasswordDialog({
  open,
  onClose,
  userId,
  email,
}: ResetPasswordDialogProps): JSX.Element | null {
  const { t } = useTranslation()
  const [mode, setMode] = useState<ResetMode>('generate')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<AdminPasswordResetResponse | null>(null)

  useEffect(() => {
    if (open) {
      setMode('generate')
      setPassword('')
      setError(null)
      setBusy(false)
      setResult(null)
    }
  }, [open])

  async function handleConfirm(): Promise<void> {
    setError(null)
    if (mode === 'custom' && password.trim().length < MIN_PASSWORD_LENGTH) {
      setError(t('admin.resetPassword.resetTooShort'))
      return
    }
    setBusy(true)
    try {
      const payload = mode === 'custom' ? { new_password: password.trim() } : {}
      const data = await adminApi.resetPassword(userId, payload)
      setResult(data)
    } catch (reason) {
      const normalized = normalizeError(reason)
      setError(
        normalized.status >= 400
          ? `${t('admin.resetPassword.resetError')} ${toUserMessage(reason)}`
          : toUserMessage(reason),
      )
    } finally {
      setBusy(false)
    }
  }

  function handleClose(): void {
    // Drop the password as soon as the dialog is closed.
    setResult(null)
    setPassword('')
    onClose()
  }

  const done = result != null

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title={t('admin.resetPassword.resetTitle')}
      description={email}
      footer={
        done ? (
          <Button variant="primary" onClick={handleClose}>
            {t('common.done')}
          </Button>
        ) : (
          <div className="flex flex-wrap items-center justify-end gap-2">
            <Button variant="ghost" onClick={handleClose} disabled={busy}>
              {t('common.cancel')}
            </Button>
            <Button
              variant="primary"
              onClick={() => void handleConfirm()}
              loading={busy}
              aria-label={t('admin.resetPassword.resetConfirm')}
            >
              {t('admin.resetPassword.resetConfirm')}
            </Button>
          </div>
        )
      }
    >
      {done ? (
        <div className="space-y-4">
          <p role="status" className="text-sm text-content">
            {t('admin.resetPassword.resetDone', { email: result.email })}
          </p>
          <div className="rounded-2xl border border-line bg-elevated/[0.05] p-4">
            <p className="text-xs text-content-muted">{t('admin.resetPassword.resetNewPassword')}</p>
            <div className="mt-0.5 flex items-center gap-2">
              <code className="min-w-0 flex-1 break-all font-mono text-sm text-content">{result.password}</code>
              <CopyButton text={result.password} label={t('admin.resetPassword.resetCopy')} copiedLabel={t('admin.resetPassword.resetCopied')} showLabel />
            </div>
          </div>
          <p role="note" className="text-xs text-amber-200">
            {t('admin.resetPassword.resetHint')}
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <fieldset>
            <legend className="sr-only">{t('admin.resetPassword.resetTitle')}</legend>
            <div role="radiogroup" aria-label={t('admin.resetPassword.resetTitle')} className="grid gap-2 sm:grid-cols-2">
              <button
                type="button"
                role="radio"
                aria-checked={mode === 'generate'}
                onClick={() => {
                  setMode('generate')
                  setError(null)
                }}
                className={cn(
                  'rounded-xl border px-4 py-3 text-left text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  mode === 'generate'
                    ? 'border-accent bg-accent/[0.14] text-content'
                    : 'border-line text-content-muted hover:text-content',
                )}
              >
                {t('admin.resetPassword.resetGenerate')}
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={mode === 'custom'}
                onClick={() => {
                  setMode('custom')
                  setError(null)
                }}
                className={cn(
                  'rounded-xl border px-4 py-3 text-left text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  mode === 'custom'
                    ? 'border-accent bg-accent/[0.14] text-content'
                    : 'border-line text-content-muted hover:text-content',
                )}
              >
                {t('admin.resetPassword.resetCustom')}
              </button>
            </div>
          </fieldset>

          {mode === 'custom' ? (
            <Input
              label={t('admin.resetPassword.resetNewPassword')}
              type="password"
              autoComplete="new-password"
              value={password}
              maxLength={128}
              onChange={(event) => setPassword(event.target.value)}
              placeholder={t('admin.resetPassword.resetNewPassword')}
              error={error ? error : null}
            />
          ) : null}

          {error && mode !== 'custom' ? (
            <p role="alert" className="text-sm text-red-300">{error}</p>
          ) : null}
        </div>
      )}
    </Modal>
  )
}