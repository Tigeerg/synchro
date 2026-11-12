import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { normalizeError, toUserMessage } from '../api/errors'
import { AuthShell } from '../components/auth/AuthShell'
import { Button } from '../components/ui/Button'
import { AlertIcon } from '../components/ui/Icons'
import { Input } from '../components/ui/Input'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const MIN_PASSWORD_LENGTH = 10

export function RegisterPage(): JSX.Element {
  const { t } = useTranslation()
  const { register } = useAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [passwordRepeat, setPasswordRepeat] = useState('')
  const [inviteCode, setInviteCode] = useState(searchParams.get('invite') ?? '')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setError(null)
    if (!EMAIL_PATTERN.test(email.trim())) {
      setError(t('auth.register.invalidEmail'))
      return
    }
    if (password.length < MIN_PASSWORD_LENGTH) {
      setError(t('auth.register.passwordTooShort', { min: MIN_PASSWORD_LENGTH }))
      return
    }
    if (password !== passwordRepeat) {
      setError(t('auth.register.passwordsMismatch'))
      return
    }
    setLoading(true)
    try {
      await register({
        email: email.trim(),
        password,
        display_name: displayName.trim() || undefined,
        invite_code: inviteCode.trim() || undefined,
      })
      navigate('/', { replace: true })
    } catch (caught) {
      if (normalizeError(caught).status === 403) {
        setError(t('auth.register.registrationClosed'))
      } else {
        setError(toUserMessage(caught))
      }
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthShell
      title={t('auth.register.title')}
      subtitle={t('auth.register.subtitle')}
      footer={
        <>
          {t('auth.register.prompt')}{' '}
          <Link
            to="/login"
            className="font-medium text-accent-soft underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {t('auth.register.link')}
          </Link>
        </>
      }
    >
      <form onSubmit={(event) => void handleSubmit(event)} className="space-y-4" noValidate>
        <div className="rounded-xl border border-accent/15 bg-accent/[0.06] px-3 py-2 text-xs leading-5 text-content-muted">
          {t('auth.register.note')}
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

        <Input
          label={t('auth.register.nameLabel')}
          type="text"
          autoComplete="name"
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
          placeholder={t('auth.register.namePlaceholder')}
          maxLength={100}
          hint={t('auth.register.nameHint')}
          autoFocus
        />
        <Input
          label={t('auth.register.emailLabel')}
          type="email"
          inputMode="email"
          autoComplete="username"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          placeholder={t('auth.register.emailPlaceholder')}
          maxLength={320}
          required
        />
        <Input
          label={t('auth.register.passwordLabel')}
          type="password"
          autoComplete="new-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          placeholder={t('auth.register.passwordPlaceholder')}
          minLength={MIN_PASSWORD_LENGTH}
          maxLength={128}
          hint={t('auth.register.passwordHint', { min: MIN_PASSWORD_LENGTH })}
          required
        />
        <Input
          label={t('auth.register.passwordRepeatLabel')}
          type="password"
          autoComplete="new-password"
          value={passwordRepeat}
          onChange={(event) => setPasswordRepeat(event.target.value)}
          placeholder={t('auth.register.passwordRepeatPlaceholder')}
          maxLength={128}
          required
        />
        <Input
          label={t('auth.register.inviteCodeLabel')}
          type="text"
          autoComplete="off"
          value={inviteCode}
          onChange={(event) => setInviteCode(event.target.value)}
          placeholder={t('auth.register.inviteCodePlaceholder')}
          hint={t('auth.register.inviteCodeHint')}
          maxLength={64}
        />
        <Button type="submit" variant="primary" className="w-full" loading={loading}>
          {t('auth.register.submit')}
        </Button>
      </form>
    </AuthShell>
  )
}
