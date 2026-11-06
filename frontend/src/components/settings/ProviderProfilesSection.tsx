import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { providerProfilesApi } from '../../api/endpoints'
import { toUserMessage } from '../../api/errors'
import type { ProviderProfile } from '../../api/types'
import { useWorkspace } from '../../workspace/WorkspaceContext'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { EmptyState } from '../ui/EmptyState'
import { AlertIcon, KeyIcon, PlusIcon, RefreshIcon } from '../ui/Icons'
import { Spinner } from '../ui/Spinner'
import { ProviderProfileCard } from './ProviderProfileCard'
import { ProviderProfileDialog } from './ProviderProfileDialog'

export function ProviderProfilesSection(): JSX.Element {
  const { t } = useTranslation()
  const {
    providerProfiles,
    providerProfilesLoading,
    providerProfilesError,
    refreshProviderProfiles,
  } = useWorkspace()
  const [dialogOpen, setDialogOpen] = useState(false)
  const [editing, setEditing] = useState<ProviderProfile | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<ProviderProfile | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)

  function openCreate(): void {
    setEditing(null)
    setDialogOpen(true)
  }

  function openEdit(profile: ProviderProfile): void {
    setEditing(profile)
    setDialogOpen(true)
  }

  async function handleDelete(): Promise<void> {
    if (!deleteTarget || deleting) {
      return
    }
    setDeleting(true)
    setDeleteError(null)
    try {
      await providerProfilesApi.remove(deleteTarget.id)
      setDeleteTarget(null)
      await refreshProviderProfiles()
    } catch (caught) {
      setDeleteError(toUserMessage(caught))
      setDeleteTarget(null)
    } finally {
      setDeleting(false)
    }
  }

  return (
    <section
      aria-labelledby="providers-title"
      className="rounded-2xl border border-white/[0.07] bg-white/[0.02] p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 items-start gap-2">
          <KeyIcon className="mt-0.5 h-4 w-4 shrink-0 text-accent-soft" />
          <div className="min-w-0">
            <h2 id="providers-title" className="text-sm font-semibold text-slate-100">
              {t('providers.title')}
            </h2>
            <p className="mt-1 text-xs leading-5 text-slate-500">{t('providers.description')}</p>
          </div>
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={openCreate}
          icon={<PlusIcon className="h-4 w-4" />}
        >
          {t('providers.add')}
        </Button>
      </div>

      <p className="mt-3 rounded-xl border border-white/[0.06] bg-ink-950/40 px-3 py-2.5 text-xs leading-5 text-slate-500">
        {t('providers.keySecurity')}
      </p>

      {deleteError ? (
        <p
          role="alert"
          className="mt-3 flex items-start gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{deleteError}</span>
        </p>
      ) : null}

      {providerProfilesError ? (
        <div
          role="alert"
          className="mt-4 flex flex-wrap items-center gap-2 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-200"
        >
          <AlertIcon className="h-4 w-4 shrink-0" />
          <span className="min-w-0 flex-1">{t('providers.loadError')}</span>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void refreshProviderProfiles()}
            icon={<RefreshIcon className="h-4 w-4" />}
          >
            {t('common.retry')}
          </Button>
        </div>
      ) : null}

      <div className="mt-4">
        {providerProfilesLoading && providerProfiles.length === 0 ? (
          <div className="flex items-center gap-2 py-3 text-sm text-slate-400">
            <Spinner size="sm" /> {t('providers.loading')}
          </div>
        ) : providerProfiles.length === 0 ? (
          <EmptyState
            compact
            icon={<KeyIcon />}
            title={t('providers.emptyTitle')}
            description={t('providers.emptyText')}
            action={
              <Button
                variant="primary"
                size="sm"
                onClick={openCreate}
                icon={<PlusIcon className="h-4 w-4" />}
              >
                {t('providers.add')}
              </Button>
            }
          />
        ) : (
          <ul className="space-y-2">
            {providerProfiles.map((profile) => (
              <ProviderProfileCard
                key={profile.id}
                profile={profile}
                onEdit={openEdit}
                onDelete={(target) => {
                  setDeleteError(null)
                  setDeleteTarget(target)
                }}
              />
            ))}
          </ul>
        )}
      </div>

      <ProviderProfileDialog
        open={dialogOpen}
        profile={editing}
        onClose={() => setDialogOpen(false)}
        onSaved={() => void refreshProviderProfiles()}
      />

      <ConfirmDialog
        open={deleteTarget !== null}
        title={t('providers.deleteTitle')}
        description={t('providers.deleteDescription', { name: deleteTarget?.name ?? '' })}
        confirmLabel={t('providers.deleteConfirm')}
        loading={deleting}
        onConfirm={() => void handleDelete()}
        onClose={() => {
          if (!deleting) {
            setDeleteTarget(null)
          }
        }}
      />
    </section>
  )
}
