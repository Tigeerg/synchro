import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { adminApi } from '../../api/endpoints'
import { normalizeError, toUserMessage } from '../../api/errors'
import type { QuotaRead, QuotaUpdate } from '../../api/types'
import { formatTokens, quotaLevel } from '../../lib/analytics'
import { cn } from '../../lib/cn'
import { formatNumber, formatRub } from '../../lib/format'
import { Button } from '../ui/Button'
import { Input } from '../ui/Input'
import { ResetPasswordDialog } from './ResetPasswordDialog'

/**
 * Parse a monthly-limit input: empty means "no limit" (null), a non-negative
 * number is kept, anything else is `'invalid'`.
 */
export function parseLimitInput(value: string): number | null | 'invalid' {
  const trimmed = value.trim()
  if (trimmed === '') {
    return null
  }
  const num = Number(trimmed)
  if (!Number.isFinite(num) || num < 0) {
    return 'invalid'
  }
  return num
}

interface QuotaIndicatorProps {
  used: number
  limit: number | null
}

export function QuotaIndicator({ used, limit }: QuotaIndicatorProps): JSX.Element | null {
  const { t } = useTranslation()
  const level = quotaLevel(used, limit)
  // Only warn when actually near or over the limit. `null` (no limit) and
  // `'ok'` (below 80%) must render nothing — otherwise every user with any
  // limit shows a spurious "near limit" badge (BUG-002).
  if (level !== 'near' && level !== 'exceeded') {
    return null
  }
  const exceeded = level === 'exceeded'
  const label = exceeded ? t('admin.quotas.exceeded') : t('admin.quotas.near')
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium',
        exceeded ? 'bg-red-500/10 text-red-300' : 'bg-amber-400/10 text-amber-200',
      )}
    >
      {label}
    </span>
  )
}

interface QuotaRowProps {
  quota: QuotaRead
  saving: boolean
  onSave: (payload: QuotaUpdate) => Promise<string | null>
}

function QuotaRow({ quota, saving, onSave }: QuotaRowProps): JSX.Element {
  const { t } = useTranslation()
  const [editing, setEditing] = useState(false)
  const [savedFlash, setSavedFlash] = useState(false)
  const [resetOpen, setResetOpen] = useState(false)
  const [tokenInput, setTokenInput] = useState('')
  const [costInput, setCostInput] = useState('')
  const [tokenError, setTokenError] = useState(false)
  const [costError, setCostError] = useState(false)
  const [rowError, setRowError] = useState<string | null>(null)
  const flashTimer = useRef<number | undefined>(undefined)

  function startEdit(): void {
    setTokenInput(quota.monthly_token_limit == null ? '' : String(quota.monthly_token_limit))
    setCostInput(quota.monthly_cost_limit == null ? '' : String(quota.monthly_cost_limit))
    setTokenError(false)
    setCostError(false)
    setRowError(null)
    setEditing(true)
  }

  function cancelEdit(): void {
    setEditing(false)
    setRowError(null)
  }

  async function handleSave(): Promise<void> {
    const tokens = parseLimitInput(tokenInput)
    const cost = parseLimitInput(costInput)
    const tokenInvalid = tokens === 'invalid'
    const costInvalid = cost === 'invalid'
    setTokenError(tokenInvalid)
    setCostError(costInvalid)
    setRowError(null)
    if (tokenInvalid || costInvalid) {
      return
    }
    const message = await onSave({
      monthly_token_limit: tokens,
      monthly_cost_limit: cost,
    })
    if (message) {
      setRowError(message)
      return
    }
    setEditing(false)
    setSavedFlash(true)
    if (flashTimer.current) {
      window.clearTimeout(flashTimer.current)
    }
    flashTimer.current = window.setTimeout(() => setSavedFlash(false), 2500)
  }

  useEffect(() => {
    return () => {
      if (flashTimer.current) {
        window.clearTimeout(flashTimer.current)
      }
    }
  }, [])

  const usedTokensFormat = formatTokens(quota.used_tokens)
  const usedCostFormat = formatRub(quota.used_cost_rub)
  const tokenLimitText =
    quota.monthly_token_limit == null
      ? t('admin.quotas.unlimited')
      : formatNumber(quota.monthly_token_limit)
  const costLimitText =
    quota.monthly_cost_limit == null
      ? t('admin.quotas.unlimited')
      : formatRub(quota.monthly_cost_limit)

  return (
    <div
      aria-labelledby={`quota-${quota.user_id}`}
      className="flex flex-col gap-3 border-b border-line px-4 py-3 last:border-0 sm:flex-row sm:items-start sm:justify-between"
    >
      <div className="min-w-0 flex-1">
        <div className="flex items-center justify-between gap-2">
          <p id={`quota-${quota.user_id}`} className="truncate text-sm font-medium text-content">
            {quota.email}
          </p>
          {!editing && savedFlash ? (
            <span className="text-xs text-mint">{t('admin.quotas.saved')}</span>
          ) : null}
        </div>

        {editing ? (
          <div className="mt-3 grid gap-3 sm:grid-cols-2 sm:gap-4">
            <Input
              label={t('admin.quotas.limitTokens')}
              inputMode="numeric"
              placeholder={t('admin.quotas.unlimited')}
              value={tokenInput}
              error={tokenError ? t('admin.quotas.invalid') : null}
              onChange={(event) => setTokenInput(event.target.value)}
            />
            <Input
              label={t('admin.quotas.limitCost')}
              inputMode="decimal"
              placeholder={t('admin.quotas.unlimited')}
              value={costInput}
              error={costError ? t('admin.quotas.invalid') : null}
              onChange={(event) => setCostInput(event.target.value)}
            />
          </div>
        ) : (
          <div className="mt-2 grid gap-1.5 text-sm sm:grid-cols-2 sm:gap-4">
            <p className="flex flex-wrap items-center gap-2 text-content-muted">
              {t('admin.quotas.tokens')}: <span className="tabular-nums text-content">{usedTokensFormat}</span>
              <QuotaIndicator used={quota.used_tokens} limit={quota.monthly_token_limit} />
            </p>
            <p className="flex flex-wrap items-center gap-2 text-content-muted">
              {t('admin.quotas.cost')}: <span className="tabular-nums text-content">{usedCostFormat}</span>
              <QuotaIndicator used={quota.used_cost_rub} limit={quota.monthly_cost_limit} />
            </p>
          </div>
        )}

        {!editing ? (
          <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-content-muted">
            <span>
              {t('admin.quotas.limitTokens')}: <span className="tabular-nums">{tokenLimitText}</span>
            </span>
            <span>
              {t('admin.quotas.limitCost')}: <span className="tabular-nums">{costLimitText}</span>
            </span>
          </div>
        ) : null}
      </div>

      {editing ? (
        <div className="flex shrink-0 flex-col items-stretch gap-2 sm:items-end">
          {rowError ? <p role="alert" className="text-sm text-red-300">{rowError}</p> : null}
          <div className="flex flex-wrap gap-2">
            <Button variant="ghost" size="sm" onClick={cancelEdit} disabled={saving}>
              {t('admin.quotas.cancel')}
            </Button>
            <Button
              variant="subtle"
              size="sm"
              onClick={() => {
                void onSave({ monthly_token_limit: null, monthly_cost_limit: null }).then((message) => {
                  if (message) {
                    setRowError(message)
                    return
                  }
                  setEditing(false)
                  setSavedFlash(true)
                  if (flashTimer.current) {
                    window.clearTimeout(flashTimer.current)
                  }
                  flashTimer.current = window.setTimeout(() => setSavedFlash(false), 2500)
                })
              }}
              disabled={saving}
              aria-label={t('admin.quotas.resetAria', { email: quota.email })}
            >
              {t('admin.quotas.reset')}
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => void handleSave()}
              loading={saving}
              aria-label={t('admin.quotas.saveAria', { email: quota.email })}
            >
              {t('admin.quotas.save')}
            </Button>
          </div>
        </div>
      ) : (
        <Button
          variant="secondary"
          size="sm"
          onClick={startEdit}
          className="shrink-0 self-start"
          aria-label={t('admin.quotas.editAria', { email: quota.email })}
        >
          {t('admin.quotas.edit')}
        </Button>
      )}
      <ResetPasswordDialog
        open={resetOpen}
        onClose={() => setResetOpen(false)}
        userId={quota.user_id}
        email={quota.email}
      />
      {!editing ? (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setResetOpen(true)}
          className="shrink-0 self-start"
          aria-label={t('admin.resetPassword.labelAria', { email: quota.email })}
        >
          {t('admin.resetPassword.label')}
        </Button>
      ) : null}
    </div>
  )
}

