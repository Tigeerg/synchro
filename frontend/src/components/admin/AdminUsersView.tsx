import { useEffect, useId, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { adminApi, catalogApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  AdminUser,
  AdminUserAccessUpdate,
  PlatformProvider,
  Preset,
  Tier,
} from '../../api/types'
import { cn } from '../../lib/cn'
import { formatDateTime, formatNumber } from '../../lib/format'
import { Button } from '../ui/Button'
import { AlertIcon, BookIcon, KeyIcon, PencilIcon, RefreshIcon, SearchIcon, SettingsIcon } from '../ui/Icons'
import { controlClassName, Input } from '../ui/Input'
import { Modal } from '../ui/Modal'
import { ResetPasswordDialog } from '../diagnostics/ResetPasswordDialog'

const TIER_CLASSES: Record<Tier, string> = {
  byok: 'border-accent/30 bg-accent/10 text-accent-soft',
  managed: 'border-mint/30 bg-mint/10 text-mint',
  trial: 'border-warning/30 bg-warning/10 text-warning',
}

const TIERS: Tier[] = ['byok', 'managed', 'trial']

type Filter = Tier | 'all'

function tierLabelKey(tier: Tier): string {
  return `admin.users.tier.${tier}`
}

/** Tier filter value → status watch. Paused wins; trial tier shown as Trial. */
function statusKey(user: AdminUser): string {
  if (!user.is_active) {
    return 'paused'
  }
  if (user.tier === 'trial') {
    if (user.trial_until && new Date(user.trial_until).getTime() < Date.now()) {
      return 'trialEnded'
    }
    return 'trial'
  }
  return 'active'
}

const STATUS_CLASSES: Record<string, string> = {
  active: 'border-mint/30 bg-mint/10 text-mint',
  paused: 'border-red-500/30 bg-red-500/10 text-red-200',
  trial: 'border-warning/30 bg-warning/10 text-warning',
  trialEnded: 'border-line bg-elevated/[0.06] text-content-muted',
}

/** Convert an ISO timestamp to a local `datetime-local` value (or ''). */
function toLocalInput(iso: string | null): string {
  if (!iso) {
    return ''
  }
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  const pad = (n: number): string => String(n).padStart(2, '0')
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}`
  )
}

/** How full a quota is: 0..1 or null when there is no limit. */
function usageRatio(used: number, limit: number | null): number | null {
  if (limit == null || limit <= 0) {
    return null
  }
  return Math.min(1, used / limit)
}

/** Returns the numeric limit, or null when the user has no limit for it. */
function finiteLimit(limit: number | null): number | null {
  return limit != null && limit > 0 ? limit : null
}

/** Tier label badge — always on a single line with a consistent min width. */
function TierBadge({ tier }: { tier: Tier }): JSX.Element {
  const { t } = useTranslation()
  return (
    <span
      className={cn(
        'inline-block whitespace-nowrap rounded-full border px-2.5 py-0.5 text-[11px] font-medium leading-5',
        'min-w-[72px] text-center',
        TIER_CLASSES[tier],
      )}
    >
      {t(tierLabelKey(tier))}
    </span>
  )
}

/** Slim quota progress bar. Only rendered when a numeric limit exists. */
function SlimBar({ ratio }: { ratio: number }): JSX.Element {
  return (
    <div className="h-1 w-full overflow-hidden rounded-full bg-elevated/[0.08]">
      <div
        className="h-full rounded-full bg-accent/70"
        style={{ width: `${Math.min(100, Math.max(2, ratio * 100))}%` }}
      />
    </div>
  )
}

/** Compact «Квота» cell: current-month usage vs limit (or ∞), with slim bars. */
function QuotaCell({ user }: { user: AdminUser }): JSX.Element {
  const { t } = useTranslation()
  const tokenLimit = finiteLimit(user.monthly_token_limit)
  const costLimit = finiteLimit(user.monthly_cost_limit)
  const tokenRatio = tokenLimit ? usageRatio(user.used_tokens, tokenLimit) : null
  const costRatio = costLimit ? usageRatio(user.used_cost_rub, costLimit) : null

  return (
    <div className="space-y-1 text-xs">
      <div className="whitespace-nowrap text-content">
        {tokenLimit
          ? t('admin.users.quotaTokens', {
              used: formatNumber(Math.round(user.used_tokens)),
              limit: formatNumber(tokenLimit),
            })
          : t('admin.users.unlimited')}
      </div>
      <div className="whitespace-nowrap text-content-muted">
        {costLimit
          ? `${formatNumber(user.used_cost_rub)} / ${formatNumber(costLimit)} ₽`
          : `${t('admin.users.unlimited')} ₽`}
      </div>
      {tokenRatio !== null || costRatio !== null ? (
        <div className="w-32 space-y-0.5 pt-0.5">
          {tokenRatio !== null ? <SlimBar ratio={tokenRatio} /> : null}
          {costRatio !== null ? <SlimBar ratio={costRatio} /> : null}
        </div>
      ) : null}
    </div>
  )
}

interface RowActionsProps {
  user: AdminUser
  onEdit: (user: AdminUser) => void
  onQuota: (user: AdminUser) => void
  onPreset: (user: AdminUser) => void
  onReset: (user: AdminUser) => void
}

function RowActions({ user, onEdit, onQuota, onPreset, onReset }: RowActionsProps): JSX.Element {
  const { t } = useTranslation()
  return (
    <div className="flex items-center gap-0.5" role="group" aria-label={t('admin.users.actionsLabel')}>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => onEdit(user)}
        aria-label={t('admin.users.editAria', { email: user.email })}
      >
        <PencilIcon className="h-4 w-4" />
      </Button>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => onQuota(user)}
        aria-label={t('admin.users.quotaAria', { email: user.email })}
      >
        <SettingsIcon className="h-4 w-4" />
      </Button>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => onPreset(user)}
        aria-label={t('admin.users.presetAria', { email: user.email })}
      >
        <BookIcon className="h-4 w-4" />
      </Button>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => onReset(user)}
        aria-label={t('admin.users.resetAria', { email: user.email })}
        disabled={user.is_owner}
      >
        <KeyIcon className="h-4 w-4" />
      </Button>
    </div>
  )
}

/**
 * Admin tab «Users» (Step 2.10.2, A2.3, A5): the owner sees every account, its
 * tier, assigned platform key, quotas and spend, and can change access
 * (tier/key/trial/active), set quotas or reset the password.
 */
export function AdminUsersView(): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<AdminUser[] | null>(null)
  const [providers, setProviders] = useState<PlatformProvider[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [editTarget, setEditTarget] = useState<AdminUser | null>(null)
  const [quotaTarget, setQuotaTarget] = useState<AdminUser | null>(null)
  const [presetTarget, setPresetTarget] = useState<AdminUser | null>(null)
  const [resetTarget, setResetTarget] = useState<AdminUser | null>(null)

  function load(quiet = false): void {
    if (!quiet) {
      setLoading(true)
    }
    setError(null)
    Promise.all([adminApi.users.list(), adminApi.platformProviders.list()])
      .then(([userResult, providerResult]) => {
        setItems(userResult.items)
        setProviders(providerResult.items)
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

  const query = search.trim().toLowerCase()
  const filtered = (items ?? []).filter((user) => {
    if (filter !== 'all' && user.tier !== filter) {
      return false
    }
    if (!query) {
      return true
    }
    return (
      user.email.toLowerCase().includes(query) ||
      user.display_name.toLowerCase().includes(query)
    )
  })

  function replaceUser(next: AdminUser): void {
    if (!next) {
      void load(true)
      return
    }
    setItems((current) => (current ? current.map((u) => (u.id === next.id ? next : u)) : current))
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-5xl space-y-4 px-3 py-5 sm:px-6 sm:py-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-content">{t('admin.users.title')}</h2>
            <p className="mt-1 max-w-2xl text-sm text-content-muted">{t('admin.users.description')}</p>
          </div>
          <Button variant="secondary" size="sm" onClick={() => load(false)} icon={<RefreshIcon className="h-4 w-4" />}>
            {t('admin.users.refresh')}
          </Button>
        </div>

        <div className="flex flex-col gap-3 sm:flex-row">
          <label className="relative flex-1">
            <SearchIcon className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-content-muted" />
            <input
              type="search"
              aria-label={t('admin.users.searchLabel')}
              placeholder={t('admin.users.searchPlaceholder')}
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              className={cn(controlClassName, 'pl-9')}
            />
          </label>
          <label className="flex items-center gap-2">
            <span className="sr-only">{t('admin.users.filterLabel')}</span>
            <select
              aria-label={t('admin.users.filterLabel')}
              value={filter}
              onChange={(event) => setFilter(event.target.value as Filter)}
              className={cn(controlClassName, 'w-full sm:w-auto')}
            >
              <option value="all">{t('admin.users.filterAll')}</option>
              {TIERS.map((tier) => (
                <option key={tier} value={tier}>
                  {t(tierLabelKey(tier))}
                </option>
              ))}
            </select>
          </label>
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

        {loading && items == null ? (
          <p className="py-10 text-center text-sm text-content-muted" aria-live="polite">
            {t('admin.users.loading')}
          </p>
        ) : items && items.length === 0 ? (
          <div className="flex flex-col items-center gap-2 rounded-2xl border border-line bg-elevated/[0.05] px-4 py-12 text-center">
            <SearchIcon className="h-8 w-8 text-content-muted" />
            <p className="text-sm text-content-muted">{t('admin.users.empty')}</p>
          </div>
        ) : filtered.length === 0 ? (
          <p className="py-10 text-center text-sm text-content-muted">{t('admin.users.empty')}</p>
        ) : (
          <>
            {/* Desktop table */}
            <div className="hidden overflow-hidden rounded-2xl border border-line lg:block">
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr className="border-b border-line bg-elevated/[0.05] text-left text-[11px] uppercase tracking-wide text-content-muted">
                    <th scope="col" className="px-4 py-2.5 font-medium">{t('admin.users.colUser')}</th>
                    <th scope="col" className="px-4 py-2.5 font-medium">{t('admin.users.colTier')}</th>
                    <th scope="col" className="px-4 py-2.5 font-medium">{t('admin.users.colKey')}</th>
                    <th scope="col" className="px-4 py-2.5 font-medium">{t('admin.users.colQuota')}</th>
                    <th scope="col" className="px-4 py-2.5 font-medium">{t('admin.users.colStatus')}</th>
                    <th scope="col" className="px-4 py-2.5 font-medium">{t('admin.users.colActivity')}</th>
                    <th scope="col" className="px-4 py-2.5 text-right font-medium">{t('admin.users.actionsLabel')}</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((user) => (
                    <tr key={user.id} className="border-b border-line last:border-b-0">
                      <td className="px-4 py-3">
                        <p className="font-medium text-content">{user.email}</p>
                        <p className="text-xs text-content-muted">{user.display_name || t('admin.users.noName')}</p>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3">
                        <TierBadge tier={user.tier} />
                      </td>
                      <td className="px-4 py-3 text-content-muted">
                        {user.platform_provider_name || t('admin.users.noKey')}
                      </td>
                      <td className="px-4 py-3">
                        <QuotaCell user={user} />
                      </td>
                      <td className="px-4 py-3">
                        <span className={cn('rounded-full border px-2 py-0.5 text-[11px] font-medium', STATUS_CLASSES[statusKey(user)])}>
                          {t(`admin.users.status.${statusKey(user)}`)}
                        </span>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-content-muted">
                        {user.last_activity ? formatDateTime(user.last_activity) : t('admin.users.noActivity')}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <RowActions user={user} onEdit={setEditTarget} onQuota={setQuotaTarget} onPreset={setPresetTarget} onReset={setResetTarget} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile cards */}
            <ul className="space-y-3 lg:hidden">
              {filtered.map((user) => (
                <li key={user.id} className="rounded-2xl border border-line bg-elevated/[0.05] p-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate font-medium text-content">{user.email}</p>
                      <p className="truncate text-xs text-content-muted">{user.display_name || t('admin.users.noName')}</p>
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <TierBadge tier={user.tier} />
                        <span className={cn('rounded-full border px-2 py-0.5 text-[11px] font-medium', STATUS_CLASSES[statusKey(user)])}>
                          {t(`admin.users.status.${statusKey(user)}`)}
                        </span>
                      </div>
                    </div>
                    <RowActions user={user} onEdit={setEditTarget} onQuota={setQuotaTarget} onPreset={setPresetTarget} onReset={setResetTarget} />
                  </div>
                  <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
                    <div>
                      <dt className="text-content-muted">{t('admin.users.colKey')}</dt>
                      <dd className="mt-0.5 text-content">{user.platform_provider_name || t('admin.users.noKey')}</dd>
                    </div>
                    <div>
                      <dt className="text-content-muted">{t('admin.users.colActivity')}</dt>
                      <dd className="mt-0.5 text-content">
                        {user.last_activity ? formatDateTime(user.last_activity) : t('admin.users.noActivity')}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-content-muted">{t('admin.users.colQuota')}</dt>
                      <dd className="mt-0.5 text-content">
                        <QuotaCell user={user} />
                      </dd>
                    </div>
                    <div>
                      <dt className="text-content-muted">{t('admin.users.colCreated')}</dt>
                      <dd className="mt-0.5 text-content">{formatDateTime(user.created_at)}</dd>
                    </div>
                  </dl>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>

      <EditAccessDialog
        user={editTarget}
        providers={providers}
        onClose={() => setEditTarget(null)}
        onSaved={replaceUser}
      />

      {quotaTarget ? (
        <QuotaDialog
          user={quotaTarget}
          onClose={() => setQuotaTarget(null)}
          onSaved={() => load(true)}
        />
      ) : null}

      {presetTarget ? (
        <PresetAccessDialog user={presetTarget} onClose={() => setPresetTarget(null)} />
      ) : null}

      {resetTarget ? (
        <ResetPasswordDialog
          open
          onClose={() => setResetTarget(null)}
          userId={resetTarget.id}
          email={resetTarget.email}
        />
      ) : null}
    </div>
  )
}

interface EditAccessDialogProps {
  user: AdminUser | null
  providers: PlatformProvider[]
  onClose: () => void
  onSaved: (next: AdminUser) => void
}

function EditAccessDialog({
  user,
  providers,
  onClose,
  onSaved,
}: EditAccessDialogProps): JSX.Element | null {
  const { t } = useTranslation()
  const formId = useId()
  const [tier, setTier] = useState<Tier>('byok')
  const [keyId, setKeyId] = useState('')
  const [trial, setTrial] = useState('')
  const [active, setActive] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!user) {
      return
    }
    setTier(user.tier)
    setKeyId(user.platform_provider_id ?? '')
    setTrial(toLocalInput(user.trial_until))
    setActive(user.is_active)
    setError(null)
    setLoading(false)
  }, [user])

  if (!user) {
    return null
  }

  // Hoist the non-null id: TypeScript drops narrowing of the prop inside the
  // nested submit closure.
  const userId = user.id

  // Only enabled keys can be assigned, plus the currently assigned one (which
  // may be disabled/removed) so the select value always matches an option.
  const selectable = providers.filter(
    (provider) => provider.enabled || provider.id === user.platform_provider_id,
  )

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (loading) {
      return
    }
    setError(null)
    setLoading(true)
    const payload: AdminUserAccessUpdate = {
      tier,
      platform_provider_id: keyId ? keyId : null,
      trial_until: tier === 'trial' ? (trial ? new Date(trial).toISOString() : null) : null,
      is_active: active,
    }
    try {
      const result = await adminApi.users.updateAccess(userId, payload)
      onSaved(result)
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal
      open
      onClose={() => {
        if (!loading) {
          onClose()
        }
      }}
      title={t('admin.users.access.title')}
      description={t('admin.users.access.description', { email: user.email })}
      size="md"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={loading}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" form={formId} variant="primary" loading={loading}>
            {t('admin.users.access.save')}
          </Button>
        </>
      }
    >
      <form id={formId} className="space-y-4" onSubmit={(event) => void handleSubmit(event)} noValidate>
        <div className="space-y-1.5">
          <label htmlFor={`${formId}-tier`} className="block text-sm font-medium text-content">
            {t('admin.users.access.tierLabel')}
          </label>
          <select
            id={`${formId}-tier`}
            value={tier}
            onChange={(event) => setTier(event.target.value as Tier)}
            className={cn(controlClassName, 'h-11 py-0')}
          >
            {TIERS.map((value) => (
              <option key={value} value={value}>
                {t(tierLabelKey(value))} — {t(`admin.users.access.tierDesc.${value}`)}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${formId}-key`} className="block text-sm font-medium text-content">
            {t('admin.users.access.keyLabel')}
          </label>
          <select
            id={`${formId}-key`}
            value={keyId}
            onChange={(event) => setKeyId(event.target.value)}
            className={cn(controlClassName, 'h-11 py-0')}
          >
            <option value="">{t('admin.users.access.keyNone')}</option>
            {selectable.map((provider) => (
              <option key={provider.id} value={provider.id}>
                {provider.name}
              </option>
            ))}
          </select>
          <p className="text-xs text-content-muted">{t('admin.users.access.keyHint')}</p>
        </div>

        {tier === 'trial' ? (
          <Input
            label={t('admin.users.access.trialLabel')}
            type="datetime-local"
            value={trial}
            onChange={(event) => setTrial(event.target.value)}
            hint={t('admin.users.access.trialHint')}
          />
        ) : null}

        <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-line bg-app/40 px-3 py-2.5">
          <input
            type="checkbox"
            checked={active}
            onChange={(event) => setActive(event.target.checked)}
            aria-label={t('admin.users.access.activeLabel')}
            className="mt-0.5 h-4 w-4 shrink-0 rounded border-line bg-surface accent-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          />
          <span className="min-w-0">
            <span className="block text-sm text-content">{t('admin.users.access.activeLabel')}</span>
            <span className="mt-0.5 block text-xs leading-5 text-content-muted">
              {t('admin.users.access.activeHint')}
            </span>
          </span>
        </label>

        {error ? (
          <p
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </p>
        ) : null}
      </form>
    </Modal>
  )
}

