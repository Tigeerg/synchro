import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { adminApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type {
  InviteCreated,
  InviteRead,
} from '../../api/types'
import { formatDateTime, formatNumber } from '../../lib/format'
import { cn } from '../../lib/cn'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { CopyButton } from '../ui/CopyButton'
import { Modal } from '../ui/Modal'
import { Input } from '../ui/Input'
import { AlertIcon, KeyIcon, PlusIcon, RefreshIcon, TrashIcon } from '../ui/Icons'

const STATUS_CLASSES: Record<string, string> = {
  active: 'border-mint/30 bg-mint/10 text-mint',
  used_up: 'border-warning/30 bg-warning/10 text-warning',
  expired: 'border-line bg-elevated/[0.06] text-content-muted',
  revoked: 'border-red-500/30 bg-red-500/10 text-red-200',
}

function statusLabelKey(status: string): string {
  return 'admin.invites.status.' + status
}

/** Labeled, copyable value row (invite code or link). */
function CopyRow({
  label,
  value,
  copyLabel,
}: {
  label: string
  value: string
  copyLabel: string
}): JSX.Element {
  return (
    <div className="flex items-center gap-2 rounded-lg bg-elevated/[0.06] px-2.5 py-1.5">
      <span className="shrink-0 text-[10px] font-medium uppercase tracking-wide text-content-muted">
        {label}
      </span>
      <code className="min-w-0 flex-1 truncate font-mono text-xs text-content">{value}</code>
      <CopyButton text={value} label={copyLabel} />
    </div>
  )
}

/** Small "label value" pair used in the invite meta line. */
function Meta({ label, children }: { label: string; children: React.ReactNode }): JSX.Element {
  return (
    <div className="flex items-baseline gap-1">
      <dt className="text-content-muted">{label}:</dt>
      <dd className="text-content">{children}</dd>
    </div>
  )
}

/**
 * Admin tab «Инвайты» (Step 2.10.1): list, create (with one-time code/link
 * reveal), copy, revoke and delete of invite keys for closed registration.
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
  const [deleteTarget, setDeleteTarget] = useState<InviteRead | null>(null)
  const [deleteLoading, setDeleteLoading] = useState(false)
  const [editTarget, setEditTarget] = useState<InviteRead | null>(null)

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

  async function handleDelete(): Promise<void> {
    if (!deleteTarget) {
      return
    }
    setDeleteLoading(true)
    try {
      await adminApi.invites.remove(deleteTarget.id)
      const id = deleteTarget.id
      setDeleteTarget(null)
      setItems((current) => (current ? current.filter((item) => item.id !== id) : current))
    } catch (reason: unknown) {
      setError(toUserMessage(reason))
      setDeleteLoading(false)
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
                className="overflow-hidden rounded-xl border border-line bg-surface"
              >
                {/* Header: code + status + actions */}
                <div className="flex flex-wrap items-center gap-2 border-b border-line px-3 py-2.5">
                  <span
                    className={cn(
                      'inline-block h-2 w-2 shrink-0 rounded-full',
                      invite.status === 'active'
                        ? 'bg-mint'
                        : invite.status === 'revoked'
                          ? 'bg-danger'
                          : 'bg-warning',
                    )}
                    aria-hidden="true"
                  />
                  <code className="font-mono text-sm font-semibold text-content">
                    {invite.code_hint}
                  </code>
                  <span
                    className={cn(
                      'rounded-full border px-2 py-0.5 text-[10px] font-medium',
                      STATUS_CLASSES[invite.status] ?? STATUS_CLASSES.expired,
                    )}
                  >
                    {t(statusLabelKey(invite.status))}
                  </span>
                  {invite.note ? (
                    <span className="min-w-0 truncate text-xs text-content-muted">{invite.note}</span>
                  ) : null}
                  <div className="ml-auto flex shrink-0 items-center gap-0.5">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setEditTarget(invite)}
                      aria-label={t('admin.invites.editAria')}
                      title={t('admin.invites.editLabel')}
                      className="h-7 px-2 text-xs"
                    >
                      {t('admin.invites.editLabel')}
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setRevokeTarget(invite)}
                      disabled={invite.status === 'revoked'}
                      aria-label={t('admin.invites.revokeAria')}
                      title={t('admin.invites.revokeAria')}
                      className="h-7 px-2 text-xs"
                    >
                      {t('admin.invites.revokeLabel')}
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => setDeleteTarget(invite)}
                      aria-label={t('admin.invites.deleteAria')}
                      title={t('admin.invites.deleteAria')}
                      className="h-7 w-7 text-content-muted hover:bg-red-500/15 hover:text-danger"
                    >
                      <TrashIcon className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>

                {/* Body: copy code / link (two columns on wide screens) */}
                <div data-testid="invite-details" className="px-3 py-2">
                  {!invite.code ? (
                    <p className="rounded-lg border border-dashed border-line px-2 py-1 text-xs text-content-muted">
                      {t('admin.invites.codeHiddenNote')}:{' '}
                      <code className="font-mono text-content">{invite.code_hint}</code>
                    </p>
                  ) : (
                    <div className="grid gap-1.5 sm:grid-cols-2">
                      <CopyRow
                        label={t('admin.invites.codeLabel')}
                        value={invite.code}
                        copyLabel={t('admin.invites.copyCode')}
                      />
                      {invite.link ? (
                        <CopyRow
                          label={t('admin.invites.linkLabel')}
                          value={invite.link}
                          copyLabel={t('admin.invites.copyLink')}
                        />
                      ) : null}
                    </div>
                  )}

                  <dl className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-0.5 text-[11px]">
                    <Meta label={t('admin.invites.colUses')}>
                      {formatNumber(invite.used_count)} /{' '}
                      {invite.max_uses === 0
                        ? t('admin.invites.unlimited')
                        : formatNumber(invite.max_uses)}
                    </Meta>
                    <Meta label={t('admin.invites.colExpiry')}>
                      {invite.expires_at ? formatDateTime(invite.expires_at) : t('admin.invites.never')}
                    </Meta>
                    <Meta label={t('admin.invites.colCreated')}>
                      {formatDateTime(invite.created_at)}
                    </Meta>
                  </dl>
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

      <EditInviteModal
        invite={editTarget}
        onClose={() => setEditTarget(null)}
        onSaved={() => {
          setEditTarget(null)
          load(true)
        }}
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

      <ConfirmDialog
        open={deleteTarget != null}
        title={t('admin.invites.deleteTitle')}
        description={t('admin.invites.deleteDescription', { code: deleteTarget ? deleteTarget.code_hint : '' })}
        confirmLabel={t('admin.invites.deleteConfirm')}
        danger
        loading={deleteLoading}
        onConfirm={() => void handleDelete()}
        onClose={() => setDeleteTarget(null)}
      />
    </div>
  )
}

