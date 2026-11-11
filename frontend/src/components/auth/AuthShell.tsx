import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Logo } from '../brand/Logo'
import { LanguageSwitch } from '../ui/LanguageSwitch'

interface AuthShellProps {
  title: string
  subtitle: string
  children: ReactNode
  footer: ReactNode
}

const FEATURE_KEYS = [
  'auth.features.models',
  'auth.features.history',
  'auth.features.order',
  'auth.features.install',
] as const

export function AuthShell({ title, subtitle, children, footer }: AuthShellProps): JSX.Element {
  const { t } = useTranslation()

  return (
    <div className="relative flex min-h-[100dvh] overflow-hidden bg-app text-content">
      <div className="absolute right-4 top-4 z-10 sm:right-6 sm:top-6">
        <LanguageSwitch />
      </div>
      <div
        className="pointer-events-none absolute -left-32 -top-32 h-96 w-96 rounded-full bg-accent/10 blur-[120px]"
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute -bottom-40 right-0 h-[28rem] w-[28rem] rounded-full bg-mint/[0.07] blur-[140px]"
        aria-hidden="true"
      />

      <div className="relative hidden w-1/2 flex-col justify-between border-r border-line bg-elevated/[0.06] p-10 lg:flex xl:p-14">
        <Logo />
        <div className="max-w-lg">
          <h1 className="text-balance text-4xl font-semibold leading-tight tracking-tight text-content xl:text-5xl">
            {t('auth.heroTitle')}
          </h1>
          <p className="mt-5 text-base leading-7 text-content-muted">{t('auth.heroText')}</p>
          <ul className="mt-8 space-y-3.5">
            {FEATURE_KEYS.map((featureKey) => (
              <li key={featureKey} className="flex items-start gap-3 text-sm text-content-muted">
                <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-gradient-to-r from-accent to-mint" />
                <span>{t(featureKey)}</span>
              </li>
            ))}
          </ul>
        </div>
        <p className="text-xs text-content-muted">{t('auth.privacy')}</p>
      </div>

      <div className="relative flex min-h-[100dvh] w-full flex-col justify-center px-4 pb-[max(2.5rem,env(safe-area-inset-bottom))] pt-[max(2.5rem,env(safe-area-inset-top))] sm:px-8 lg:w-1/2">
        <div className="mb-8 flex justify-center lg:hidden">
          <Logo />
        </div>
        <div className="mx-auto w-full max-w-[420px] animate-fade-up">
          <div className="rounded-3xl border border-line bg-surface/90 p-6 shadow-panel sm:bg-surface/70 sm:backdrop-blur-xl sm:p-8">
            <h2 className="text-2xl font-semibold tracking-tight text-content">{title}</h2>
            <p className="mt-2 text-sm leading-6 text-content-muted">{subtitle}</p>
            <div className="mt-6">{children}</div>
          </div>
          <div className="mt-5 text-center text-sm text-content-muted">{footer}</div>
        </div>
      </div>
    </div>
  )
}
