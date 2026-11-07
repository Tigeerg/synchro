import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router-dom'
import { authApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { OAuthLink, OAuthProvider, OAuthProviderId } from '../../api/types'
import { oauthReasonKey } from '../../lib/oauthHash'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { AlertIcon, CheckIcon, KeyIcon } from '../ui/Icons'

export function OAuthLinks(): JSX.Element {
  const { t } = useTranslation()
  const location = useLocation()
  const [providers, setProviders] = useState<OAuthProvider[]>([])
  const [links, setLinks] = useState<OAuthLink[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState<OAuthProviderId | null>(null)
  const [toDisconnect, setToDisconnect] = useState<OAuthProviderId | null>(null)
  const [disconnecting, setDisconnecting] = useState(false)

  const linkByProvider = new Map(links.map((link) => [link.provider, link]))

  useEffect(() => {
    let cancelled = false

    async function load(): Promise<void> {
      setLoading(true)
      setError(null)
      try {
        const [providerData, linkData] = await Promise.all([
          authApi.oauthProviders(),
          authApi.oauthLinks(),
        ])
        if (!cancelled) {
          setProviders(providerData.items)
          setLinks(linkData.items)
        }
      } catch (caught) {
        if (!cancelled) {
          setError(toUserMessage(caught))
        }
      } finally {
        if (!cancelled) {
          setLoading(false)
        }
      }
    }

    void load()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    const hash = location.hash
    if (!hash) {
      return
    }
    const params = new URLSearchParams(hash.startsWith('#') ? hash.slice(1) : hash)
    const oauth = params.get('oauth')
    const clearHash = (): void => {
      window.history.replaceState(null, '', window.location.pathname + window.location.search)
    }
    if (oauth === 'linked') {
      clearHash()
      setError(null)
      setNotice(t('settings.oauth.linkedNotice'))
    } else if (oauth === 'error') {
      clearHash()
      setNotice(null)
      setError(t(oauthReasonKey(params.get('reason'))))
    }
  }, [location.hash, t])

  async function handleConnect(provider: OAuthProviderId): Promise<void> {
    setError(null)
    setNotice(null)
    setBusy(provider)
    try {
      const { url } = await authApi.oauthStart(provider, 'link')
      window.location.assign(url)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setBusy(null)
    }
  }

  async function handleDisconnect(): Promise<void> {
    if (!toDisconnect) {
      return
    }
    setDisconnecting(true)
    setError(null)
    try {
      await authApi.oauthUnlink(toDisconnect)
      setNotice(t('settings.oauth.disconnectedNotice'))
      setLinks((previous) => previous.filter((link) => link.provider !== toDisconnect))
      setToDisconnect(null)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setDisconnecting(false)
    }
  }

  return (
    <section
      aria-labelledby="oauth-title"
      className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
    >
      <div className="flex items-center gap-2">
        <KeyIcon className="h-4 w-4 text-accent-soft" />
        <h2 id="oauth-title" className="text-sm font-semibold text-content">
          {t('settings.oauth.title')}
        </h2>
      </div>
      <p className="mt-2 text-xs leading-5 text-content-muted">
        {t('settings.oauth.description')}
      </p>

      {error ? (
        <div
          role="alert"
          className="mt-3 flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : null}
      {notice ? (
        <div
          role="status"
          className="mt-3 rounded-xl border border-mint/20 bg-mint/10 px-3 py-2 text-sm text-mint-soft"
        >
          {notice}
        </div>
      ) : null}

      {loading ? (
        <p className="mt-4 text-sm text-content-muted">{t('settings.oauth.loading')}</p>
      ) : (
        <div className="mt-3 space-y-2">
          {providers.map(({ provider, enabled }) => {
            const link = linkByProvider.get(provider)
            const name = t(`settings.oauth.names.${provider}`)
            return (
              <div
                key={provider}
                className="flex items-center justify-between gap-3 rounded-xl border border-line bg-elevated/[0.04] px-3 py-2.5"
              >
                <div className="flex min-w-0 items-center gap-2">
                  <span className="truncate text-sm text-content">{name}</span>
                  {link ? (
                    <span className="inline-flex shrink-0 items-center gap-1 text-xs text-mint-soft">
                      <CheckIcon className="h-3.5 w-3.5" />
                      {t('settings.oauth.connected')}
                    </span>
                  ) : enabled ? (
                    <span className="shrink-0 text-xs text-content-muted">
                      {t('settings.oauth.notConnected')}
                    </span>
                  ) : (
                    <span className="shrink-0 text-xs text-content-muted">
                      {t('settings.oauth.disabled')}
                    </span>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  {link?.email ? (
                    <span className="hidden truncate text-xs text-content-muted sm:block">
                      {link.email}
                    </span>
                  ) : null}
                  {link ? (
                    <Button
                      size="sm"
                      variant="danger"
                      aria-label={t('settings.oauth.disconnectAria', { provider: name })}
                      onClick={() => setToDisconnect(provider)}
                    >
                      {t('settings.oauth.disconnect')}
                    </Button>
                  ) : enabled ? (
                    <Button
                      size="sm"
                      loading={busy === provider}
                      aria-label={t('settings.oauth.connectAria', { provider: name })}
                      onClick={() => void handleConnect(provider)}
                    >
                      {t('settings.oauth.connect')}
                    </Button>
                  ) : null}
                </div>
              </div>
            )
          })}
        </div>
      )}

      <ConfirmDialog
        open={toDisconnect !== null}
        title={t('settings.oauth.disconnectTitle', { provider: toDisconnect ? t(`settings.oauth.names.${toDisconnect}`) : '' })}
        description={t('settings.oauth.disconnectDescription')}
        confirmLabel={t('settings.oauth.disconnectConfirm')}
        loading={disconnecting}
        onConfirm={() => void handleDisconnect()}
        onClose={() => setToDisconnect(null)}
      />
    </section>
  )
}