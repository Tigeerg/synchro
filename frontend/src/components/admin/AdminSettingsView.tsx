import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { adminApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  AdminSettings,
  AdminSettingsPatch,
  DefaultTier,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Input } from '../ui/Input'
import { AlertIcon, CheckIcon, RefreshIcon } from '../ui/Icons'

const TIERS: DefaultTier[] = ['byok', 'managed', 'trial']

function tierLabelKey(tier: DefaultTier): string {
  return 'admin.settings.tier.' + tier
}

/** Numeric field values held as strings so the user can clear a field while typing. */
interface Draft {
  invite_only: boolean
  default_tier: DefaultTier
  default_quota_tokens: string
  default_quota_rub: string
  trial_days: string
  trial_quota_tokens: string
  trial_quota_rub: string
  openrouter_rub_per_usd: string
}

/** Convert a nullable numeric editable value to an editable string; empty when unset. */
function numStr(value: number | null | undefined): string {
  return value == null ? '' : String(value)
}

/** Build a draft from the editable part. `null` (no limit) maps to ''. */
function draftFromEditable(editable: AdminSettings['editable']): Draft {
  return {
    invite_only: editable.invite_only,
    default_tier: editable.default_tier,
    default_quota_tokens: numStr(editable.default_quota_tokens),
    default_quota_rub: numStr(editable.default_quota_rub),
    trial_days: numStr(editable.trial_days),
    trial_quota_tokens: numStr(editable.trial_quota_tokens),
    trial_quota_rub: numStr(editable.trial_quota_rub),
    openrouter_rub_per_usd: numStr(editable.openrouter_rub_per_usd),
  }
}

type QuotaParse = { ok: true; value: number | null } | { ok: false }

/** Optional non-negative number: empty -> `null` (no limit), invalid -> `{ok:false}`. */
function parseQuota(value: string): QuotaParse {
  if (value.trim() === '') {
    return { ok: true, value: null }
  }
  const parsed = Number(value)
  if (!Number.isFinite(parsed) || parsed < 0) {
    return { ok: false }
  }
  return { ok: true, value: parsed }
}

/**
 * Admin tab «Настройки» (Step A5.3): three independently-saved sections —
 * registration, default quotas, trial period — plus a read-only env block.
 * Each section sends only its own fields via `PATCH`.
 */
