import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { authApi } from '../api/endpoints'
import { toUserMessage } from '../api/errors'
import type { OAuthProviderId } from '../api/types'
import { useAuth } from '../auth/AuthContext'
import { oauthReasonKey, parseOAuthHash } from '../lib/oauthHash'
import { AuthShell } from '../components/auth/AuthShell'
import { Button } from '../components/ui/Button'
import { AlertIcon } from '../components/ui/Icons'
import { Input } from '../components/ui/Input'
import { Modal } from '../components/ui/Modal'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function LoginPage(): JSX.Element {
  const { t } = useTranslation()
  const { login, adoptTokens } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [forgotOpen, setForgotOpen] = useState(false)
  const [providers, setProviders] = useState<{ provider: OAuthProviderId; enabled: boolean }[]>([])
  const [oauthBusy, setOauthBusy] = useState<OAuthProviderId | null>(null)

  const expired = searchParams.get('expired') === '1'
  const loggedOut = searchParams.get('logged_out') === '1'

  useEffect(() => {
    let cancelled = false
    authApi
      .oauthProviders()
      .then((data) => {
        if (!cancelled) {
          setProviders(data.items)
        }
      })
      .catch((caught) => {
        if (!cancelled) {
          setError(toUserMessage(caught))
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    const hash = location.hash
    if (!hash) {
      return
    }
    const result = parseOAuthHash(hash)
    const clearHash = (): void => {
      window.history.replaceState(null, '', window.location.pathname + window.location.search)
    }
    if (result.status === 'ok') {
      clearHash()
      setError(null)
      void adoptTokens(result.access, result.refresh)
        .then(() => navigate('/', { replace: true }))
        .catch((caught) => setError(toUserMessage(caught)))
    } else if (result.status === 'not_linked') {
      clearHash()
      setError(null)
      setError(t('auth.oauth.notLinked'))
    } else if (result.status === 'error') {
      clearHash()
      setError(null)
      setError(t(oauthReasonKey(result.reason)))
    }
  }, [location.hash, adoptTokens, navigate, t])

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

  async function handleOAuthStart(provider: OAuthProviderId): Promise<void> {
    setError(null)
    setOauthBusy(provider)
    try {
      const { url } = await authApi.oauthStart(provider, 'login')
      window.location.assign(url)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setOauthBusy(null)
    }
  }

  const enabledProviders = providers.filter((provider) => provider.enabled)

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
        <button
          type="button"
          onClick={() => setForgotOpen(true)}
          className="w-full text-center text-sm text-content-muted underline-offset-4 hover:text-content hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {t('auth.login.forgot')}
        </button>
      </form>

      <Modal
        open={forgotOpen}
        onClose={() => setForgotOpen(false)}
        title={t('auth.login.forgotTitle')}
        footer={
          <Button variant="primary" onClick={() => setForgotOpen(false)}>
            {t('auth.login.forgotClose')}
          </Button>
        }
      >
        <p className="text-sm text-content-muted">{t('auth.login.forgotText')}</p>
      </Modal>

      {enabledProviders.length > 0 ? (
        <div className="mt-6">
          <p
            id="oauth-login-label"
            className="mb-3 text-center text-xs uppercase tracking-wider text-content-muted"
          >
            {t('auth.oauth.or')}
          </p>
          <div
            role="group"
            aria-labelledby="oauth-login-label"
            className="grid gap-2"
          >
            {enabledProviders.map(({ provider }) => (
              <Button
                key={provider}
                variant="secondary"
                className="w-full"
                loading={oauthBusy === provider}
                onClick={() => void handleOAuthStart(provider)}
              >
                {t(`auth.oauth.names.${provider}`)}
              </Button>
            ))}
          </div>
        </div>
      ) : null}
    </AuthShell>
  )
}