interface QuotaDialogProps {
  user: AdminUser
  onClose: () => void
  onSaved: () => void
}

function QuotaDialog({ user, onClose, onSaved }: QuotaDialogProps): JSX.Element {
  const { t } = useTranslation()
  const [tokens, setTokens] = useState(
    user.monthly_token_limit == null ? '' : String(user.monthly_token_limit),
  )
  const [cost, setCost] = useState(
    user.monthly_cost_limit == null ? '' : String(user.monthly_cost_limit),
  )
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  function parseLimit(value: string): number | null {
    const trimmed = value.trim()
    if (!trimmed) {
      return null
    }
    const parsed = Number(trimmed)
    return Number.isFinite(parsed) && parsed >= 0 ? parsed : NaN
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (loading) {
      return
    }
    const tokenValue = parseLimit(tokens)
    const costValue = parseLimit(cost)
    setError(null)
    if (Number.isNaN(tokenValue) || Number.isNaN(costValue)) {
      setError(t('admin.users.quota.invalid'))
      return
    }
    setLoading(true)
    try {
      await adminApi.users.updateQuotas(user.id, {
        monthly_token_limit: tokenValue,
        monthly_cost_limit: costValue,
      })
      onSaved()
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal
      open
      onClose={() => {
        if (!loading) {
          onClose()
        }
      }}
      title={t('admin.users.quota.title', { email: user.email })}
      description={t('admin.users.quota.description')}
      size="md"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={loading}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" form="admin-users-quota-form" variant="primary" loading={loading}>
            {t('admin.users.quota.save')}
          </Button>
        </>
      }
    >
      <form id="admin-users-quota-form" className="space-y-4" onSubmit={(event) => void handleSubmit(event)} noValidate>
        <div className="grid gap-4 sm:grid-cols-2">
          <Input
            label={t('admin.users.quota.tokenLabel')}
            type="number"
            min={0}
            inputMode="numeric"
            value={tokens}
            onChange={(event) => setTokens(event.target.value)}
            hint={t('admin.invites.form.optionalHint')}
          />
          <Input
            label={t('admin.users.quota.costLabel')}
            type="number"
            min={0}
            inputMode="decimal"
            value={cost}
            onChange={(event) => setCost(event.target.value)}
            hint={t('admin.invites.form.optionalHint')}
          />
        </div>
        <p className="text-xs leading-5 text-content-muted">{t('admin.users.quota.description')}</p>
        {error ? (
          <p role="alert" className="text-sm text-red-300">
            {error}
          </p>
        ) : null}
      </form>
    </Modal>
  )
}