export function AdminSettingsView(): JSX.Element {
  const { t } = useTranslation()
  const [data, setData] = useState<AdminSettings | null>(null)
  const [loading, setLoading] = useState(true)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [error, setError] = useState<string | null>(null)

  // Per-section feedback and confirm pacing.
  const sectionsState = {
    registration: useSectionState(),
    quota: useSectionState(),
    trial: useSectionState(),
    providers: useSectionState(),
  }

  // Which section is pending confirmation, and the patch to send.
  const [pending, setPending] = useState<{
    section: 'registration' | 'quota' | 'trial' | 'providers'
    patch: AdminSettingsPatch
  } | null>(null)

  function load(quiet = false): void {
    if (!quiet) {
      setLoading(true)
    }
    setError(null)
    adminApi.settings
      .get()
      .then((settings) => {
        setData(settings)
        setDraft(draftFromEditable(settings.editable))
        setLoading(false)
      })
      .catch((reason: unknown) => {
        setError(toUserMessage(reason))
        setLoading(false)
      })
  }

  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  function setField<K extends keyof Draft>(key: K, value: Draft[K]): void {
    setDraft((current) => (current ? { ...current, [key]: value } : current))
    // Any edit invalidates all pending saved/success flags.
    sectionsState.registration.reset()
    sectionsState.quota.reset()
    sectionsState.trial.reset()
  }

  /** Validate & build the PATCH for the registration section. */
  function registrationPatch(): AdminSettingsPatch {
    return {
      invite_only: draft!.invite_only,
      default_tier: draft!.default_tier,
    }
  }

  /** Validate & build the PATCH for the default-quota section; sets its error on failure. */
  function quotaPatch(): AdminSettingsPatch | null {
    const tokens = parseQuota(draft!.default_quota_tokens)
    const rub = parseQuota(draft!.default_quota_rub)
    if (!tokens.ok || !rub.ok) {
      sectionsState.quota.setError(t('admin.settings.invalidNumber'))
      return null
    }
    sectionsState.quota.setError(null)
    return {
      default_quota_tokens: tokens.value,
      default_quota_rub: rub.value,
    }
  }

  /** Validate & build the PATCH for the trial section; sets its error on failure. */
  function trialPatch(): AdminSettingsPatch | null {
    if (draft!.trial_days.trim() === '') {
      sectionsState.trial.setError(t('admin.settings.trialDaysRequired'))
      return null
    }
    const days = parseQuota(draft!.trial_days)
    const tokens = parseQuota(draft!.trial_quota_tokens)
    const rub = parseQuota(draft!.trial_quota_rub)
    if (!days.ok || !tokens.ok || !rub.ok) {
      sectionsState.trial.setError(t('admin.settings.invalidNumber'))
      return null
    }
    sectionsState.trial.setError(null)
    return {
      trial_days: days.value as number,
      trial_quota_tokens: tokens.value,
      trial_quota_rub: rub.value,
    }
  }

  /** Validate & build the PATCH for the providers section (OpenRouter rate). */
  function providersPatch(): AdminSettingsPatch | null {
    const rate = parseQuota(draft!.openrouter_rub_per_usd)
    if (!rate.ok) {
      sectionsState.providers.setError(t('admin.settings.invalidNumber'))
      return null
    }
    sectionsState.providers.setError(null)
    return { openrouter_rub_per_usd: rate.value }
  }

  /** On save click: build that section's patch and open its confirm dialog. */
  function handleSaveRequest(section: 'registration' | 'quota' | 'trial' | 'providers'): void {
    let patch: AdminSettingsPatch | null = null
    if (section === 'registration') {
      patch = registrationPatch()
    } else if (section === 'quota') {
      patch = quotaPatch()
    } else if (section === 'providers') {
      patch = providersPatch()
    } else {
      patch = trialPatch()
    }
    if (patch) {
      sectionsState[section].setError(null)
      sectionsState[section].setSaved(false)
      setPending({ section, patch })
    }
  }

  async function handleConfirm(): Promise<void> {
    if (!pending) {
      return
    }
    if (sectionsState[pending.section].saving) {
      return
    }
    sectionsState[pending.section].setSaving(true)
    setError(null)
    try {
      const settings = await adminApi.settings.update(pending.patch)
      setData(settings)
      setDraft(draftFromEditable(settings.editable))
      sectionsState[pending.section].setSaved(true)
      sectionsState[pending.section].setSaving(false)
      sectionsState[pending.section].setError(null)
      setPending(null)
    } catch (reason: unknown) {
      sectionsState[pending.section].setError(toUserMessage(reason))
      sectionsState[pending.section].setSaving(false)
    }
  }

  const readOnly = data?.read_only
  const inviteHint = draft
    ? t(draft.invite_only ? 'admin.settings.inviteOnlyHintChecked' : 'admin.settings.inviteOnlyHintUnchecked')
    : ''

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-4xl space-y-4 px-3 py-5 sm:px-6 sm:py-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-content">{t('admin.settings.title')}</h2>
            <p className="mt-1 text-sm text-content-muted">{t('admin.settings.description')}</p>
          </div>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => load(false)}
            icon={<RefreshIcon className="h-4 w-4" />}
          >
            {t('admin.settings.refresh')}
          </Button>
        </div>

        {error ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-2xl border border-red-500/20 bg-red-500/5 px-4 py-3 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        ) : null}

        {loading && draft == null ? (
          <p className="py-10 text-center text-sm text-content-muted" aria-live="polite">
            {t('admin.settings.loading')}
          </p>
        ) : draft ? (
          <div className="grid gap-4 lg:grid-cols-5">
            {/* Editable sections */}
            <div className="space-y-4 lg:col-span-3">
              {/* Registration */}
              <section
                aria-label={t('admin.settings.registrationTitle')}
                className="rounded-2xl border border-line bg-surface p-4 sm:p-5"
              >
                <h3 className="text-base font-semibold text-content">{t('admin.settings.registrationTitle')}</h3>

                <label className="mt-4 flex cursor-pointer items-start gap-2.5 rounded-xl border border-line bg-app/40 px-3 py-2.5">
                  <input
                    type="checkbox"
                    checked={draft.invite_only}
                    onChange={(event) => setField('invite_only', event.target.checked)}
                    aria-label={t('admin.settings.inviteOnlyLabel')}
                    className="mt-0.5 h-4 w-4 shrink-0 rounded border-line bg-surface accent-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                  />
                  <span className="min-w-0">
                    <span className="block text-sm text-content">{t('admin.settings.inviteOnlyLabel')}</span>
                    <span className="mt-0.5 block text-xs leading-5 text-content-muted">{inviteHint}</span>
                  </span>
                </label>

                <div className="mt-4 space-y-1.5">
                  <label htmlFor="adm-settings-tier" className="block text-sm font-medium text-content">
                    {t('admin.settings.defaultTierLabel')}
                  </label>
                  <select
                    id="adm-settings-tier"
                    value={draft.default_tier}
                    onChange={(event) => setField('default_tier', event.target.value as DefaultTier)}
                    className={cn(
                      'h-11 w-full rounded-xl border border-line bg-surface/80 px-3.5 py-0 text-sm text-content transition-colors hover:border-line focus:border-accent/60 focus:outline-none focus:ring-2 focus:ring-accent/20',
                    )}
                  >
                    {TIERS.map((value) => (
                      <option key={value} value={value}>
                        {t(tierLabelKey(value))}
                      </option>
                    ))}
                  </select>
                  <p className="text-xs text-content-muted">{t('admin.settings.defaultTierHint')}</p>
                </div>

                <SectionFeedback state={sectionsState.registration} t={t} />
                <SectionActions
                  sectionKey="registration"
                  state={sectionsState.registration}
                  onSave={() => handleSaveRequest('registration')}
                  t={t}
                />
              </section>

              {/* Default quota */}
              <section
                aria-label={t('admin.settings.defaultQuotaTitle')}
                className="rounded-2xl border border-line bg-surface p-4 sm:p-5"
              >
                <h3 className="text-base font-semibold text-content">{t('admin.settings.defaultQuotaTitle')}</h3>
                <p className="mt-1 text-xs leading-5 text-content-muted">{t('admin.settings.defaultQuotaHint')}</p>

                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <Input
                    label={t('admin.settings.tokensLabel')}
                    type="number"
                    min={0}
                    inputMode="numeric"
                    value={draft.default_quota_tokens}
                    onChange={(event) => setField('default_quota_tokens', event.target.value)}
                  />
                  <Input
                    label={t('admin.settings.rubLabel')}
                    type="number"
                    min={0}
                    inputMode="numeric"
                    value={draft.default_quota_rub}
                    onChange={(event) => setField('default_quota_rub', event.target.value)}
                  />
                </div>

                <SectionFeedback state={sectionsState.quota} t={t} />
                <SectionActions
                  sectionKey="quota"
                  state={sectionsState.quota}
                  onSave={() => handleSaveRequest('quota')}
                  t={t}
                />
              </section>

              {/* Trial */}
              <section
                aria-label={t('admin.settings.trialTitle')}
                className="rounded-2xl border border-line bg-surface p-4 sm:p-5"
              >
                <h3 className="text-base font-semibold text-content">{t('admin.settings.trialTitle')}</h3>

                <div className="mt-3 grid gap-3 sm:grid-cols-3">
                  <Input
                    label={t('admin.settings.trialDaysLabel')}
                    type="number"
                    min={0}
                    inputMode="numeric"
                    value={draft.trial_days}
                    onChange={(event) => setField('trial_days', event.target.value)}
                  />
                  <Input
                    label={t('admin.settings.trialTokensLabel')}
                    type="number"
                    min={0}
                    inputMode="numeric"
                    value={draft.trial_quota_tokens}
                    onChange={(event) => setField('trial_quota_tokens', event.target.value)}
                  />
                  <Input
                    label={t('admin.settings.trialRubLabel')}
                    type="number"
                    min={0}
                    inputMode="numeric"
                    value={draft.trial_quota_rub}
                    onChange={(event) => setField('trial_quota_rub', event.target.value)}
                  />
                </div>

                <SectionFeedback state={sectionsState.trial} t={t} />
                <SectionActions
                  sectionKey="trial"
                  state={sectionsState.trial}
                  onSave={() => handleSaveRequest('trial')}
                  t={t}
                />
              </section>

              {/* Providers / OpenRouter rate */}
              <section
                aria-label={t('admin.settings.providersTitle')}
                className="rounded-2xl border border-line bg-surface p-4 sm:p-5"
              >
                <h3 className="text-base font-semibold text-content">
                  {t('admin.settings.providersTitle')}
                </h3>
                <p className="mt-1 text-xs leading-5 text-content-muted">
                  {t('admin.settings.providersHint')}
                </p>
                <div className="mt-3">
                  <Input
                    label={t('admin.settings.openrouterRateLabel')}
                    type="number"
                    min={0}
                    step="0.01"
                    inputMode="decimal"
                    value={draft.openrouter_rub_per_usd}
                    onChange={(event) => setField('openrouter_rub_per_usd', event.target.value)}
                    placeholder="105.2"
                    hint={t('admin.settings.openrouterRateHint')}
                  />
                </div>
                <SectionFeedback state={sectionsState.providers} t={t} />
                <SectionActions
                  sectionKey="providers"
                  state={sectionsState.providers}
                  onSave={() => handleSaveRequest('providers')}
                  t={t}
                />
              </section>
            </div>

            {/* Read-only card */}
            <section
              aria-label={t('admin.settings.readOnlyTitle')}
              className="h-fit rounded-2xl border border-line bg-surface p-4 sm:p-5 lg:col-span-2"
            >
              <h3 className="text-base font-semibold text-content">{t('admin.settings.readOnlyTitle')}</h3>
              <p className="mt-1 text-xs leading-5 text-content-muted">{t('admin.settings.readOnlyHint')}</p>

              <dl className="mt-4 space-y-3 text-sm">
                <div className="flex items-baseline justify-between gap-2">
                  <dt className="text-content-muted">{t('admin.settings.editionLabel')}</dt>
                  <dd className="font-medium text-content" data-testid="settings-edition">
                    {readOnly?.edition || '—'}
                  </dd>
                </div>
                <div className="flex items-baseline justify-between gap-2">
                  <dt className="text-content-muted">{t('admin.settings.providerLabel')}</dt>
                  <dd className="text-right text-content" data-testid="settings-provider">
                    {readOnly?.default_provider
                      ? readOnly.default_provider
                      : t('admin.settings.providerNone')}
                  </dd>
                </div>
                {readOnly?.default_provider_name ? (
                  <div className="flex items-baseline justify-between gap-2">
                    <dt className="text-content-muted">{t('admin.settings.providerNameLabel')}</dt>
                    <dd className="text-right font-medium text-content" data-testid="settings-provider-name">
                      {readOnly.default_provider_name}
                    </dd>
                  </div>
                ) : null}
                <div className="flex items-baseline justify-between gap-2">
                  <dt className="text-content-muted">{t('admin.settings.modelLabel')}</dt>
                  <dd className="text-right text-content" data-testid="settings-model">
                    {readOnly?.default_model ? readOnly.default_model : t('admin.settings.modelNone')}
                  </dd>
                </div>
                <div className="flex items-baseline justify-between gap-2">
                  <dt className="text-content-muted">{t('admin.settings.providerSourceLabel')}</dt>
                  <dd className="text-right text-content" data-testid="settings-provider-source">
                    {sourceLabel(readOnly?.default_provider_source, t)}
                  </dd>
                </div>
              </dl>

              <div className="mt-4 rounded-xl border border-dashed border-line bg-app/40 px-3 py-2 text-xs leading-5 text-content-muted">
                {t('admin.settings.envNote')}
              </div>
            </section>
          </div>
        ) : null}
      </div>

      <ConfirmDialog
        open={pending != null}
        title={t('admin.settings.confirmTitle')}
        description={t('admin.settings.confirmDescription')}
        confirmLabel={t('admin.settings.confirmLabel')}
        danger
        loading={sectionsState[pending?.section ?? 'registration'].saving}
        onConfirm={() => void handleConfirm()}
        onClose={() => {
          const sec = sectionsState[pending?.section ?? 'registration']
          if (!sec.saving) {
            setPending(null)
          }
        }}
      />
    </div>
  )
}

