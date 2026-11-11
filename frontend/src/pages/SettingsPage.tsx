import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { API_BASE_URL } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { DevicesSection } from '../components/settings/DevicesSection'
import { DefaultProviderSection } from '../components/settings/DefaultProviderSection'
import { DefaultImageModelSection } from '../components/settings/DefaultImageModelSection'
import { ModelPreferencesSection } from '../components/settings/ModelPreferencesSection'
import { OAuthLinks } from '../components/settings/OAuthLinks'
import { ProviderProfilesSection } from '../components/settings/ProviderProfilesSection'
import { SecuritySection } from '../components/settings/SecuritySection'
import { UsagePanel } from '../components/settings/UsagePanel'
import { VoiceSettingsSection } from '../components/settings/VoiceSettingsSection'
import { DataSection } from '../components/settings/DataSection'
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
import { ThemeSwitch } from '../theme/ThemeSwitch'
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
      <header className="flex items-center gap-2 border-b border-line px-3 py-2.5 sm:px-5">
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
          className="inline-flex h-9 items-center gap-1 rounded-xl px-2 text-sm text-content-muted transition-colors hover:bg-elevated/5 hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ChevronLeftIcon className="h-4 w-4" />
          {t('settings.backToChats')}
        </Link>
        <h1 className="text-base font-semibold text-content">{t('settings.title')}</h1>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl space-y-4 px-3 py-5 sm:px-6 sm:py-8">
          <div>
            <h2 className="text-lg font-semibold text-content">{t('settings.accountTitle')}</h2>
            <p className="mt-1 text-sm text-content-muted">
              {user?.display_name || t('common.owner')} · {user?.email}
            </p>
          </div>

          <UsagePanel />
          <ProviderProfilesSection />
          <DefaultProviderSection />
          <DefaultImageModelSection />
          <ModelPreferencesSection />
          <SecuritySection />
          <OAuthLinks />
          <DevicesSection />
          <VoiceSettingsSection />
          <DataSection />

          <section
            aria-labelledby="language-title"
            className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
          >
            <div className="flex items-center gap-2">
              <GlobeIcon className="h-4 w-4 text-accent-soft" />
              <h2 id="language-title" className="text-sm font-semibold text-content">
                {t('settings.languageTitle')}
              </h2>
            </div>
            <p className="mt-2 text-xs leading-5 text-content-muted">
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
                        ? 'border-accent/30 bg-accent/[0.08] text-content'
                        : 'border-line bg-elevated/[0.05] text-content-muted hover:border-line hover:bg-elevated/[0.08]',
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
            aria-labelledby="theme-title"
            className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
          >
            <div className="flex items-center gap-2">
              <SparklesIcon className="h-4 w-4 text-accent-soft" />
              <h2 id="theme-title" className="text-sm font-semibold text-content">
                {t('settings.themeTitle')}
              </h2>
            </div>
            <p className="mt-2 text-xs leading-5 text-content-muted">
              {t('settings.themeDescription')}
            </p>
            <div className="mt-3">
              <ThemeSwitch />
            </div>
          </section>

          <section
            aria-labelledby="about-title"
            className="rounded-2xl border border-line bg-elevated/[0.05] p-5"
          >
            <div className="flex items-center gap-2">
              <SparklesIcon className="h-4 w-4 text-accent-soft" />
              <h2 id="about-title" className="text-sm font-semibold text-content">
                {t('settings.aboutTitle')}
              </h2>
            </div>
            <dl className="mt-4 space-y-2.5 text-sm">
              <div className="flex items-center justify-between gap-4">
                <dt className="text-content-muted">{t('settings.version')}</dt>
                <dd className="font-mono text-xs text-content">{__APP_VERSION__}</dd>
              </div>
              <div className="flex items-center justify-between gap-4">
                <dt className="text-content-muted">{t('settings.api')}</dt>
                <dd className="truncate font-mono text-xs text-content-muted">{API_BASE_URL}</dd>
              </div>
              <div className="flex items-center justify-between gap-4">
                <dt className="text-content-muted">{t('settings.provider')}</dt>
                <dd className="text-xs text-content-muted">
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
            <p className="mt-4 rounded-xl border border-line bg-app/40 px-3 py-2.5 text-xs leading-5 text-content-muted">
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
