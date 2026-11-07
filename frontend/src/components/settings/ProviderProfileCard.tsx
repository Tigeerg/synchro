import { useTranslation } from 'react-i18next'
import type { ProviderProfile } from '../../api/types'
import { cn } from '../../lib/cn'
import { providerKindKey } from '../../lib/providers'
import { Button } from '../ui/Button'
import { KeyIcon, PencilIcon, TrashIcon } from '../ui/Icons'

interface ProviderProfileCardProps {
  profile: ProviderProfile
  onEdit: (profile: ProviderProfile) => void
  onDelete: (profile: ProviderProfile) => void
}

export function ProviderProfileCard({
  profile,
  onEdit,
  onDelete,
}: ProviderProfileCardProps): JSX.Element {
  const { t } = useTranslation()
  const keyLabel = !profile.has_key
    ? t('providers.keyNotSet')
    : profile.api_key_hint
      ? t('providers.keyHint', { hint: profile.api_key_hint })
      : t('providers.keySet')

  return (
    <li className="rounded-2xl border border-line bg-elevated/[0.05] p-4">
      <div className="flex flex-wrap items-start gap-3">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-accent/15 bg-accent/[0.07] text-accent-soft">
          <KeyIcon className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="truncate text-sm font-semibold text-content">{profile.name}</h3>
            <span
              className={cn(
                'rounded-full border px-2 py-0.5 text-[10px]',
                profile.enabled
                  ? 'border-emerald-400/20 bg-emerald-400/10 text-emerald-200'
                  : 'border-line bg-elevated/[0.08] text-content-muted',
              )}
            >
              {profile.enabled ? t('providers.enabled') : t('providers.disabled')}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-content-muted">{t(providerKindKey(profile.kind))}</p>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => onEdit(profile)}
            aria-label={t('providers.editAria', { name: profile.name })}
            title={t('common.edit')}
          >
            <PencilIcon className="h-4 w-4" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => onDelete(profile)}
            aria-label={t('providers.deleteAria', { name: profile.name })}
            title={t('common.delete')}
            className="text-content-muted hover:bg-red-500/10 hover:text-red-300"
          >
            <TrashIcon className="h-4 w-4" />
          </Button>
        </div>
      </div>

      <dl className="mt-3 space-y-1.5 text-xs text-content-muted">
        <div className="flex flex-wrap items-baseline gap-x-2">
          <dt className="text-content-muted">{t('providers.keyLabel')}:</dt>
          <dd className="font-mono text-[11px] text-content-muted">{keyLabel}</dd>
        </div>
        <div className="flex flex-wrap items-baseline gap-x-2">
          <dt className="text-content-muted">{t('providers.defaultModel')}:</dt>
          <dd className="truncate font-mono text-[11px] text-content-muted">
            {profile.default_model}
          </dd>
        </div>
      </dl>

      <div className="mt-3">
        <p className="text-[11px] uppercase tracking-wide text-content-muted">
          {t('providers.modelsLabel')}
        </p>
        {profile.models.length > 0 ? (
          <ul className="mt-1.5 flex flex-wrap gap-1.5">
            {profile.models.slice(0, 4).map((model) => (
              <li
                key={model}
                className="max-w-full truncate rounded-md border border-line bg-elevated/[0.06] px-1.5 py-0.5 font-mono text-[10px] text-content-muted"
                title={model}
              >
                {model}
              </li>
            ))}
            {profile.models.length > 4 ? (
              <li className="rounded-md border border-line bg-elevated/[0.06] px-1.5 py-0.5 text-[10px] text-content-muted">
                +{profile.models.length - 4}
              </li>
            ) : null}
          </ul>
        ) : (
          <p className="mt-1 text-xs text-content-muted">{t('providers.noModels')}</p>
        )}
      </div>
    </li>
  )
}
