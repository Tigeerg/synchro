import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../../auth/AuthContext'
import { useAppLanguage } from '../../i18n/useAppLanguage'
import { canSeeOwnerAnalytics } from '../../lib/analytics'
import { canSeeOwnerDiagnostics } from '../../lib/diagnostics'
import { initials } from '../../lib/format'
import { Menu, MenuItem } from '../ui/Menu'
import {
  ActivityIcon,
  ChartIcon,
  CheckIcon,
  GlobeIcon,
  LogOutIcon,
  MoreIcon,
  SettingsIcon,
} from '../ui/Icons'

export function UserMenu(): JSX.Element {
  const { t } = useTranslation()
  const { language, setLanguage, supportedLanguages } = useAppLanguage()
  const { user, logout } = useAuth()
  const navigate = useNavigate()

  async function handleLogout(): Promise<void> {
    await logout()
    navigate('/login?logged_out=1', { replace: true })
  }

  const displayName = user?.display_name || t('common.owner')
  const email = user?.email ?? ''

  return (
    <Menu
      label={t('userMenu.label')}
      direction="up"
      align="left"
      triggerClassName="flex w-full items-center gap-2.5 rounded-xl px-2 py-2 text-left hover:bg-elevated/[0.05]"
      trigger={
        <>
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-accent/25 to-mint/20 text-xs font-semibold text-accent-soft">
            {initials(displayName)}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-medium text-content">{displayName}</span>
            <span className="block truncate text-[11px] text-content-muted">{email}</span>
          </span>
          <MoreIcon className="h-4 w-4 shrink-0 text-content-muted" />
        </>
      }
      panelClassName="w-60"
    >
      {(close) => (
        <>
          <div className="px-3 py-2">
            <p className="truncate text-xs text-content-muted">{t('userMenu.signedInAs')}</p>
            <p className="truncate text-sm text-content">{email}</p>
          </div>
          <div className="my-1 border-t border-line" />
          <MenuItem
            icon={<SettingsIcon />}
            onClick={() => {
              close()
              navigate('/settings')
            }}
          >
            {t('userMenu.settings')}
          </MenuItem>
          {canSeeOwnerAnalytics(user) ? (
            <MenuItem
              icon={<ChartIcon />}
              onClick={() => {
                close()
                navigate('/admin/analytics')
              }}
            >
              {t('userMenu.analytics')}
            </MenuItem>
          ) : null}
          {canSeeOwnerDiagnostics(user) ? (
            <MenuItem
              icon={<ActivityIcon />}
              onClick={() => {
                close()
                navigate('/admin/diagnostics')
              }}
            >
              {t('userMenu.diagnostics')}
            </MenuItem>
          ) : null}
          <div className="my-1 border-t border-line" />
          <div className="px-3 py-1.5">
            <p className="flex items-center gap-1.5 text-[11px] uppercase tracking-wide text-content-muted">
              <GlobeIcon className="h-3.5 w-3.5" />
              {t('userMenu.languageHeading')}
            </p>
          </div>
          {supportedLanguages.map((value) => (
            <MenuItem
              key={value}
              icon={value === language ? <CheckIcon /> : undefined}
              onClick={() => {
                setLanguage(value)
                close()
              }}
            >
              {t(`languages.${value}`)}
            </MenuItem>
          ))}
          <div className="my-1 border-t border-line" />
          <MenuItem icon={<LogOutIcon />} danger onClick={() => void handleLogout()}>
            {t('userMenu.logout')}
          </MenuItem>
        </>
      )}
    </Menu>
  )
}