interface CreateInviteModalProps {
  open: boolean
  onClose: () => void
  onCreated: (result: InviteCreated) => void
}
interface EditInviteModalProps {
  invite: InviteRead | null
  onClose: () => void
  onSaved: () => void
}

/** Convert an ISO timestamp to the `datetime-local` input value (local time). */
function toLocalInput(iso: string | null): string {
  if (!iso) {
    return ''
  }
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) {
    return ''
  }
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

function EditInviteModal({ invite, onClose, onSaved }: EditInviteModalProps): JSX.Element {
  const { t } = useTranslation()
  const [note, setNote] = useState('')
  const [maxUses, setMaxUses] = useState('0')
  const [expires, setExpires] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!invite) {
      return
    }
    setNote(invite.note ?? '')
    setMaxUses(String(invite.max_uses))
    setExpires(toLocalInput(invite.expires_at))
    setError(null)
    setLoading(false)
  }, [invite])

  async function handleSubmit(event: FormEvent<HTMLFormElement>): Promise<void> {
    event.preventDefault()
    if (!invite || loading) {
      return
    }
    setError(null)
    const maxUsesValue = Number.parseInt(maxUses || '0', 10)
    if (Number.isNaN(maxUsesValue) || maxUsesValue < 0) {
      setError(t('admin.invites.form.invalidMaxUses'))
      return
    }
    setLoading(true)
    try {
      await adminApi.invites.update(invite.id, {
        max_uses: maxUsesValue,
        expires_at: expires ? new Date(expires).toISOString() : null,
        note: note.trim() || null,
      })
      onSaved()
    } catch (caught) {
      setError(toUserMessage(caught))
    } finally {
      setLoading(false)
    }
  }

  return (
    <Modal
      open={invite != null}
      onClose={() => {
        if (!loading) {
          onClose()
        }
      }}
      title={t('admin.invites.editTitle')}
      size="md"
    >
      <form
        onSubmit={(event) => void handleSubmit(event)}
        noValidate
        className="space-y-4"
        aria-label={t('admin.invites.editTitle')}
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

        <Input
          label={t('admin.invites.form.noteLabel')}
          type="text"
          value={note}
          onChange={(event) => setNote(event.target.value)}
          placeholder={t('admin.invites.form.notePlaceholder')}
          maxLength={300}
        />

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

        <div className="flex items-center justify-end gap-2 pt-1">
          <Button variant="ghost" onClick={onClose} disabled={loading}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" variant="primary" loading={loading}>
            {t('admin.invites.form.save')}
          </Button>
        </div>
      </form>
    </Modal>
  )
}

function CreateInviteModal({ open, onClose, onCreated }: CreateInviteModalProps): JSX.Element {
  const { t } = useTranslation()
  const [maxUses, setMaxUses] = useState('0')
  const [expires, setExpires] = useState('')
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
        max_uses: maxUsesValue,
        expires_at: expires ? new Date(expires).toISOString() : null,
        note: note.trim() || null,
      })
      setMaxUses('0')
      setExpires('')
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