interface PresetAccessDialogProps {
  user: AdminUser
  onClose: () => void
}

/**
 * Per-user preset access (Step A4): the owner restricts a user to a chosen set
 * of presets, or leaves access unrestricted (all presets). When the toggle is
 * off the saved list is empty (unrestricted); when on, the user picks exactly
 * which presets stay available.
 */
function PresetAccessDialog({ user, onClose }: PresetAccessDialogProps): JSX.Element {
  const { t } = useTranslation()
  const [presets, setPresets] = useState<Preset[] | null>(null)
  const [restrict, setRestrict] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [error, setError] = useState<string | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    let active = true
    Promise.all([catalogApi.presets(), adminApi.users.getPresetAccess(user.id)])
      .then(([presetResult, access]) => {
        if (!active) {
          return
        }
        setPresets(presetResult.items)
        setRestrict(access.preset_keys.length > 0)
        setSelected(new Set(access.preset_keys))
        setLoadError(null)
      })
      .catch((reason: unknown) => {
        if (active) {
          setLoadError(toUserMessage(reason))
        }
      })
    return () => {
      active = false
    }
  }, [user.id])

  function togglePreset(key: string): void {
    setSelected((current) => {
      const next = new Set(current)
      if (next.has(key)) {
        next.delete(key)
      } else {
        next.add(key)
      }
      return next
    })
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (saving) {
      return
    }
    setError(null)
    if (restrict && selected.size === 0) {
      // Restricting to an empty set would mean "unrestricted" — ambiguous, so
      // block and ask the owner to pick at least one preset instead.
      setError(t('admin.users.preset.empty'))
      return
    }
    setSaving(true)
    try {
      await adminApi.users.setPresetAccess(user.id, restrict ? Array.from(selected) : [])
      onClose()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open
      onClose={() => {
        if (!saving) {
          onClose()
        }
      }}
      title={t('admin.users.preset.title')}
      description={t('admin.users.preset.description', { email: user.email })}
      size="lg"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={saving}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" form="admin-users-preset-form" variant="primary" loading={saving}>
            {t('admin.users.preset.save')}
          </Button>
        </>
      }
    >
      {loadError ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-2xl border border-red-500/20 bg-red-500/5 px-4 py-3 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{loadError}</span>
        </div>
      ) : presets == null ? (
        <p className="py-8 text-center text-sm text-content-muted" aria-live="polite">
          {t('admin.users.preset.loading')}
        </p>
      ) : (
        <form
          id="admin-users-preset-form"
          className="flex flex-col gap-4"
          onSubmit={(event) => void handleSubmit(event)}
          noValidate
        >
          <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-line bg-app/40 px-3 py-2.5">
            <input
              type="checkbox"
              checked={restrict}
              onChange={(event) => setRestrict(event.target.checked)}
              aria-label={t('admin.users.preset.restrictLabel')}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-line bg-surface accent-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            />
            <span className="min-w-0">
              <span className="block text-sm text-content">{t('admin.users.preset.restrictLabel')}</span>
              <span className="mt-0.5 block text-xs leading-5 text-content-muted">
                {t('admin.users.preset.restrictHint')}
              </span>
            </span>
          </label>

          {restrict ? (
            <div className="space-y-2">
              <p className="text-sm font-medium text-content">{t('admin.users.preset.pickLabel')}</p>
              {presets.length === 0 ? (
                <p className="text-sm text-content-muted">{t('admin.users.preset.noPresets')}</p>
              ) : (
                <div className="max-h-64 space-y-1.5 overflow-y-auto rounded-xl border border-line bg-app/40 p-2.5">
                  {presets.map((preset) => {
                    const checked = selected.has(preset.key)
                    return (
                      <label
                        key={preset.key}
                        className="flex cursor-pointer items-start gap-2.5 rounded-lg px-2 py-1.5 hover:bg-elevated/[0.06]"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => togglePreset(preset.key)}
                          className="mt-0.5 h-4 w-4 shrink-0 rounded border-line bg-surface accent-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
                        />
                        <span className="min-w-0">
                          <span className="block text-sm text-content">{preset.name}</span>
                          <span className="block truncate text-xs text-content-muted" title={preset.key}>
                            {preset.key}
                          </span>
                        </span>
                      </label>
                    )
                  })}
                </div>
              )}
            </div>
          ) : (
            <p className="text-sm leading-5 text-content-muted">{t('admin.users.preset.unrestrictedHint')}</p>
          )}

          {error ? (
            <p
              role="alert"
              className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
            >
              <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </p>
          ) : null}
        </form>
      )}
    </Modal>
  )
}