/** Admin "Quotas" block: per-user monthly usage and editable limits. */
export function QuotasSection(): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<QuotaRead[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [savingId, setSavingId] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    adminApi
      .quotas()
      .then((result) => {
        if (!cancelled) {
          setItems(result.items)
          setLoading(false)
        }
      })
      .catch((reason: unknown) => {
        if (cancelled) {
          return
        }
        setError(normalizeError(reason).status === 403 ? t('analytics.noAccessText') : toUserMessage(reason))
        setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [t])

  async function handleSave(userId: string, payload: QuotaUpdate): Promise<string | null> {
    setSavingId(userId)
    try {
      const updated = await adminApi.updateQuota(userId, payload)
      setItems((prev) => (prev ? prev.map((q) => (q.user_id === userId ? updated : q)) : prev))
      return null
    } catch (reason) {
      const normalized = normalizeError(reason)
      if (normalized.status === 422) {
        return t('admin.quotas.invalid')
      }
      return toUserMessage(reason)
    } finally {
      setSavingId(null)
    }
  }

  return (
    <section aria-labelledby="admin-quotas" className="rounded-2xl border border-line bg-elevated/[0.05]">
      <div className="border-b border-line px-4 py-3">
        <h3 id="admin-quotas" className="text-sm font-semibold text-content">
          {t('admin.quotas.title')}
        </h3>
        <p className="mt-0.5 text-xs text-content-muted">{t('admin.quotas.description')}</p>
      </div>

      {error ? (
        <div role="alert" className="px-4 py-4 text-sm text-red-300">
          {t('admin.quotas.error')}: {error}
        </div>
      ) : loading && items == null ? (
        <p className="px-4 py-4 text-sm text-content-muted">{t('admin.quotas.loading')}</p>
      ) : items == null || items.length === 0 ? (
        <p className="px-4 py-4 text-sm text-content-muted">{t('admin.quotas.empty')}</p>
      ) : (
        <div className="divide-y divide-line">
          {items.map((quota) => (
            <QuotaRow
              key={quota.user_id}
              quota={quota}
              saving={savingId === quota.user_id}
              onSave={(payload) => handleSave(quota.user_id, payload)}
            />
          ))}
        </div>
      )}
    </section>
  )
}
