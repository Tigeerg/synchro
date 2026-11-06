import { useTranslation } from 'react-i18next'
import type { ProviderProfile } from '../../api/types'
import { selectableProviderProfiles } from '../../lib/providers'
import { ChevronDownIcon } from '../ui/Icons'

interface ChatProviderSelectProps {
  profiles: ProviderProfile[]
  value: string | null
  disabled?: boolean
  onChange: (providerProfileId: string | null) => void
}

/**
 * API provider picker for a standalone chat. The empty option means the global
 * server provider; a project chat inherits its provider and never uses this.
 */
export function ChatProviderSelect({
  profiles,
  value,
  disabled = false,
  onChange,
}: ChatProviderSelectProps): JSX.Element {
  const { t } = useTranslation()
  const options = selectableProviderProfiles(profiles, value)
  const hasValue = value === null || options.some((profile) => profile.id === value)

  return (
    <div className="flex min-w-0 shrink-0 items-center gap-1.5">
      <label
        htmlFor="chat-provider-select"
        className="shrink-0 text-[11px] uppercase tracking-wide text-slate-400"
      >
        {t('chat.providerSelectLabel')}
      </label>
      <div className="relative min-w-0">
        <select
          id="chat-provider-select"
          value={value ?? ''}
          onChange={(event) => onChange(event.target.value || null)}
          disabled={disabled}
          aria-label={t('chat.providerSelectAria')}
          className="h-8 w-full min-w-0 appearance-none rounded-lg border border-white/[0.14] bg-ink-850 py-0 pl-2.5 pr-7 text-xs text-slate-200 transition-colors hover:border-white/15 focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20 disabled:opacity-60"
        >
          <option value="">{t('chat.providerSelectDefault')}</option>
          {!hasValue && value ? <option value={value}>{value}</option> : null}
          {options.map((profile) => (
            <option key={profile.id} value={profile.id}>
              {profile.name}
            </option>
          ))}
        </select>
        <ChevronDownIcon className="pointer-events-none absolute right-1.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
      </div>
    </div>
  )
}
