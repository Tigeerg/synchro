import { useTranslation } from 'react-i18next'
import { useTheme } from './ThemeProvider'
import { MoonIcon, SunIcon } from '../components/ui/Icons'
import { cn } from '../lib/cn'

interface ThemeToggleProps {
  className?: string
}

/**
 * One-click light/dark toggle for the sidebar header. It flips between the two
 * concrete themes (System stays available in Settings). The choice is persisted
 * per user by ThemeProvider.
 */
export function ThemeToggle({ className }: ThemeToggleProps): JSX.Element {
  const { t } = useTranslation()
  const { theme, setTheme } = useTheme()

  // Resolve the currently effective theme for the icon/label.
  const isDark =
    theme === 'dark' ||
    (theme === 'system' &&
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-color-scheme: dark)').matches)

  function toggle(): void {
    setTheme(isDark ? 'light' : 'dark')
  }

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={isDark ? t('settings.themeToLight') : t('settings.themeToDark')}
      title={isDark ? t('settings.themeToLight') : t('settings.themeToDark')}
      aria-pressed={isDark}
      className={cn(
        'flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-content-muted transition-colors hover:bg-elevated/[0.06] hover:text-content focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
        className,
      )}
    >
      {isDark ? <SunIcon className="h-4 w-4" /> : <MoonIcon className="h-4 w-4" />}
    </button>
  )
}
