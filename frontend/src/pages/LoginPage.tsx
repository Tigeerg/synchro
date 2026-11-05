import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { toUserMessage } from '../api/errors'
import { AuthShell } from '../components/auth/AuthShell'
import { Button } from '../components/ui/Button'
import { AlertIcon } from '../components/ui/Icons'
import { Input } from '../components/ui/Input'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function LoginPage(): JSX.Element {
  const { t } = useTranslation()
  const { login } = useAuth()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const expired = searchParams.get('expired') === '1'
  const loggedOut = searchParams.get('logged_out') === '1'

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setError(null)
    if (!EMAIL_PATTERN.test(email.trim())) {
      setError(t('auth.login.invalidEmail'))
      return
    }
    if (!password) {
      setError(t('auth.login.passwordRequired'))
      return
    }
    setLoading(true)
    try {
      await login(email.trim(), password)
      navigate('/', { replace: true })
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }

  return (
    <AuthShell
      title={t('auth.login.title')}
      subtitle={t('auth.login.subtitle')}
      footer={
        <>
          {t('auth.login.prompt')}{' '}
          <Link
            to="/register"
            className="font-medium text-accent-soft underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {t('auth.login.link')}
          </Link>
        </>
      }
    >
      <form onSubmit={(event) => void handleSubmit(event)} className="space-y-4" noValidate>
        {expired ? (
          <div role="status" className="rounded-xl border border-amber-400/20 bg-amber-400/10 px-3 py-2 text-sm text-amber-100">
            {t('auth.login.expired')}
          </div>
        ) : null}
        {loggedOut ? (
          <div role="status" className="rounded-xl border border-mint/20 bg-mint/10 px-3 py-2 text-sm text-mint-soft">
            {t('auth.login.loggedOut')}
          </div>
        ) : null}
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
          label={t('auth.login.emailLabel')}
          type="email"
          inputMode="email"
          autoComplete="username"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          placeholder={t('auth.login.emailPlaceholder')}
          maxLength={320}
          autoFocus
          required
        />
        <Input
          label={t('auth.login.passwordLabel')}
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          placeholder={t('auth.login.passwordPlaceholder')}
          maxLength={128}
          required
        />
        <Button type="submit" variant="primary" className="w-full" loading={loading}>
          {t('auth.login.submit')}
        </Button>
      </form>
    </AuthShell>
  )
}
