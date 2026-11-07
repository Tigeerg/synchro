import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { API_BASE_URL } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { DeviceKeys } from '../components/settings/DeviceKeys'
import { OAuthLinks } from '../components/settings/OAuthLinks'
import { ProviderProfilesSection } from '../components/settings/ProviderProfilesSection'
import { UsagePanel } from '../components/settings/UsagePanel'
import { VoiceSettingsSection } from '../components/settings/VoiceSettingsSection'
import { useShell } from '../components/layout/ShellContext'
import { Button } from '../components/ui/Button'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import {
  CheckIcon,
  ChevronLeftIcon,
  GlobeIcon,
  LogOutIcon,
  MenuIcon,
  SparklesIcon,
} from '../components/ui/Icons'
import { cn } from '../lib/cn'
import { useAppLanguage } from '../i18n/useAppLanguage'
import { useWorkspace } from '../workspace/WorkspaceContext'

export function SettingsPage(): JSX.Element {
  const { t } = useTranslation()
  const { language, setLanguage, supportedLanguages } = useAppLanguage()
  const { user, logout } = useAuth()
  const { provider } = useWorkspace()
  const { openSidebar } = useShell()
  const navigate = useNavigate()
  const [logoutOpen, setLogoutOpen] = useState(false)
  const [loggingOut, setLoggingOut] = useState(false)

  async function handleLogout(): Promise<void> {
    setLoggingOut(true)
    await logout()
    navigate('/login?logged_out=1', { replace: true })
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <header className="flex items-center gap-2 border-b border-white/[0.14] px-3 py-2.5 sm:px-5">
        <Button
          variant="ghost"
          size="icon"
          className="lg:hidden"
          onClick={openSidebar}
          aria-label={t('common.openChats')}
        >
          <MenuIcon />
        </Button>
        <Link
          to="/"
          className="inline-flex h-9 items-center gap-1 rounded-xl px-2 text-sm text-slate-400 transition-colors hover:bg-white/5 hover:text-slate-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ChevronLeftIcon className="h-4 w-4" />
          {t('settings.backToChats')}
        </Link>
        <h1 className="text-base font-semibold text-slate-100">{t('settings.title')}</h1>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl space-y-4 px-3 py-5 sm:px-6 sm:py-8">
          <div>
            <h2 className="text-lg font-semibold text-slate-50">{t('settings.accountTitle')}</h2>
            <p className="mt-1 text-sm text-slate-400">
              {user?.display_name || t('common.owner')} · {user?.email}
            </p>
          </div>

          <UsagePanel />
          <ProviderProfilesSection />
          <OAuthLinks />
          <DeviceKeys />
          <VoiceSettingsSection />

          <section
            aria-labelledby="language-title"
            className="rounded-2xl border border-white/[0.14] bg-white/[0.05] p-5"
          >
            <div className="flex items-center gap-2">
              <GlobeIcon className="h-4 w-4 text-accent-soft" />
              <h2 id="language-title" className="text-sm font-semibold text-slate-100">
                {t('settings.languageTitle')}
              </h2>
            </div>
            <p className="mt-2 text-xs leading-5 text-slate-400">
              {t('settings.languageDescription')}
            </p>
            <div
              role="group"
              aria-label={t('settings.languageGroup')}
              className="mt-3 grid gap-2 sm:grid-cols-2"
            >
              {supportedLanguages.map((value) => {
                const active = value === language
                return (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setLanguage(value)}
                    className={cn(
                      'flex items-center justify-between gap-3 rounded-xl border px-3 py-2.5 text-left text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
                      active
                        ? 'border-accent/30 bg-accent/[0.08] text-slate-100'
                        : 'border-white/[0.14] bg-white/[0.05] text-slate-300 hover:border-white/15 hover:bg-white/[0.08]',
                    )}
                  >
                    <span>{t(`languages.${value}`)}</span>
                    {active ? <CheckIcon className="h-4 w-4 text-accent-soft" /> : null}
                  </button>
                )
              })}
            </div>
          </section>

          <section
            aria-labelledby="about-title"
            className="rounded-2xl border border-white/[0.14] bg-white/[0.05] p-5"
          >
            <div className="flex items-center gap-2">
              <SparklesIcon className="h-4 w-4 text-accent-soft" />
              <h2 id="about-title" className="text-sm font-semibold text-slate-100">
                {t('settings.aboutTitle')}
              </h2>
            </div>
            <dl className="mt-4 space-y-2.5 text-sm">
              <div className="flex items-center justify-between gap-4">
                <dt className="text-slate-400">{t('settings.version')}</dt>
                <dd className="font-mono text-xs text-slate-200">{__APP_VERSION__}</dd>
              </div>
              <div className="flex items-center justify-between gap-4">
                <dt className="text-slate-400">{t('settings.api')}</dt>
                <dd className="truncate font-mono text-xs text-slate-300">{API_BASE_URL}</dd>
              </div>
              <div className="flex items-center justify-between gap-4">
                <dt className="text-slate-400">{t('settings.provider')}</dt>
                <dd className="text-xs text-slate-300">
                  {provider === 'mock'
                    ? t('settings.providerMock')
                    : provider === 'openai_compatible'
                      ? t('settings.providerOpenAiCompatible')
                      : provider === 'gemini_direct'
                        ? t('settings.providerGeminiDirect')
                        : provider === 'anthropic_direct'
                          ? t('settings.providerAnthropicDirect')
                          : provider || t('settings.providerUnknown')}
                </dd>
              </div>
            </dl>
            <p className="mt-4 rounded-xl border border-white/[0.14] bg-ink-950/40 px-3 py-2.5 text-xs leading-5 text-slate-400">
              {t('settings.installHint')}
            </p>
          </section>

          <div className="flex justify-end pb-4">
            <Button
              variant="danger"
              onClick={() => setLogoutOpen(true)}
              icon={<LogOutIcon />}
            >
              {t('settings.logout')}
            </Button>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={logoutOpen}
        title={t('settings.logoutTitle')}
        description={t('settings.logoutDescription')}
        confirmLabel={t('settings.logoutConfirm')}
        loading={loggingOut}
        onConfirm={() => void handleLogout()}
        onClose={() => setLogoutOpen(false)}
      />
    </div>
  )
}
