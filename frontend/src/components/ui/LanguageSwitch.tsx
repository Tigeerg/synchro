import { useTranslation } from 'react-i18next'
import { useAppLanguage } from '../../i18n/useAppLanguage'
import { cn } from '../../lib/cn'

interface LanguageSwitchProps {
  className?: string
}

export function LanguageSwitch({ className }: LanguageSwitchProps): JSX.Element {
  const { t } = useTranslation()
  const { language, setLanguage, supportedLanguages } = useAppLanguage()

  return (
    <div
      role="group"
      aria-label={t('settings.languageGroup')}
      className={cn(
        'inline-flex items-center rounded-lg border border-white/[0.08] bg-ink-950/50 p-0.5',
        className,
      )}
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
              'rounded-md px-2 py-1 text-[11px] font-semibold uppercase tracking-wide transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              active
                ? 'bg-white/10 text-slate-100'
                : 'text-slate-500 hover:bg-white/5 hover:text-slate-200',
            )}
          >
            {value.toUpperCase()}
          </button>
        )
      })}
    </div>
  )
}
