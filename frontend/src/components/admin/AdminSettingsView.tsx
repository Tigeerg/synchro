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
}

function draftFromEditable(editable: AdminSettings['editable']): Draft {
  return {
    invite_only: editable.invite_only,
    default_tier: editable.default_tier,
    default_quota_tokens: String(editable.default_quota_tokens),
    default_quota_rub: String(editable.default_quota_rub),
    trial_days: String(editable.trial_days),
    trial_quota_tokens: String(editable.trial_quota_tokens),
    trial_quota_rub: String(editable.trial_quota_rub),
  }
}

/** Read a required non-negative number from a draft string; null when invalid/empty. */
function parseCount(value: string): number | null {
  if (value.trim() === '') {
    return null
  }
  const parsed = Number(value)
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null
}

/**
 * Admin tab «Настройки» (Step A5.3): edit registration/defaults/trial settings
 * stored in the DB, plus a read-only block of env-derived values.
 */
export function AdminSettingsView(): JSX.Element {
  const { t } = useTranslation()
  const [data, setData] = useState<AdminSettings | null>(null)
  const [loading, setLoading] = useState(true)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [saving, setSaving] = useState(false)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [validation, setValidation] = useState<string | null>(null)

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
        setSaved(false)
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
    setSaved(false)
    setDraft((current) => (current ? { ...current, [key]: value } : current))
  }

  /** Validate the whole draft; returns the PATCH body or null when invalid. */
  function buildPatch(): AdminSettingsPatch | null {
    if (!draft) {
      return null
    }
    const checks: Array<[string, string]> = [
      [draft.default_quota_tokens, 'default_quota_tokens'],
      [draft.default_quota_rub, 'default_quota_rub'],
      [draft.trial_days, 'trial_days'],
      [draft.trial_quota_tokens, 'trial_quota_tokens'],
      [draft.trial_quota_rub, 'trial_quota_rub'],
    ]
    for (const [value] of checks) {
      if (parseCount(value) === null) {
        setValidation(t('admin.settings.invalidNumber'))
        return null
      }
    }
    setValidation(null)
    const [defaultQuotaTokens, defaultQuotaRub, trialDays, trialQuotaTokens, trialQuotaRub] =
      checks.map(([value]) => parseCount(value) as number)
    return {
      invite_only: draft.invite_only,
      default_tier: draft.default_tier,
      default_quota_tokens: defaultQuotaTokens,
      default_quota_rub: defaultQuotaRub,
      trial_days: trialDays,
      trial_quota_tokens: trialQuotaTokens,
      trial_quota_rub: trialQuotaRub,
    }
  }

  function handleSaveRequest(): void {
    // Open the danger confirm dialog; the actual PATCH runs after confirmation.
    if (buildPatch() !== null) {
      setConfirmOpen(true)
    }
  }

  async function handleConfirm(): Promise<void> {
    const patch = buildPatch()
    if (!patch || saving) {
      return
    }
    setSaving(true)
    setError(null)
    try {
      const settings = await adminApi.settings.update(patch)
      setData(settings)
      setDraft(draftFromEditable(settings.editable))
      setSaved(true)
      setConfirmOpen(false)
    } catch (reason: unknown) {
      setError(toUserMessage(reason))
    } finally {
      setSaving(false)
    }
  }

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

        {saved && data ? (
          <div className="flex items-start gap-2 rounded-2xl border border-mint/25 bg-mint/10 px-4 py-3 text-sm text-content">
            <CheckIcon className="mt-0.5 h-4 w-4 shrink-0 text-mint" />
            <span>{t('admin.settings.savedMessage')}</span>
          </div>
        ) : null}

        {loading && data == null ? (
          <p className="py-10 text-center text-sm text-content-muted" aria-live="polite">
            {t('admin.settings.loading')}
          </p>
        ) : draft ? (
          <div className="grid gap-4 lg:grid-cols-5">
            {/* Editable card */}
            <section
              aria-label={t('admin.settings.editableTitle')}
              className="rounded-2xl border border-line bg-surface p-4 sm:p-5 lg:col-span-3"
            >
              <h3 className="text-base font-semibold text-content">{t('admin.settings.editableTitle')}</h3>

              {/* Registration */}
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
                  <span className="mt-0.5 block text-xs leading-5 text-content-muted">
                    {t('admin.settings.inviteOnlyHint')}
                  </span>
                </span>
              </label>

              {/* Default tier */}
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

              {/* Default quota */}
              <div className="mt-4">
                <p className="text-sm font-medium text-content">{t('admin.settings.defaultQuotaTitle')}</p>
                <div className="mt-2 grid gap-3 sm:grid-cols-2">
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
              </div>

              {/* Trial */}
              <div className="mt-4">
                <p className="text-sm font-medium text-content">{t('admin.settings.trialTitle')}</p>
                <div className="mt-2 grid gap-3 sm:grid-cols-3">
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
              </div>

              {validation ? (
                <p role="alert" className="mt-3 text-sm text-red-300">
                  {validation}
                </p>
              ) : null}

              <div className="mt-5 flex items-center justify-end gap-2">
                <Button
                  variant="primary"
                  loading={saving}
                  disabled={saving}
                  onClick={handleSaveRequest}
                >
                  {t('admin.settings.save')}
                </Button>
              </div>
            </section>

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
                    {data?.read_only.edition || '—'}
                  </dd>
                </div>
                <div className="flex items-baseline justify-between gap-2">
                  <dt className="text-content-muted">{t('admin.settings.providerLabel')}</dt>
                  <dd className="text-right text-content" data-testid="settings-provider">
                    {data?.read_only.default_provider
                      ? data.read_only.default_provider
                      : t('admin.settings.providerNone')}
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
        open={confirmOpen}
        title={t('admin.settings.confirmTitle')}
        description={t('admin.settings.confirmDescription')}
        confirmLabel={t('admin.settings.confirmLabel')}
        danger
        loading={saving}
        onConfirm={() => void handleConfirm()}
        onClose={() => {
          if (!saving) {
            setConfirmOpen(false)
          }
        }}
      />
    </div>
  )
}
