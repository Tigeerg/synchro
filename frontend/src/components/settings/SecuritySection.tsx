import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { authApi } from '../../api/endpoints'
import { ApiError, toUserMessage } from '../../api/errors'
import { writeTokens } from '../../auth/tokens'
import { Button } from '../ui/Button'
import { Input } from '../ui/Input'
import { CheckIcon, KeyIcon } from '../ui/Icons'

export const MIN_PASSWORD_LENGTH = 8

/** Pure validation result; keys map to i18n in the component. */
export interface PasswordFormErrors {
  /** New password is shorter than the minimum allowed length. */
  short: boolean
  /** The repeated password does not match the new one. */
  mismatch: boolean
}

export function validatePasswordChange(
  newPassword: string,
  confirmPassword: string,
): PasswordFormErrors {
  return {
    short: newPassword.length < MIN_PASSWORD_LENGTH,
    mismatch: newPassword !== confirmPassword,
  }
}

export function SecuritySection(): JSX.Element {
  const { t } = useTranslation()
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [fieldErrors, setFieldErrors] = useState<PasswordFormErrors>({
    short: false,
    mismatch: false,
  })
  const [busy, setBusy] = useState(false)
  const [success, setSuccess] = useState(false)
  const [error, setError] = useState<string | null>(null)

  function handleChange(
    setter: (value: string) => void,
  ): (event: React.ChangeEvent<HTMLInputElement>) => void {
    return (event) => {
      setter(event.target.value)
      setFieldErrors({ short: false, mismatch: false })
      setSuccess(false)
      setError(null)
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setError(null)
    setSuccess(false)

    const errors = validatePasswordChange(newPassword, confirmPassword)
    setFieldErrors(errors)
    if (errors.short || errors.mismatch) {
      return
    }

    setBusy(true)
    try {
      const tokens = await authApi.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      })
      // The backend rotates the session tokens on password change; adopt the new pair.
      writeTokens(tokens)
      setCurrentPassword('')
      setNewPassword('')
      setConfirmPassword('')
      setSuccess(true)
    } catch (reason: unknown) {
      if (reason instanceof ApiError && (reason.status === 400 || reason.status === 403)) {
        setError(t('security.errorCurrent'))
      } else {
        setError(toUserMessage(reason))
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      aria-labelledby="security-title"
      aria-busy={busy || undefined}
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-center gap-2">
        <KeyIcon className="h-4 w-4 text-accent-soft" />
        <h2 id="security-title" className="text-sm font-semibold text-content">
          {t('security.title')}
        </h2>
      </div>
      <p className="mt-2 text-xs leading-5 text-content-muted">{t('security.description')}</p>

      <form className="mt-4 space-y-3" onSubmit={(event) => void handleSubmit(event)} noValidate>
        <Input
          id="security-current-password"
          type="password"
          autoComplete="current-password"
          label={t('security.currentPassword')}
          value={currentPassword}
          onChange={handleChange(setCurrentPassword)}
          disabled={busy}
        />
        <Input
          id="security-new-password"
          type="password"
          autoComplete="new-password"
          label={t('security.newPassword')}
          value={newPassword}
          onChange={handleChange(setNewPassword)}
          error={fieldErrors.short ? t('security.errorShort') : null}
          disabled={busy}
        />
        <Input
          id="security-confirm-password"
          type="password"
          autoComplete="new-password"
          label={t('security.confirmPassword')}
          value={confirmPassword}
          onChange={handleChange(setConfirmPassword)}
          error={fieldErrors.mismatch ? t('security.errorMismatch') : null}
          disabled={busy}
        />

        {error ? (
          <p role="alert" className="text-sm leading-5 text-red-300">
            {error}
          </p>
        ) : null}

        <div className="flex items-center gap-3 pt-1">
          <Button
            type="submit"
            variant="primary"
            loading={busy}
            disabled={!currentPassword || !newPassword || !confirmPassword || busy}
          >
            {busy ? t('security.submitting') : t('security.submit')}
          </Button>
          {success ? (
            <p role="status" className="inline-flex items-center gap-1.5 text-sm text-accent-soft">
              <CheckIcon className="h-4 w-4" />
              {t('security.success')}
            </p>
          ) : null}
        </div>
      </form>
    </section>
  )
}
