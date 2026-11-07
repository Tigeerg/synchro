import { useTranslation } from 'react-i18next'
import { useTheme } from './ThemeProvider'
import { THEME_SETTINGS } from '../lib/theme'
import { cn } from '../lib/cn'

interface ThemeSwitchProps {
  className?: string
}

/**
 * Compact three-way theme selector (System / Dark / Light). Mirrors the
 * LanguageSwitch group so it stays keyboard-accessible and consistent.
 */
export function ThemeSwitch({ className }: ThemeSwitchProps): JSX.Element {
  const { t } = useTranslation()
  const { theme, setTheme } = useTheme()

  return (
    <div
      role="group"
      aria-label={t('settings.themeGroup')}
      className={cn(
        'inline-flex items-center gap-1 rounded-xl border border-line bg-surface-muted p-1',
        className,
      )}
    >
      {THEME_SETTINGS.map((value) => {
        const active = value === theme
        return (
          <button
            key={value}
            type="button"
            aria-pressed={active}
            onClick={() => setTheme(value)}
            className={cn(
              'rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
              active
                ? 'bg-elevated/10 text-content shadow-sm'
                : 'text-content-muted hover:bg-elevated/[0.06] hover:text-content',
            )}
          >
            {t(`theme.${value}`)}
          </button>
        )
      })}
    </div>
  )
}