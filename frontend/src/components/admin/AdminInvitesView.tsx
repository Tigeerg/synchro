import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { adminApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  InviteCreated,
  InviteRead,
  InviteTier,
} from '../../api/types'
import { formatDateTime, formatNumber } from '../../lib/format'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { CopyButton } from '../ui/CopyButton'
import { Modal } from '../ui/Modal'
import { controlClassName, Input } from '../ui/Input'
import { AlertIcon, KeyIcon, PlusIcon, RefreshIcon, TrashIcon } from '../ui/Icons'

const TIER_CLASSES: Record<InviteTier, string> = {
  byok: 'border-accent/30 bg-accent/10 text-accent-soft',
  managed: 'border-mint/30 bg-mint/10 text-mint',
}

const STATUS_CLASSES: Record<string, string> = {
  active: 'border-mint/30 bg-mint/10 text-mint',
  used_up: 'border-warning/30 bg-warning/10 text-warning',
  expired: 'border-line bg-elevated/[0.06] text-content-muted',
  revoked: 'border-red-500/30 bg-red-500/10 text-red-200',
}

function tierLabelKey(tier: InviteTier): string {
  return tier === 'byok' ? 'admin.invites.tier.byok' : 'admin.invites.tier.managed'
}

function statusLabelKey(status: string): string {
  return 'admin.invites.status.' + status
}

interface StatProps {
  label: string
  value: string
}

function Stat({ label, value }: StatProps): JSX.Element {
  return (
    <div className="min-w-0">
      <p className="text-[11px] uppercase tracking-wide text-content-muted">{label}</p>
      <p className="mt-0.5 truncate text-sm text-content">{value}</p>
    </div>
  )
}

/**
 * Admin tab «Инвайты» (Step 2.10.1): list, create (with one-time code/link
 * reveal) and revoke of invite keys for closed registration.
 */