interface SectionRegistry {
  saving: boolean
  saved: boolean
  validation: string | null
  setSaving: (v: boolean) => void
  setSaved: (v: boolean) => void
  setError: (v: string | null) => void
  reset: () => void
}

/** Per-section state + setters, isolated from other sections. */
function useSectionState(): SectionRegistry {
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [validation, setError] = useState<string | null>(null)
  return {
    saving,
    saved,
    validation,
    setSaving,
    setSaved,
    setError,
    reset: () => {
      setSaving(false)
      setSaved(false)
      setError(null)
    },
  }
}

function SectionFeedback({
  state,
  t,
}: {
  state: SectionRegistry
  t: (key: string) => string
}): JSX.Element | null {
  if (state.validation) {
    return (
      <p role="alert" className="mt-3 text-sm text-red-300">
        {state.validation}
      </p>
    )
  }
  if (state.saved) {
    return (
      <p className="mt-3 flex items-center gap-1.5 text-sm text-mint">
        <CheckIcon className="h-4 w-4 shrink-0" />
        {t('admin.settings.savedMessage')}
      </p>
    )
  }
  return null
}

function SectionActions({
  sectionKey,
  state,
  onSave,
  t,
}: {
  sectionKey: 'registration' | 'quota' | 'trial' | 'providers'
  state: SectionRegistry
  onSave: () => void
  t: (key: string) => string
}): JSX.Element {
  const labelKey = 'admin.settings.save' + capital(sectionKey)
  return (
    <div className="mt-5 flex items-center justify-end gap-2">
      <Button variant="primary" loading={state.saving} disabled={state.saving} onClick={onSave}>
        {t(labelKey)}
      </Button>
    </div>
  )
}

function capital(k: string): string {
  return k.charAt(0).toUpperCase() + k.slice(1)
}

type TFunc = (key: string) => string

function sourceLabel(source: 'platform' | 'env' | undefined, t: TFunc): string {
  if (source === 'platform') {
    return t('admin.settings.providerSourcePlatform')
  }
  if (source === 'env') {
    return t('admin.settings.providerSourceEnv')
  }
  return '—'
}