export function AdminInvitesView(): JSX.Element {
  const { t } = useTranslation()
  const [items, setItems] = useState<InviteRead[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [createOpen, setCreateOpen] = useState(false)
  const [created, setCreated] = useState<InviteCreated | null>(null)
  const [revokeTarget, setRevokeTarget] = useState<InviteRead | null>(null)
  const [revokeLoading, setRevokeLoading] = useState(false)

  function load(quiet = false): void {
    if (!quiet) {
      setLoading(true)
    }
    setError(null)
    adminApi.invites
      .list()
      .then((result) => {
        setItems(result.items)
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

  function handleCreated(result: InviteCreated): void {
    setCreateOpen(false)
    setCreated(result)
    load(true)
  }

  async function handleRevoke(): Promise<void> {
    if (!revokeTarget) {
      return
    }
    setRevokeLoading(true)
    try {
      await adminApi.invites.revoke(revokeTarget.id)
      setRevokeTarget(null)
      load(true)
    } catch (reason: unknown) {
      setError(toUserMessage(reason))
      setRevokeLoading(false)
    }
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-4xl space-y-4 px-3 py-5 sm:px-6 sm:py-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-content">{t('admin.invites.title')}</h2>
            <p className="mt-1 text-sm text-content-muted">{t('admin.invites.description')}</p>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => load(false)} icon={<RefreshIcon className="h-4 w-4" />}>
              {t('admin.invites.refresh')}
            </Button>
            <Button variant="primary" size="sm" onClick={() => setCreateOpen(true)} icon={<PlusIcon className="h-4 w-4" />}>
              {t('admin.invites.createButton')}
            </Button>
          </div>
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
            {t('admin.invites.loading')}
          </p>
        ) : items && items.length === 0 ? (
          <div className="flex flex-col items-center gap-2 rounded-2xl border border-line bg-elevated/[0.05] px-4 py-12 text-center">
            <KeyIcon className="h-8 w-8 text-content-muted" />
            <p className="text-sm text-content-muted">{t('admin.invites.empty')}</p>
          </div>
        ) : items ? (
          <ul className="space-y-3">
            {items.map((invite) => (
              <li
                key={invite.id}
                className="rounded-2xl border border-line bg-elevated/[0.05] p-4"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex min-w-0 flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-semibold text-content">{invite.code_hint}</span>
                    <span className={cn('rounded-full border px-2 py-0.5 text-[11px] font-medium', TIER_CLASSES[invite.tier])}>
                      {t(tierLabelKey(invite.tier))}
                    </span>
                    <span className={cn('rounded-full border px-2 py-0.5 text-[11px] font-medium', STATUS_CLASSES[invite.status] ?? STATUS_CLASSES.expired)}>
                      {t(statusLabelKey(invite.status))}
                    </span>
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => setRevokeTarget(invite)}
                    aria-label={t('admin.invites.revokeAria')}
                    disabled={invite.status === 'revoked'}
                  >
                    <TrashIcon className="h-4 w-4" />
                  </Button>
                </div>

                {invite.note ? (
                  <p className="mt-2 text-sm text-content-muted">{invite.note}</p>
                ) : null}

                <div className="mt-3 grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3">
                  <Stat
                    label={t('admin.invites.colUses')}
                    value={formatNumber(invite.used_count) + ' / ' + (invite.max_uses === 0 ? t('admin.invites.unlimited') : formatNumber(invite.max_uses))}
                  />
                  <Stat
                    label={t('admin.invites.colExpiry')}
                    value={invite.expires_at ? formatDateTime(invite.expires_at) : t('admin.invites.never')}
                  />
                  <Stat
                    label={t('admin.invites.colCreated')}
                    value={formatDateTime(invite.created_at)}
                  />
                </div>
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      <CreateInviteModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={handleCreated}
      />

      <CreatedInviteModal
        invite={created}
        onClose={() => setCreated(null)}
      />

      <ConfirmDialog
        open={revokeTarget != null}
        title={t('admin.invites.revokeTitle')}
        description={t('admin.invites.revokeDescription', { code: revokeTarget ? revokeTarget.code_hint : '' })}
        confirmLabel={t('admin.invites.revokeConfirm')}
        danger
        loading={revokeLoading}
        onConfirm={() => void handleRevoke()}
        onClose={() => setRevokeTarget(null)}
      />
    </div>
  )
}

interface CreateInviteModalProps {
  open: boolean
  onClose: () => void
  onCreated: (result: InviteCreated) => void
}

function CreateInviteModal({ open, onClose, onCreated }: CreateInviteModalProps): JSX.Element {
  const { t } = useTranslation()
  const [tier, setTier] = useState<InviteTier>('byok')
  const [maxUses, setMaxUses] = useState('0')
  const [expires, setExpires] = useState('')
  const [tokenLimit, setTokenLimit] = useState('')
  const [costLimit, setCostLimit] = useState('')
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    setError(null)
    const maxUsesValue = Number.parseInt(maxUses || '0', 10)
    if (Number.isNaN(maxUsesValue) || maxUsesValue < 0) {
      setError(t('admin.invites.form.invalidMaxUses'))
      return
    }
    setLoading(true)
    try {
      const result = await adminApi.invites.create({
        tier,
        max_uses: maxUsesValue,
        expires_at: expires ? new Date(expires).toISOString() : null,
        default_token_limit: tokenLimit.trim() ? Number(tokenLimit.trim()) : null,
        default_cost_limit: costLimit.trim() ? Number(costLimit.trim()) : null,
        note: note.trim() || null,
      })
      setMaxUses('0')
      setExpires('')
      setTokenLimit('')
      setCostLimit('')
      setNote('')
      onCreated(result)
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!loading) {
          onClose()
        }
      }}
      title={t('admin.invites.createTitle')}
      size="md"
    >
      <form
        onSubmit={(event) => void handleSubmit(event)}
        noValidate
        className="space-y-4"
        aria-label={t('admin.invites.createTitle')}
      >
        {error ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
          >
            <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        ) : null}

        <div className="space-y-1.5">
          <label htmlFor="invite-tier" className="block text-sm font-medium text-content">
            {t('admin.invites.form.tierLabel')}
          </label>
          <select
            id="invite-tier"
            className={controlClassName}
            value={tier}
            onChange={(event) => setTier(event.target.value as InviteTier)}
          >
            <option value="byok">{t('admin.invites.tier.byok')}</option>
            <option value="managed">{t('admin.invites.tier.managed')}</option>
          </select>
          <p className="text-xs text-content-muted">{t('admin.invites.form.tierHint')}</p>
        </div>

        <Input
          label={t('admin.invites.form.maxUsesLabel')}
          type="number"
          min={0}
          inputMode="numeric"
          value={maxUses}
          onChange={(event) => setMaxUses(event.target.value)}
          hint={t('admin.invites.form.maxUsesHint')}
        />

        <Input
          label={t('admin.invites.form.expiresLabel')}
          type="datetime-local"
          value={expires}
          onChange={(event) => setExpires(event.target.value)}
          hint={t('admin.invites.form.expiresHint')}
        />

        <div className="grid gap-4 sm:grid-cols-2">
          <Input
            label={t('admin.invites.form.tokenLimitLabel')}
            type="number"
            min={0}
            inputMode="numeric"
            value={tokenLimit}
            onChange={(event) => setTokenLimit(event.target.value)}
            hint={t('admin.invites.form.optionalHint')}
          />
          <Input
            label={t('admin.invites.form.costLimitLabel')}
            type="number"
            min={0}
            inputMode="numeric"
            value={costLimit}
            onChange={(event) => setCostLimit(event.target.value)}
            hint={t('admin.invites.form.optionalHint')}
          />
        </div>

        <Input
          label={t('admin.invites.form.noteLabel')}
          type="text"
          value={note}
          onChange={(event) => setNote(event.target.value)}
          placeholder={t('admin.invites.form.notePlaceholder')}
          maxLength={300}
        />

        <div className="flex items-center justify-end gap-2 pt-1">
          <Button variant="ghost" onClick={onClose} disabled={loading}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" variant="primary" loading={loading}>
            {t('admin.invites.form.create')}
          </Button>
        </div>
      </form>
    </Modal>
  )
}

interface CreatedInviteModalProps {
  invite: InviteCreated | null
  onClose: () => void
}

function CreatedInviteModal({ invite, onClose }: CreatedInviteModalProps): JSX.Element {
  const { t } = useTranslation()
  return (
    <Modal
      open={invite != null}
      onClose={onClose}
      title={t('admin.invites.createdTitle')}
      size="md"
    >
      {invite ? (
        <div className="space-y-4">
          <p className="rounded-xl border border-mint/25 bg-mint/10 px-3 py-2 text-sm text-content">
            {t('admin.invites.createdDescription')}
          </p>

          <div className="space-y-1.5">
            <p className="text-sm font-medium text-content">{t('admin.invites.codeLabel')}</p>
            <div className="flex items-center gap-2">
              <code className="min-w-0 flex-1 truncate rounded-xl border border-line bg-elevated/[0.06] px-3 py-2 font-mono text-sm text-content">
                {invite.code}
              </code>
              <CopyButton text={invite.code} label={t('admin.invites.copyCode')} showLabel />
            </div>
          </div>

          <div className="space-y-1.5">
            <p className="text-sm font-medium text-content">{t('admin.invites.linkLabel')}</p>
            <div className="flex items-center gap-2">
              <code className="min-w-0 flex-1 truncate rounded-xl border border-line bg-elevated/[0.06] px-3 py-2 font-mono text-xs text-content">
                {invite.link}
              </code>
              <CopyButton text={invite.link} label={t('admin.invites.copyLink')} showLabel />
            </div>
          </div>

          <div className="flex items-center justify-end gap-2 pt-1">
            <Button variant="ghost" onClick={onClose}>
              {t('common.close')}
            </Button>
          </div>
        </div>
      ) : null}
    </Modal>
  )
}
